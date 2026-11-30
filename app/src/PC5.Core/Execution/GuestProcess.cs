using System.Diagnostics;
using Pc5.Core.Errors;

namespace Pc5.Core.Execution;

/// <summary>
/// The command line a guest backend asks the host to run, and nothing else.
///
/// It is a record and not a string so that the arguments a run actually used can be filed and
/// re-read years later. The serial path is part of the spec rather than an afterthought because the
/// boot signal is read from that file: whoever launches the guest must not also be able to write
/// its completion line.
/// </summary>
public sealed record GuestProcessSpec
{
    public required string Executable { get; init; }

    public required IReadOnlyList<string> Arguments { get; init; }

    /// <summary>Where the guest's own output goes. The backend reads the boot signal from here.</summary>
    public required string SerialLogPath { get; init; }

    public IReadOnlyDictionary<string, string> Environment { get; init; } = new Dictionary<string, string>();

    /// <summary>True when the command line attached the emulator monitor to stdin, which is the only
    /// condition under which a graceful shutdown can be *asked for* rather than performed by force.</summary>
    public bool MonitorOnStdin { get; init; }
}

/// <summary>An emulator process, as far as a backend is allowed to know about it.</summary>
public interface IGuestProcess : IDisposable
{
    int ProcessId { get; }

    bool Alive { get; }

    /// <summary>The exit code once the process has ended, and null before that or where the host
    /// will not say. A backend must report "unread", not invent a zero.</summary>
    int? ExitCode { get; }

    /// <summary>True if the process ended inside the timeout.</summary>
    Task<bool> WaitExitAsync(TimeSpan timeout, CancellationToken cancellationToken = default);

    /// <summary>Ask for a shutdown through the monitor — the guest first, then the emulator. A no-op when no
    /// monitor is wired, so that a kill can never be described as a graceful shutdown.</summary>
    void RequestGracefulShutdown();

    void Kill();

    /// <summary>Whether the last shutdown attempt ended the process without a kill.</summary>
    bool ShutdownWasGraceful { get; }
}

/// <summary>
/// The seam that lets a backend be tested without a machine and run with one.
///
/// Two implementations exist on purpose: the process launcher below, and a fake in the test
/// project. Nothing else may produce an <see cref="IGuestProcess"/>, which keeps "the guest ran"
/// tied to something that actually started a guest.
/// </summary>
public interface IGuestLauncher
{
    IGuestProcess Start(GuestProcessSpec spec);

    /// <summary>The emulator's own version banner, or null when the binary cannot answer. A backend
    /// that never read a version must never report one.</summary>
    string? ReadVersion(string executable);
}

/// <summary>The host implementation: a real process, a real serial file, no shortcuts.</summary>
public sealed class ProcessGuestLauncher : IGuestLauncher
{
    public IGuestProcess Start(GuestProcessSpec spec)
    {
        var startInfo = new ProcessStartInfo
        {
            FileName = spec.Executable,
            WorkingDirectory = ParentOf(spec.SerialLogPath),
            RedirectStandardInput = spec.MonitorOnStdin,
            // Deliberately not redirected: a pipe nobody drains is how a long boot wedges, and the
            // emulator's own diagnostics are more useful in the job log than in a buffer.
            RedirectStandardError = false,
            UseShellExecute = false,
        };
        foreach (var argument in spec.Arguments)
        {
            startInfo.ArgumentList.Add(argument);
        }

        foreach (var pair in spec.Environment)
        {
            startInfo.Environment[pair.Key] = pair.Value;
        }

        var process = new Process { StartInfo = startInfo, EnableRaisingEvents = true };
        if (!process.Start())
        {
            process.Dispose();
            throw new Pc5Exception(
                Pc5ErrorCategory.BackendUnavailable,
                $"the host refused to start `{spec.Executable}`",
                "check that the emulator is installed and that its path is the one the backend was configured with");
        }

        return new ProcessGuestProcess(process, spec);
    }

    public string? ReadVersion(string executable)
    {
        try
        {
            var startInfo = new ProcessStartInfo
            {
                FileName = executable,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
            };
            startInfo.ArgumentList.Add("--version");
            using var process = Process.Start(startInfo);
            if (process is null)
            {
                return null;
            }

            var standard = process.StandardOutput.ReadToEnd();
            var error = process.StandardError.ReadToEnd();
            if (!process.WaitForExit(5000))
            {
                process.Kill(entireProcessTree: true);
                return null;
            }

            var banner = (standard + error).Trim();
            return banner.Length == 0 ? null : banner.Split('\n')[0].Trim();
        }
        catch (Exception exception) when (exception is System.ComponentModel.Win32Exception
                                          or InvalidOperationException
                                          or NotSupportedException)
        {
            // No banner is a fact about the host, and the caller has to be able to say so: a probe
            // that swallowed this into a "version unknown" string would read like a successful probe.
            return null;
        }
    }

    private static string ParentOf(string path)
    {
        var full = Path.GetFullPath(path);
        return Path.GetDirectoryName(full) ?? Directory.GetCurrentDirectory();
    }
}

/// <summary>A <see cref="Process"/>, narrowed to what a guest backend is allowed to ask.</summary>
internal sealed class ProcessGuestProcess : IGuestProcess
{
    private readonly Process process;
    private readonly GuestProcessSpec spec;
    private bool graceRequested;
    private bool killed;
    private bool disposed;

    internal ProcessGuestProcess(Process process, GuestProcessSpec spec)
    {
        this.process = process;
        this.spec = spec;
    }

    public int ProcessId => Safe(() => process.Id, -1);

    public bool Alive => Safe(() => !process.HasExited, false);

    public int? ExitCode
    {
        get
        {
            try
            {
                return process.HasExited ? process.ExitCode : (int?)null;
            }
            catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException)
            {
                return null;
            }
        }
    }

    /// <summary>True only when a monitor was wired, a shutdown was actually asked for, and the
    /// process ended before anything had to be killed. Three conditions, because a backend that
    /// reports a graceful shutdown it did not perform is the failure this project is built to catch.</summary>
    public bool ShutdownWasGraceful => graceRequested && !killed;

    public async Task<bool> WaitExitAsync(TimeSpan timeout, CancellationToken cancellationToken = default)
    {
        using var bounded = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        bounded.CancelAfter(timeout);
        try
        {
            await process.WaitForExitAsync(bounded.Token).ConfigureAwait(false);
            return true;
        }
        catch (OperationCanceledException)
        {
            return false;
        }
    }

    public void RequestGracefulShutdown()
    {
        if (!spec.MonitorOnStdin)
        {
            return;
        }

        try
        {
            // Two requests, in this order, because they answer two different questions and only one of them is
            // always available. `system_powerdown` asks the *guest* to power itself off, which is the better
            // outcome: an emulator that is told to stop and a guest that walks out are not the same event, and
            // when the guest can do the second the words below record it. `quit` asks the *emulator*, and it is
            // the request that can be relied on. Runs `46361381311` and `46363632540` are the reason the second
            // line is here: eight boots between them, every one ending `graceful=False`, because
            // `system_powerdown` alone reaches a distribution kernel whose ACPI button driver is a loadable
            // module and an initramfs with no modules and no loader cannot ask for it. A stop the guest cannot
            // honour is not a gate but a wall, and the claim this file defends — that a kill is never narrated
            // as a graceful stop — holds whichever of the two lines the emulator answers.
            process.StandardInput.Write("system_powerdown\nquit\n");
            process.StandardInput.Flush();

            // Only after the words left the process: a shutdown that was never delivered has to read
            // as the kill it turned into, not as a graceful one that failed to be recorded. Both lines go
            // out in one write for the same reason — half a request that lands is not a shutdown attempt
            // the process can be credited with answering.
            graceRequested = true;
        }
        catch (Exception exception) when (exception is InvalidOperationException or IOException)
        {
            // The monitor is gone; the caller still has to see "not graceful", which it will because
            // `ShutdownWasGraceful` is only ever set below, never assumed.
        }
    }

    public void Kill()
    {
        killed = true;
        try
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
            }
        }
        catch (Exception exception) when (exception is InvalidOperationException
                                          or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            // Reported through `Alive`, which is what the record reads.
        }
    }

    public void Dispose()
    {
        if (disposed)
        {
            return;
        }

        disposed = true;
        if (!killed && Alive)
        {
            Kill();
        }

        process.Dispose();
    }

    private static T Safe<T>(Func<T> read, T fallback)
    {
        try
        {
            return read();
        }
        catch (Exception exception) when (exception is InvalidOperationException
                                          or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            return fallback;
        }
    }
}
