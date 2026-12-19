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
        try
        {
            var factory = ShellProcessFactory.ForLongRunningTree(temporary);
            var launcher = new ProcessGuestLauncher(factory, TimeSpan.FromSeconds(10), TimeSpan.FromSeconds(2));
            using var cancellation = new CancellationTokenSource();
            var parent = launcher.ReadVersionAsync(Executable, cancellation.Token);

            try
            {
                // Keep the original bound: the diagnosis must explain a missed signal, not hide it by
                // granting the helper more time. On timeout, capture the child-start/output state before
                // cancellation, then cancel and reap the probe so this failing diagnostic cannot leak it.
                await factory.OutputObserved.Task.WaitAsync(TimeSpan.FromSeconds(5));
            }
            catch (TimeoutException timeout)
            {
                var beforeCleanup = factory.Describe(temporary, parent);
                string cleanup;
                try
                {
                    await cancellation.CancelAsync();
                    await parent.WaitAsync(TimeSpan.FromSeconds(3));
                    cleanup = "probe task completed after cancellation";
                }
                catch (Exception exception)
                {
                    cleanup = $"probe cleanup did not complete: {exception}";
                }

                var afterCleanup = factory.Describe(temporary, parent);
                throw new TimeoutException(
                    $"The process-tree probe helper produced no observable stdout within 5 seconds. "
                    + $"Before cancellation: {beforeCleanup}. Cleanup: {cleanup}. After cancellation: {afterCleanup}.",
                    timeout);
            }

            Assert.True(File.Exists(temporary), "the child PID must be recorded before its version line is emitted");
            var parentPid = factory.ParentProcessId;
            var childPid = int.Parse(await File.ReadAllTextAsync(temporary), System.Globalization.CultureInfo.InvariantCulture);

            await cancellation.CancelAsync();
            await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await parent);

            AssertProcessExited(parentPid);
            AssertProcessExited(childPid);
        }
        finally
        {
            File.Delete(temporary);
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
        private readonly object stateGate = new();
        private RealProbeProcess? process;
        private Exception? startException;
        private bool startAttempted;
        private bool? startReturned;

        private ShellProcessFactory(ProcessStartInfo startInfo) => this.startInfo = startInfo;

        public TaskCompletionSource<bool> OutputObserved => outputObserved;

        public int ParentProcessId => process?.ProcessId ?? throw new InvalidOperationException("the child was not started");

        public string Describe(string childPidFile, Task<string?> probe)
        {
            var childPid = "missing";
            if (File.Exists(childPidFile))
            {
                try
                {
                    childPid = File.ReadAllText(childPidFile);
                }
                catch (Exception exception)
                {
                    childPid = $"unreadable: {exception.GetType().Name}: {exception.Message}";
                }
            }

            bool attempted;
            bool? returned;
            Exception? failure;
            RealProbeProcess? currentProcess;
            lock (stateGate)
            {
                attempted = startAttempted;
                returned = startReturned;
                failure = startException;
                currentProcess = process;
            }

            var startState = !attempted
                ? "not attempted"
                : failure is not null
                    ? $"threw {failure.GetType().FullName}: {failure.Message}"
                    : returned.HasValue ? $"returned {returned.Value}" : "still in progress";
            var parentState = currentProcess?.Describe() ?? "parent process was not created";
            var probeResult = probe.IsCompletedSuccessfully
                ? $"result={(probe.Result is null ? "<null>" : $"<{probe.Result}>")}"
                : probe.IsFaulted
                    ? $"exception=<{probe.Exception?.ToString() ?? "<unavailable>"}>"
                    : probe.IsCanceled ? "result=<cancelled>" : "result=<not available>";
            if (probeResult.Length > 4096)
            {
                probeResult = probeResult[..4096] + "…[truncated]";
            }

            return $"executable=<{startInfo.FileName}> args=<{string.Join(" ", startInfo.ArgumentList)}> "
                   + $"ComSpec=<{Environment.GetEnvironmentVariable("ComSpec") ?? "<unset>"}> "
                   + $"start={startState}; probeStatus={probe.Status}; {probeResult}; "
                   + $"pidFile=<{childPidFile}> pidContents=<{childPid}>; {parentState}";
        }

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
            lock (stateGate)
            {
                startAttempted = true;
            }

            try
            {
                if (!child.Start())
                {
                    lock (stateGate)
                    {
                        startReturned = false;
                    }

                    child.Dispose();
                    return null;
                }

                var started = new RealProbeProcess(child, outputObserved);
                lock (stateGate)
                {
                    startReturned = true;
                    process = started;
                }

                return started;
            }
            catch (Exception exception)
            {
                lock (stateGate)
                {
                    startException = exception;
                }

                child.Dispose();
                throw;
            }
        }
    }

    private sealed class RealProbeProcess : IVersionProbeProcess
    {
        private readonly Process process;
        private readonly ObservedTextReader standardOutput;
        private readonly ObservedTextReader standardError;
        private bool disposed;
        private bool exitedAtDispose;
        private int? exitCodeAtDispose;

        public RealProbeProcess(Process process, TaskCompletionSource<bool> outputObserved)
        {
            this.process = process;
            standardOutput = new ObservedTextReader(process.StandardOutput, outputObserved);
            standardError = new ObservedTextReader(process.StandardError, observed: null);
            StandardOutput = standardOutput;
            StandardError = standardError;
        }

        public int ProcessId => process.Id;

        public TextReader StandardOutput { get; }

        public TextReader StandardError { get; }

        public bool HasExited => disposed ? exitedAtDispose : process.HasExited;

        public int ExitCode => disposed ? exitCodeAtDispose ?? -1 : process.ExitCode;

        public Task WaitForExitAsync() => process.WaitForExitAsync();

        public void Kill() => process.Kill(entireProcessTree: true);

        public string Describe()
        {
            bool? hasExited;
            int? exitCode = null;
            string processState;
            try
            {
                hasExited = HasExited;
                if (hasExited.Value)
                {
                    exitCode = ExitCode;
                }

                processState = $"parentPid={ProcessId}; parentExited={hasExited}; parentExitCode={exitCode?.ToString() ?? "<running-or-unknown>"}";
            }
            catch (Exception exception)
            {
                processState = $"parentStateUnavailable={exception.GetType().Name}: {exception.Message}";
            }

            return $"{processState}; stdout=<{standardOutput.Snapshot}>; stderr=<{standardError.Snapshot}>";
        }

        public void Dispose()
        {
            if (disposed)
            {
                return;
            }

            try
            {
                exitedAtDispose = process.HasExited;
                if (exitedAtDispose)
                {
                    exitCodeAtDispose = process.ExitCode;
                }
            }
            catch (InvalidOperationException)
            {
                exitedAtDispose = false;
            }

            disposed = true;
            process.Dispose();
        }
    }

    private sealed class ObservedTextReader(TextReader inner, TaskCompletionSource<bool>? observed) : TextReader
    {
        private const int DiagnosticCaptureLimit = 4096;
        private readonly object gate = new();
        private readonly StringBuilder captured = new();
        private bool truncated;

        public string Snapshot
        {
            get
            {
                lock (gate)
                {
                    return captured.ToString() + (truncated ? "…[capture capped]" : string.Empty);
                }
            }
        }

        public override async ValueTask<int> ReadAsync(
            Memory<char> buffer,
            CancellationToken cancellationToken = default)
        {
            var count = await inner.ReadAsync(buffer, cancellationToken).ConfigureAwait(false);
            if (count > 0)
            {
                lock (gate)
                {
                    var available = DiagnosticCaptureLimit - captured.Length;
                    var keep = Math.Min(count, Math.Max(0, available));
                    if (keep > 0)
                    {
                        captured.Append(buffer.Slice(0, keep).ToString());
                    }

                    truncated |= keep < count;
                }

                observed?.TrySetResult(true);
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
