using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using Pc5.Core.Execution;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class ProcessGuestLauncherTests
{
    private const string Executable = "fake-qemu";

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task VersionProbeAcceptsEachStreamExactlyAtItsCaptureLimit(bool writeToStandardError)
    {
        var maximum = ExecutionInputLimits.DiagnosticOutputMaxCharactersPerStream;
        var banner = "QEMU emulator version 9.9.0";
        var bounded = banner + "\n" + new string('x', maximum - banner.Length - 1);
        var process = new FakeProbeProcess(
            standardOutput: writeToStandardError ? string.Empty : bounded,
            standardError: writeToStandardError ? bounded : string.Empty,
            exited: true);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Equal(banner, result);
        Assert.Equal(0, process.KillCount);
        Assert.True(process.Disposed);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task VersionProbeKillsAndRefusesOneCharacterOverEitherStreamLimit(bool writeToStandardError)
    {
        var maximum = ExecutionInputLimits.DiagnosticOutputMaxCharactersPerStream;
        var banner = "QEMU emulator version 9.9.0\n";
        var over = banner + new string('x', maximum + 1 - banner.Length);
        var process = new FakeProbeProcess(
            standardOutput: writeToStandardError ? string.Empty : over,
            standardError: writeToStandardError ? over : string.Empty,
            exited: false);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(1, process.KillCount);
        Assert.True(process.HasExited);
        Assert.True(process.Disposed);
    }

    [Fact]
    public async Task VersionProbeDrainsAndRejectsSimultaneousOverLimitOutputFromBothStreams()
    {
        var maximum = ExecutionInputLimits.DiagnosticOutputMaxCharactersPerStream;
        var banner = "QEMU emulator version 9.9.0\n";
        var over = banner + new string('x', maximum + 1 - banner.Length);
        var process = new FakeProbeProcess(standardOutput: over, standardError: over, exited: false);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(1, process.KillCount);
        Assert.True(process.HasExited);
        Assert.True(process.Disposed);
    }

    [Fact]
    public async Task VersionProbeRefusesAFirstBannerLineBeyondItsIndependentLimit()
    {
        const string prefix = "QEMU emulator version 9.";
        var line = prefix + new string('9', ExecutionInputLimits.EmulatorVersionBannerMaxCharacters - prefix.Length + 1);
        var process = new FakeProbeProcess(standardOutput: line + "\n", exited: true);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(0, process.KillCount);
    }

    [Fact]
    public async Task VersionProbeRefusesEmptyOutputAndDisposesTheExitedChild()
    {
        var process = new FakeProbeProcess(exited: true);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(0, process.KillCount);
        Assert.True(process.Disposed);
    }

    [Fact]
    public async Task VersionProbeRefusesMalformedUtf8RatherThanAcceptingReplacementCharacters()
    {
        var process = new FakeProbeProcess(
            new ThrowingTextReader(),
            new StringReader(string.Empty),
            exited: true);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(0, process.KillCount);
        Assert.True(process.Disposed);
    }

    [Fact]
    public async Task VersionProbeRefusesANonzeroExitEvenWhenItPrintedABanner()
    {
        var process = new FakeProbeProcess(
            standardOutput: "QEMU emulator version 9.9.0\n",
            exited: true,
            exitCode: 1);
        var launcher = Launcher(process);

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(0, process.KillCount);
    }

    [Fact]
    public async Task VersionProbeKillsAnUnresponsiveChildAtItsDeadline()
    {
        var stdout = new BlockingTextReader();
        var stderr = new BlockingTextReader();
        var process = new FakeProbeProcess(stdout, stderr, exited: false);
        var launcher = Launcher(process, timeout: TimeSpan.FromMilliseconds(50));

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(1, process.KillCount);
        Assert.True(process.HasExited);
        Assert.True(stdout.ReadStarted.Task.IsCompleted);
        Assert.True(stderr.ReadStarted.Task.IsCompleted);
    }

    [Fact]
    public async Task CallerCancellationKillsTheProbeAndPropagatesInsteadOfClaimingSupport()
    {
        var stdout = new BlockingTextReader();
        var stderr = new BlockingTextReader();
        var process = new FakeProbeProcess(stdout, stderr, exited: false);
        var launcher = Launcher(process, timeout: TimeSpan.FromSeconds(2));
        using var cancellation = new CancellationTokenSource();

        var pending = launcher.ReadVersionAsync(Executable, cancellation.Token);
        await Task.WhenAll(
            stdout.ReadStarted.Task.WaitAsync(TimeSpan.FromSeconds(2)),
            stderr.ReadStarted.Task.WaitAsync(TimeSpan.FromSeconds(2)));
        await cancellation.CancelAsync();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await pending);
        Assert.Equal(1, process.KillCount);
        Assert.True(process.HasExited);
    }

    [Fact]
    public async Task ProbeRefusesAndDisposesWhenTheOperatingSystemWillNotConfirmCleanup()
    {
        var stdout = new BlockingTextReader();
        var stderr = new BlockingTextReader();
        var process = new FakeProbeProcess(stdout, stderr, exited: false)
        {
            ThrowWhenKilled = true,
            ThrowWhenWaitingForExit = true,
        };
        var launcher = Launcher(process, timeout: TimeSpan.FromMilliseconds(40));

        var result = await launcher.ReadVersionAsync(Executable);

        Assert.Null(result);
        Assert.Equal(1, process.KillCount);
        Assert.False(process.HasExited, "the fake operating system did not confirm that the child was reaped");
        Assert.True(process.Disposed);
    }

    [Fact]
    public async Task ARealProcessTreeIsKilledAndReapedWhenTheProbeIsCancelled()
    {
        var temporary = Path.Combine(Path.GetTempPath(), "pc5-qemu-probe-child-" + Guid.NewGuid().ToString("N") + ".pid");
        using var cancellation = new CancellationTokenSource();
        Task<string?>? parent = null;
        try
        {
            var factory = ShellProcessFactory.ForLongRunningTree(temporary);
            // Starting PowerShell plus its child can be slow on a loaded hosted Windows runner. Keep the probe
            // deadline beyond the observation budget so this test judges cancellation cleanup, not runner load.
            var launcher = new ProcessGuestLauncher(factory, TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(2));
            var probe = launcher.ReadVersionAsync(Executable, cancellation.Token);
            parent = probe;

            await factory.OutputObserved.Task.WaitAsync(TimeSpan.FromSeconds(20));
            Assert.True(File.Exists(temporary), "the child PID must be recorded before its version line is emitted");
            var parentPid = factory.ParentProcessId;
            var childPid = int.Parse(await File.ReadAllTextAsync(temporary), System.Globalization.CultureInfo.InvariantCulture);

            await cancellation.CancelAsync();
            await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await probe);

            AssertProcessExited(parentPid);
            AssertProcessExited(childPid);
        }
        finally
        {
            try
            {
                if (parent is not null)
                {
                    await cancellation.CancelAsync();
                    try
                    {
                        await parent.WaitAsync(TimeSpan.FromSeconds(15));
                    }
                    catch (OperationCanceledException)
                    {
                        // Expected: cancellation is the signal that drives the probe's bounded kill-and-reap path.
                    }
                }
            }
            finally
            {
                File.Delete(temporary);
            }
        }
    }

    [Fact]
    public async Task TheHostProcessFactoryUsesTheRealDotnetVersionCommandWhenAvailable()
    {
        // The SDK is present on every supported .NET CI runner. This exercises the production Process adapter;
        // other cases inject adversarial streams and lifecycle failures into the same bounded probe loop.
        var launcher = new ProcessGuestLauncher();

        var version = await launcher.ReadVersionAsync("dotnet");

        Assert.False(string.IsNullOrWhiteSpace(version));
        Assert.True(version!.Length <= ExecutionInputLimits.EmulatorVersionBannerMaxCharacters);
    }

    private static ProcessGuestLauncher Launcher(
        FakeProbeProcess process,
        TimeSpan? timeout = null) =>
        new(new FakeProbeFactory(process), timeout ?? TimeSpan.FromMilliseconds(500), TimeSpan.FromMilliseconds(30));

    private static void AssertProcessExited(int processId)
    {
        try
        {
            using var process = Process.GetProcessById(processId);
            Assert.True(process.WaitForExit(5_000), $"process {processId} survived probe cleanup");
        }
        catch (ArgumentException)
        {
            // The operating system no longer has this process id, which is the successful-reaping case.
        }
    }

    private sealed class FakeProbeFactory(FakeProbeProcess process) : IVersionProbeProcessFactory
    {
        public int StartCount { get; private set; }

        public IVersionProbeProcess? Start(string executable)
        {
            Assert.Equal(Executable, executable);
            StartCount++;
            return process;
        }
    }

    private sealed class FakeProbeProcess : IVersionProbeProcess
    {
        private readonly TaskCompletionSource<bool> exited =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private int exitCode;

        public FakeProbeProcess(
            string standardOutput = "",
            string standardError = "",
            bool exited = false,
            int exitCode = 0)
            : this(new StringReader(standardOutput), new StringReader(standardError), exited, exitCode)
        {
        }

        public FakeProbeProcess(
            TextReader standardOutput,
            TextReader standardError,
            bool exited = false,
            int exitCode = 0)
        {
            StandardOutput = standardOutput;
            StandardError = standardError;
            this.exitCode = exitCode;
            if (exited)
            {
                this.exited.TrySetResult(true);
            }
        }

        public TextReader StandardOutput { get; }

        public TextReader StandardError { get; }

        public bool ThrowWhenKilled { get; init; }

        public bool ThrowWhenWaitingForExit { get; init; }

        public bool HasExited => exited.Task.IsCompleted;

        public int ExitCode => exitCode;

        public int KillCount { get; private set; }

        public bool Disposed { get; private set; }

        public Task WaitForExitAsync() => ThrowWhenWaitingForExit
            ? Task.FromException(new InvalidOperationException("injected wait-for-exit failure"))
            : exited.Task;

        public void Kill()
        {
            KillCount++;
            if (ThrowWhenKilled)
            {
                throw new Win32Exception("injected operating-system refusal to kill the probe");
            }

            exitCode = -1;
            exited.TrySetResult(true);
        }

        public void Dispose() => Disposed = true;
    }

    private sealed class ThrowingTextReader : TextReader
    {
        public override async ValueTask<int> ReadAsync(
            Memory<char> buffer,
            CancellationToken cancellationToken = default)
        {
            await Task.Yield();
            throw new DecoderFallbackException("injected malformed UTF-8 from the child process");
        }
    }

    private sealed class BlockingTextReader : TextReader
    {
        public TaskCompletionSource<bool> ReadStarted { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public override async ValueTask<int> ReadAsync(
            Memory<char> buffer,
            CancellationToken cancellationToken = default)
        {
            ReadStarted.TrySetResult(true);
            await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken);
            return 0;
        }
    }

    private sealed class ShellProcessFactory : IVersionProbeProcessFactory
    {
        private readonly ProcessStartInfo startInfo;
        private readonly TaskCompletionSource<bool> outputObserved =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private RealProbeProcess? process;

        private ShellProcessFactory(ProcessStartInfo startInfo) => this.startInfo = startInfo;

        public TaskCompletionSource<bool> OutputObserved => outputObserved;

        public int ParentProcessId => process?.ProcessId ?? throw new InvalidOperationException("the child was not started");

        public static ShellProcessFactory ForLongRunningTree(string childPidFile)
        {
            ProcessStartInfo startInfo;
            if (OperatingSystem.IsWindows())
            {
                var quotedPidFile = childPidFile.Replace("'", "''", StringComparison.Ordinal);
                var script = "$child = Start-Process -FilePath $env:ComSpec "
                             + "-ArgumentList '/d /c ping -n 31 127.0.0.1 >NUL' -PassThru -WindowStyle Hidden; "
                             + $"[System.IO.File]::WriteAllText('{quotedPidFile}', [string]$child.Id); "
                             + "[Console]::Out.WriteLine('QEMU emulator version 9.9.0'); "
                             + "Start-Sleep -Seconds 30";
                startInfo = new ProcessStartInfo("powershell.exe");
                startInfo.ArgumentList.Add("-NoLogo");
                startInfo.ArgumentList.Add("-NoProfile");
                startInfo.ArgumentList.Add("-NonInteractive");
                startInfo.ArgumentList.Add("-Command");
                startInfo.ArgumentList.Add(script);
            }
            else
            {
                var quotedPidFile = childPidFile.Replace("'", "'\\''", StringComparison.Ordinal);
                var script = "sleep 30 & child=$!; "
                             + $"printf '%s' \"$child\" > '{quotedPidFile}'; "
                             + "printf 'QEMU emulator version 9.9.0\\n'; wait";
                startInfo = new ProcessStartInfo("/bin/sh");
                startInfo.ArgumentList.Add("-c");
                startInfo.ArgumentList.Add(script);
            }

            return new ShellProcessFactory(startInfo);
        }

        public IVersionProbeProcess? Start(string executable)
        {
            _ = executable;
            var configured = new ProcessStartInfo(startInfo.FileName)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = new UTF8Encoding(false, true),
                StandardErrorEncoding = new UTF8Encoding(false, true),
            };
            foreach (var argument in startInfo.ArgumentList)
            {
                configured.ArgumentList.Add(argument);
            }

            var child = new Process { StartInfo = configured, EnableRaisingEvents = true };
            if (!child.Start())
            {
                child.Dispose();
                return null;
            }

            process = new RealProbeProcess(child, outputObserved);
            return process;
        }
    }

    private sealed class RealProbeProcess : IVersionProbeProcess
    {
        private readonly Process process;
        private bool disposed;
        private bool exitedAtDispose;

        public RealProbeProcess(Process process, TaskCompletionSource<bool> outputObserved)
        {
            this.process = process;
            StandardOutput = new ObservedTextReader(process.StandardOutput, outputObserved);
            StandardError = process.StandardError;
        }

        public int ProcessId => process.Id;

        public TextReader StandardOutput { get; }

        public TextReader StandardError { get; }

        public bool HasExited => disposed ? exitedAtDispose : process.HasExited;

        public int ExitCode => process.ExitCode;

        public Task WaitForExitAsync() => process.WaitForExitAsync();

        public void Kill() => process.Kill(entireProcessTree: true);

        public void Dispose()
        {
            if (disposed)
            {
                return;
            }

            try
            {
                exitedAtDispose = process.HasExited;
            }
            catch (InvalidOperationException)
            {
                exitedAtDispose = false;
            }

            disposed = true;
            process.Dispose();
        }
    }

    private sealed class ObservedTextReader(TextReader inner, TaskCompletionSource<bool> observed) : TextReader
    {
        public override async ValueTask<int> ReadAsync(
            Memory<char> buffer,
            CancellationToken cancellationToken = default)
        {
            var count = await inner.ReadAsync(buffer, cancellationToken).ConfigureAwait(false);
            if (count > 0)
            {
                observed.TrySetResult(true);
            }

            return count;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                inner.Dispose();
            }

            base.Dispose(disposing);
        }
    }
}
