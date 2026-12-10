using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Errors;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;

namespace Pc5.Core.Execution;

/// <summary>
/// How an <see cref="EmulatedGuestBackend"/> reaches its emulator.
///
/// The executable, the serial path and the argument builder are configuration rather than code
/// because the same contract has to be able to drive QEMU with OVMF today and a different
/// command tomorrow, without a new class discovering a new way to call itself a guest.
/// </summary>
public sealed record EmulatedGuestOptions
{
    public string BackendId { get; init; } = GuestEngineFactory.BackendId;

    /// <summary>Printed in the UI. It says what it is not, because that is the part a reader acts on.</summary>
    public string DisplayName { get; init; } = "emulated guest backend (not PS5)";

    public required string Executable { get; init; }

    public required string SerialLogPath { get; init; }

    /// <summary>Whether the command line attaches the emulator monitor to stdin. The backend refuses
    /// to claim a graceful shutdown when it is false, which is why it is here and not inferred.</summary>
    public bool MonitorOnStdin { get; init; }

    public TimeSpan PollInterval { get; init; } = TimeSpan.FromMilliseconds(25);

    public TimeSpan GracefulShutdownTimeout { get; init; } = TimeSpan.FromSeconds(10);

    /// <summary>How long to wait for a process the backend had to kill, before reporting that it is
    /// still alive. Reporting "stopped" for a live process is the failure mode this whole type avoids.</summary>
    public TimeSpan KillWaitTimeout { get; init; } = TimeSpan.FromSeconds(5);

    /// <summary>The caller's own command line, when the default QEMU shape is not what it runs.</summary>
    public Func<ExecutionConfiguration, IReadOnlyList<string>>? ArgumentBuilder { get; init; }

    public IReadOnlyList<string> ArgumentsFor(ExecutionConfiguration configuration) =>
        ArgumentBuilder?.Invoke(configuration) ?? DefaultArguments(configuration);

    /// <summary>The QEMU shape the repository already uses for its firmware gate: q35, one pflash
    /// CODE volume, the image as the CD-ROM, the serial console into a file, nothing on the network.</summary>
    private IReadOnlyList<string> DefaultArguments(ExecutionConfiguration configuration)
    {
        var arguments = new List<string>
        {
            "-machine", "q35",
            "-m", configuration.GuestMemoryMiB.ToString(System.Globalization.CultureInfo.InvariantCulture),
            "-smp", configuration.GuestProcessors.ToString(System.Globalization.CultureInfo.InvariantCulture),
        };
        if (!string.IsNullOrWhiteSpace(configuration.FirmwarePath))
        {
            arguments.Add("-drive");
            arguments.Add($"if=pflash,format=raw,readonly=on,file={configuration.FirmwarePath}");
        }

        if (configuration.GuestImage is { } image)
        {
            arguments.Add("-cdrom");
            arguments.Add(image.Path);
        }

        arguments.Add("-serial");
        arguments.Add($"file:{SerialLogPath}");
        arguments.Add("-display");
        arguments.Add("none");
        arguments.Add("-nic");
        arguments.Add("none");
        arguments.Add("-no-reboot");
        if (MonitorOnStdin)
        {
            arguments.Add("-monitor");
            arguments.Add("stdio");
        }

        return arguments;
    }
}

/// <summary>
/// The first PC5 backend that runs something other than itself.
///
/// Everything about it is arranged around one rule: **the boot signal has to come from the guest.**
/// The backend starts an emulator, and an emulator starting is not a boot — so the lifecycle only
/// reaches <see cref="ExecutionState.Running"/> once a line the guest wrote appears in the guest's
/// own serial stream, and the evidence level only reaches
/// <see cref="EvidenceLevel.GenericGuest"/> when the image being run was recorded as a
/// <see cref="GuestKind.GenericGuest"/> to begin with. A PC5-authored workload can boot perfectly
/// and still be a workload, and this type says so in its status rather than waiting for a reader to
/// notice.
/// </summary>
public sealed class EmulatedGuestBackend : IExecutionEngine
{
    private static readonly UTF8Encoding StrictSerialUtf8 =
        new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    private readonly ExecutionStateMachine machine;
    private readonly IGuestLauncher launcher;
    private readonly EmulatedGuestOptions options;
    private readonly ILog? log;
    private readonly object operationSync = new();
    private readonly SemaphoreSlim stopGate = new(1, 1);
    private CancellationTokenSource? bootCancellation;
    private TaskCompletionSource<bool>? bootFinished;
    private bool stopRequested;
    private ExecutionConfiguration? configuration;
    private GuestCompletionEvidence? completion;
    private IGuestProcess? process;
    private string? emulatorVersion;
    private string guestTail = string.Empty;
    private bool serialTruncated;
    private bool orphanSuspected;

    /// <summary>Set only from what the guest process itself reported during <see cref="StopAsync"/>: a
    /// graceful stop is one the emulator's monitor answered, never one the backend merely attempted.</summary>
    private bool stopAcknowledged;

    private bool shutdownAttempted;

    private int stoppedProcessId = -1;

    public EmulatedGuestBackend(
        EmulatedGuestOptions options,
        IGuestLauncher launcher,
        ExecutionStateMachine? machine = null,
        ILog? log = null)
    {
        this.options = options ?? throw new ArgumentNullException(nameof(options));
        this.launcher = launcher ?? throw new ArgumentNullException(nameof(launcher));
        this.machine = machine ?? new ExecutionStateMachine();
        this.log = log;
    }

    public string Id => options.BackendId;

    public string DisplayName => options.DisplayName;

    public EvidenceLevel MaximumEvidenceLevel => EvidenceLevel.GenericGuest;

    /// <summary>What the guest wrote, or null. Exposed read-only so a caller can file the line itself.</summary>
    public GuestCompletionEvidence? Completion => completion;

    /// <summary>The emulator's banner, exactly as it was read, or null when it was not read.</summary>
    public string? EmulatorVersion => emulatorVersion;

    /// <summary>True when a process the backend killed was still alive at the last look. A shutdown
    /// that did not happen has to be reportable, or the record would be a claim.</summary>
    public bool SuspectedOrphan => orphanSuspected;

    public async Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        string? banner;
        try
        {
            banner = await launcher.ReadVersionAsync(options.Executable, cancellationToken).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            cancellationToken.ThrowIfCancellationRequested();
            throw;
        }

        if (banner is { Length: > ExecutionInputLimits.EmulatorVersionBannerMaxCharacters }
            || string.IsNullOrWhiteSpace(banner)
            || !IsQemuVersionBanner(banner))
        {
            banner = null;
        }

        emulatorVersion = banner;
        if (banner is null)
        {
            if (machine.Current == ExecutionState.NotInitialized)
            {
                machine.MoveTo(
                    ExecutionState.Unsupported,
                    $"`{options.Executable}` did not answer the bounded `--version` probe, so no guest can be run here");
            }

            return new HostSupportResult(
                false,
                $"the emulator at `{options.Executable}` produced no bounded version banner; refusing to report a guest "
                + "run on a host that cannot start one",
                EvidenceLevel.ApplicationBuilds);
        }

        if (orphanSuspected)
        {
            return new HostSupportResult(
                false,
                stoppedProcessId > 0
                    ? $"a prior emulator process (pid {stoppedProcessId}) may still be alive after teardown; refusing "
                      + "to start another lifecycle while ownership of that process is unresolved"
                    : "a prior emulator process may still be alive after teardown; refusing to start another lifecycle "
                      + "while ownership of that process is unresolved",
                EvidenceLevel.ApplicationBuilds);
        }

        if (machine.Current == ExecutionState.Unsupported)
        {
            // A user can install/fix the configured emulator while this window remains open. The successful
            // bounded probe is new evidence that this backend is now available, so recover the shared machine to
            // Ready instead of leaving every later Start permanently trapped in Unsupported until app restart.
            machine.MoveTo(ExecutionState.Ready,
                $"`{options.Executable}` answered the bounded --version probe ({banner}); backend is available to initialize");
        }

        return new HostSupportResult(true, banner, MaximumEvidenceLevel);
    }

    private static bool IsQemuVersionBanner(string banner)
    {
        const string prefix = "QEMU emulator version ";
        if (!banner.StartsWith(prefix, StringComparison.Ordinal))
        {
            return false;
        }

        var versionAndSuffix = banner.AsSpan(prefix.Length);
        var versionLength = 0;
        while (versionLength < versionAndSuffix.Length
               && !char.IsWhiteSpace(versionAndSuffix[versionLength]))
        {
            versionLength++;
        }

        if (versionLength == 0)
        {
            return false;
        }

        var components = versionAndSuffix[..versionLength].ToString().Split('.');
        return components.Length >= 2
               && components.All(component => component.Length > 0
                                              && component.All(character => character is >= '0' and <= '9'));
    }

    public async Task InitializeAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken = default)
    {
        if (orphanSuspected)
        {
            throw new Pc5Exception(
                Pc5ErrorCategory.BackendUnavailable,
                "initialization refused: a prior emulator process may still be alive after teardown",
                "resolve the reported orphan and restart PC5 before attempting another guest lifecycle; an unknown "
                + "process owner is not safe to overwrite with a new launch");
        }

        var requestedConfiguration = configuration ?? throw new ArgumentNullException(nameof(configuration));
        machine.MoveTo(ExecutionState.Initializing, $"guest backend {Id} initializing for '{requestedConfiguration.Label}'");
        this.configuration = requestedConfiguration;
        // A repeated lifecycle starts a new evidence record even when initialization is refused partway through.
        // Clear the previous run's completion/shutdown facts now, not only after all file checks succeed, so a
        // blocked retry cannot file the prior guest's marker as evidence about this attempt.
        completion = null;
        guestTail = string.Empty;
        serialTruncated = false;
        stopAcknowledged = false;
        shutdownAttempted = false;
        stoppedProcessId = -1;

        if (!string.Equals(Id, GuestEngineFactory.BackendId, StringComparison.Ordinal)
            || !string.Equals(configuration.BackendId, Id, StringComparison.Ordinal))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                $"initialize refused: engine id `{ClampIdentity(Id)}` and requested id "
                + $"`{ClampIdentity(configuration.BackendId)}` must both equal the shipped factory id "
                + $"`{GuestEngineFactory.BackendId}`",
                "select the qemu-generic-guest factory backend; a caller-provided label cannot rename the "
                + "concrete emulator implementation or support an E2 identity claim",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        // Every guard below refuses by failing the lifecycle and throwing, in that order: a caller
        // that catches the exception still reads a state machine that says what happened. (A helper that
        // returns a Task is not a throw to the compiler, so each refusal ends in `throw Unreachable()`.)
        if (configuration.GuestImage is null)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: no guest image was given",
                "a guest backend needs an image with a recorded digest and a guest kind; a workload is not a substitute",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        var image = configuration.GuestImage;
        if (string.IsNullOrWhiteSpace(configuration.BootMarker))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: no boot marker was given",
                "name the line the guest itself writes when it has booted; without it nothing here can be called a boot",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (configuration.ExpectedBootLine is { } expectedBootLine
            && !IsExpectedBootLine(configuration.BootMarker!, expectedBootLine))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: the expected boot line does not bind the configured marker to one 16-hex "
                + "nonce and the `bootid=` field",
                "load the exact marker.expected_line from the guest image record; do not reconstruct or weaken the "
                + "launch-bound value",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (configuration.ExpectedBootLine is not null && configuration.GuestInitramfs is null)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: an exact launch-bound marker has no recorded initramfs identity",
                "the app's record-backed launch must carry both the expected completion line and the initramfs "
                + "path, size and digest",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (configuration.GuestInitramfs is not null
            && (!string.Equals(configuration.GuestMachine, GuestImageRecord.QemuMachineProfile, StringComparison.Ordinal)
                || !string.Equals(configuration.GuestAcceleration, GuestImageRecord.QemuAccelerationProfile, StringComparison.Ordinal)
                || !string.Equals(configuration.GuestCpuModel, GuestImageRecord.QemuCpuModelProfile, StringComparison.Ordinal)))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: the record-backed guest CPU profile is missing or unsupported",
                "carry qemu.machine, qemu.accel and qemu.cpu from the image record (q35, tcg, EPYC-Rome); "
                + "this generic model is explicit and is never inferred from host CPUID or treated as a PS5 requirement",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (image.Kind is GuestKind.None)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                "initialize refused: the image declared no guest kind",
                "say whether this is a PC5-authored workload or a generic guest; the difference is the evidence level",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (image.Kind is GuestKind.Ps5Component or GuestKind.Ps5SystemSoftware)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Capability,
                $"this backend cannot run {image.Kind} and produce the claim for it",
                "a PS5 component needs the secure-boot and hypervisor layers PC5 does not have; see "
                + "docs/research/PS5_SYSTEM_SOFTWARE_MAP.md §6 before trying to route one through an emulator",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (!File.Exists(image.Path))
        {
            machine.MoveTo(ExecutionState.Blocked, $"the guest image `{image.Path}` is not present on this host");
            log?.Warn("exec.010", $"blocked: no guest image at {image.Path}");
            throw new Pc5Exception(
                Pc5ErrorCategory.BlockedOnInput,
                "no guest image to boot",
                $"place the image at `{image.Path}`, or point the configuration at the file that exists");
        }

        try
        {
            await VerifyFileEvidenceAsync(
                "guest image", image.Path, image.SizeBytes, image.Sha256,
                "initialization", cancellationToken).ConfigureAwait(false);

            if (configuration.GuestInitramfs is { } initramfs)
            {
                await VerifyFileEvidenceAsync(
                    "initramfs", initramfs.Path, initramfs.SizeBytes, initramfs.Sha256,
                    "initialization", cancellationToken).ConfigureAwait(false);
            }

            cancellationToken.ThrowIfCancellationRequested();
        }
        catch (OperationCanceledException)
        {
            if (ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
            {
                machine.MoveTo(ExecutionState.Failed, "guest initialization was cancelled before process creation");
            }

            throw;
        }

        var directory = Path.GetDirectoryName(Path.GetFullPath(options.SerialLogPath));
        if (!string.IsNullOrEmpty(directory))
        {
            Directory.CreateDirectory(directory);
        }

        File.WriteAllText(options.SerialLogPath, string.Empty);
        orphanSuspected = false;
        machine.MoveTo(
            ExecutionState.Ready,
            $"image {Shorten(image.Sha256)} verified as {image.Kind}; marker `{configuration.BootMarker}` awaited "
            + $"in {options.SerialLogPath}; no guest has run yet");
        // Keep the selected engine id, the shipped factory's compile-time selection, and the concrete runtime
        // type as separate fields. Evidence must not get its identity solely from an options value echoed back.
        log?.Info("exec.011",
            $"initialized backend={Id} factory_backend={GuestEngineFactory.BackendId} "
            + $"implementation={typeof(EmulatedGuestBackend).FullName} label={configuration.Label} kind={image.Kind}");
    }

    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        var configuration = this.configuration ?? throw new Pc5Exception(
            Pc5ErrorCategory.InvalidTransition,
            "start requested before initialize",
            "call InitializeAsync first; PC5 never starts a guest it has not identified");
        var finished = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        CancellationTokenSource bootSource;
        lock (operationSync)
        {
            if (bootFinished is not null)
            {
                throw new Pc5Exception(
                    Pc5ErrorCategory.InvalidTransition,
                    "a guest start is already in progress",
                    "wait for the current start or stop request to finish before starting another lifecycle");
            }

            bootSource = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            bootCancellation = bootSource;
            bootFinished = finished;
            stopRequested = false;
            try
            {
                machine.MoveTo(ExecutionState.Starting, "guest start requested");
            }
            catch
            {
                bootCancellation = null;
                bootFinished = null;
                bootSource.Dispose();
                finished.TrySetResult(false);
                throw;
            }
        }

        try
        {
            await StartCoreAsync(configuration, bootSource.Token).ConfigureAwait(false);
        }
        finally
        {
            lock (operationSync)
            {
                if (ReferenceEquals(bootFinished, finished))
                {
                    bootCancellation?.Dispose();
                    bootCancellation = null;
                    bootFinished = null;
                    stopRequested = false;
                }
            }

            finished.TrySetResult(true);
        }
    }

    private async Task StartCoreAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken)
    {
        var marker = configuration.BootMarker!;
        IReadOnlyList<string> arguments;
        try
        {
            ThrowIfBootCancellationRequested(cancellationToken);
            arguments = options.ArgumentsFor(configuration);
            ThrowIfBootCancellationRequested(cancellationToken);
        }
        catch (OperationCanceledException)
        {
            RecordBootCancellation("cancelled before emulator process creation");
            throw;
        }
        catch (Exception)
        {
            FailFromBoot("the emulator launch arguments could not be composed");
            throw;
        }

        var image = configuration.GuestImage!;
        var initramfs = configuration.GuestInitramfs;
        if (initramfs is not null)
        {
            if (!ArgumentsLoadFile(arguments, "-kernel", image.Path))
            {
                await RefuseAsync(
                    Pc5ErrorCategory.Configuration,
                    "start refused: the emulator arguments do not load the kernel whose digest was verified",
                    "use the qemu.kernel path from the same guest image record; a verified file that is not passed "
                    + "to QEMU is not the file this launch describes",
                    cancellationToken).ConfigureAwait(false);
                throw Unreachable();
            }

            if (!ArgumentsLoadFile(arguments, "-initrd", initramfs.Path))
            {
                await RefuseAsync(
                    Pc5ErrorCategory.Configuration,
                    "start refused: the emulator arguments do not load the initramfs whose digest was verified",
                    "use the qemu.initrd path from the same guest image record; a verified file that is not passed "
                    + "to QEMU is not the file this launch describes",
                    cancellationToken).ConfigureAwait(false);
                throw Unreachable();
            }

            if (!ArgumentsSpecifyExactly(arguments, "machine", configuration.GuestMachine!)
                || !ArgumentsSpecifyExactly(arguments, "accel", configuration.GuestAcceleration!)
                || !ArgumentsSpecifyExactly(arguments, "cpu", configuration.GuestCpuModel!))
            {
                await RefuseAsync(
                    Pc5ErrorCategory.Configuration,
                    "start refused: the emulator arguments do not carry exactly the image record's QEMU CPU profile",
                    "the checked launch must contain one exact -machine, -accel and -cpu pair for q35, tcg and "
                    + "EPYC-Rome; a host CPUID reading is not a substitute for the recorded guest model",
                    cancellationToken).ConfigureAwait(false);
                throw Unreachable();
            }
        }

        try
        {
            // Hash both artifacts again after argument composition and just before constructing the process. This
            // closes the initialization-to-launch gap, including a substitution by the configurable builder. QEMU
            // still receives paths and opens them after Process.Start; this portable path-based handoff narrows but
            // cannot make the final check-to-open interval atomic against a concurrent writer.
            await VerifyFileEvidenceAsync(
                "guest image", image.Path, image.SizeBytes, image.Sha256,
                "immediately before launch", cancellationToken).ConfigureAwait(false);
            if (initramfs is not null)
            {
                await VerifyFileEvidenceAsync(
                    "initramfs", initramfs.Path, initramfs.SizeBytes, initramfs.Sha256,
                    "immediately before launch", cancellationToken).ConfigureAwait(false);
            }

            ThrowIfBootCancellationRequested(cancellationToken);
        }
        catch (OperationCanceledException)
        {
            RecordBootCancellation(
                "cancelled while the recorded guest files were being rechecked; no emulator was started");
            throw;
        }

        IGuestProcess started;
        try
        {
            ThrowIfBootCancellationRequested(cancellationToken);
            if (initramfs is not null)
            {
                // The profile is a record-backed guest setting. It is logged from the same configuration whose
                // arguments were checked above; it is not inferred from host capabilities or from a CPU name.
                log?.Info("exec.018",
                    $"launch platform machine={configuration.GuestMachine} accel={configuration.GuestAcceleration} "
                    + $"cpu={configuration.GuestCpuModel}");
            }

            started = launcher.Start(new GuestProcessSpec
            {
                Executable = options.Executable,
                Arguments = arguments,
                SerialLogPath = options.SerialLogPath,
                MonitorOnStdin = options.MonitorOnStdin,
            });
        }
        catch (OperationCanceledException)
        {
            RecordBootCancellation("cancelled before emulator process creation");
            throw;
        }
        catch (Exception)
        {
            FailFromBoot("the emulator could not be started");
            throw;
        }

        lock (operationSync)
        {
            process = started;
        }

        log?.Info("exec.012", $"emulator started pid={started.ProcessId} marker={marker}");

        var deadline = DateTimeOffset.UtcNow + configuration.BootTimeout;
        try
        {
            while (true)
            {
                ThrowIfBootCancellationRequested(cancellationToken);
                string? observed;
                try
                {
                    observed = ScanForMarker(marker, configuration.ExpectedBootLine);
                }
                catch (DecoderFallbackException exception)
                {
                    await RefuseAsync(
                        Pc5ErrorCategory.Storage,
                        $"the guest serial log contains invalid UTF-8 in a completed line at byte offset "
                        + $"{exception.Index}; no completion marker is accepted",
                        "check the guest's serial output encoding; PC5 validates complete serial lines as UTF-8 and "
                        + "will not replace malformed bytes before matching a boot marker",
                        cancellationToken).ConfigureAwait(false);
                    throw Unreachable();
                }

                ThrowIfBootCancellationRequested(cancellationToken);
                if (observed is not null)
                {
                    lock (operationSync)
                    {
                        ThrowIfBootCancellationRequested(cancellationToken);
                        completion = new GuestCompletionEvidence
                        {
                            Marker = marker,
                            ObservedLine = observed,
                            AtUtc = DateTimeOffset.UtcNow,
                            Source = "serial",
                        };
                        machine.MoveTo(
                            ExecutionState.Running,
                            $"the guest wrote `{marker}` on its own serial stream ({configuration.GuestImage!.Kind})");
                    }

                    log?.Info("exec.014", $"completion observed: {observed}");
                    return;
                }

                if (!started.Alive)
                {
                    var code = started.ExitCode?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "unread";
                    await RefuseAsync(
                        Pc5ErrorCategory.Unknown,
                        $"the guest process exited with code {code} before writing `{marker}`; last guest line: "
                        + (guestTail.Length == 0 ? "the serial log is empty" : guestTail),
                        "read the serial log; a guest that dies before its marker has a reason in it, and that "
                        + "reason is the finding",
                        cancellationToken).ConfigureAwait(false);
                    throw Unreachable();
                }

                if (DateTimeOffset.UtcNow >= deadline)
                {
                    await RefuseAsync(
                        Pc5ErrorCategory.Capability,
                        $"no `{marker}` from the guest within {configuration.BootTimeout}; last guest line: "
                        + (guestTail.Length == 0 ? "the serial log is empty" : guestTail),
                        "the emulator may be running while the guest is not; lengthen the timeout only with a "
                        + "measurement of what the guest actually takes",
                        cancellationToken).ConfigureAwait(false);
                    throw Unreachable();
                }

                await Task.Delay(options.PollInterval, cancellationToken).ConfigureAwait(false);
            }
        }
        catch (OperationCanceledException)
        {
            await CancelStartedBootAsync(
                started,
                "cancelled by request while the guest was booting; the emulator was killed rather than left running")
                .ConfigureAwait(false);
            throw;
        }
    }

    /// <summary>
    /// Record that a boot did not complete, once.
    ///
    /// A cancelled boot has two ways to arrive at this method -- the cooperative check inside the poll loop and
    /// the <see cref="Task.Delay(CancellationToken)"/> that throws -- and on a host where the cancellation lands
    /// between them, both do. The transition table refuses <c>Failed -&gt; Failed</c> by throwing, so an
    /// unconditional <c>MoveTo</c> in the second half would replace the caller's
    /// <see cref="OperationCanceledException"/> with an <see cref="InvalidOperationException"/> about states:
    /// a person reading that error would go looking for a lifecycle bug instead of finding their own Stop
    /// request. The refusal is kept, and made idempotent, rather than loosened.
    /// </summary>
    private void ThrowIfBootCancellationRequested(CancellationToken cancellationToken)
    {
        lock (operationSync)
        {
            if (stopRequested)
            {
                throw new OperationCanceledException(
                    "a stop was requested while the guest was booting", null, cancellationToken);
            }

            cancellationToken.ThrowIfCancellationRequested();
        }
    }

    private void FailFromBoot(string reason)
    {
        lock (operationSync)
        {
            if (ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
            {
                machine.MoveTo(ExecutionState.Failed, reason);
            }
        }
    }

    private void RecordBootCancellation(string reason)
    {
        lock (operationSync)
        {
            // Serialize this decision with StopAsync's stopRequested write: whichever acquires the lock first owns
            // the terminal interpretation. A stop that wins leaves Starting for its own Stopping -> Stopped path;
            // an independent cancellation that wins records Failed exactly once.
            if (!stopRequested && ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
            {
                machine.MoveTo(ExecutionState.Failed, reason);
            }
        }

        log?.Warn("exec.013", reason);
    }

    private async Task CancelStartedBootAsync(IGuestProcess started, string reason)
    {
        var ended = false;
        try
        {
            started.Kill();
        }
        catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            log?.Warn("exec.013", $"kill request for guest process {started.ProcessId} failed: {exception.GetType().Name}");
        }

        try
        {
            ended = await started.WaitExitAsync(options.KillWaitTimeout, CancellationToken.None)
                .ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            // The status below will conservatively retain the possibility that the killed process survived.
            log?.Warn("exec.013", $"exit wait for guest process {started.ProcessId} failed: {exception.GetType().Name}");
        }

        var alive = true;
        try
        {
            alive = started.Alive || !ended;
        }
        catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            // Failure to observe a process is not evidence that it exited.
        }

        lock (operationSync)
        {
            if (ReferenceEquals(process, started))
            {
                process = null;
            }

            shutdownAttempted = true;
            stopAcknowledged = false;
            orphanSuspected = alive;
            stoppedProcessId = started.ProcessId;
        }

        try
        {
            started.Dispose();
        }
        catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                          or System.ComponentModel.Win32Exception)
        {
            log?.Warn("exec.013", $"disposing guest process {started.ProcessId} failed: {exception.GetType().Name}");
        }

        RecordBootCancellation(alive
            ? reason + "; the process was still alive at the last look"
            : reason);
    }

    /// <summary>Only reachable if <see cref="RefuseAsync"/> stops throwing, which would itself be a
    /// defect; naming it keeps the compiler honest about the guards and the reader honest about intent.</summary>
    private static Pc5Exception Unreachable() => new(
        Pc5ErrorCategory.Internal,
        "a refusal did not refuse",
        "this is a bug in the backend, not a state of the guest: report it as one");

    /// <summary>Refused on purpose, and stated rather than simulated: without a monitor channel there
    /// is nothing to freeze, and a lifecycle that reports `Paused` while the guest keeps running is a
    /// lie about the guest's state.</summary>
    public Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default) =>
        throw new Pc5Exception(
            Pc5ErrorCategory.InvalidTransition,
            $"{Id} cannot freeze a guest",
            "no emulator monitor is wired to the lifecycle; stop the guest instead of pretending to pause it");

    public Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default) =>
        throw new Pc5Exception(
            Pc5ErrorCategory.InvalidTransition,
            $"{Id} has no pause to resume",
            "PauseAsync is refused by this backend, so a resume handle can never exist");

    public async Task StopAsync(CancellationToken cancellationToken = default)
    {
        await stopGate.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            Task? starting;
            CancellationTokenSource? cancelBoot;
            lock (operationSync)
            {
                starting = bootFinished?.Task;
                cancelBoot = starting is null ? null : bootCancellation;
                if (starting is not null)
                {
                    stopRequested = true;
                }
            }

            // A stop does not queue behind a boot without first cancelling it. Cancel outside the lock: token
            // callbacks may run inline, and none should be able to re-enter the operation monitor.
            CancelBoot(cancelBoot);
            // Once the stop gate is acquired, finish teardown even if the original caller token is subsequently
            // cancelled; returning early would discard process ownership while a host process may remain alive.
            if (starting is not null)
            {
                await starting.ConfigureAwait(false);
            }

            IGuestProcess? stoppingProcess;
            lock (operationSync)
            {
                var current = machine.Current;
                if (current is ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused)
                {
                    machine.MoveTo(ExecutionState.Stopping, "stop requested");
                    if (process is not null || current is ExecutionState.Running or ExecutionState.Paused)
                    {
                        shutdownAttempted = true;
                        stopAcknowledged = false;
                        orphanSuspected = process is null;
                        stoppedProcessId = process?.ProcessId ?? -1;
                    }
                }

                stoppingProcess = process;
                process = null;
            }

            if (stoppingProcess is not null)
            {
                try
                {
                    stoppingProcess.RequestGracefulShutdown();
                }
                catch (Exception exception) when (exception is InvalidOperationException or IOException
                                                  or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    log?.Warn("exec.015", $"graceful shutdown request failed: {exception.GetType().Name}");
                }

                var ended = await WaitForGuestExitAsync(
                    stoppingProcess, options.GracefulShutdownTimeout, "graceful shutdown").ConfigureAwait(false);
                if (!ended)
                {
                    try
                    {
                        stoppingProcess.Kill();
                    }
                    catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                      or System.ComponentModel.Win32Exception)
                    {
                        log?.Warn("exec.015", $"kill request failed: {exception.GetType().Name}");
                    }

                    ended = await WaitForGuestExitAsync(
                        stoppingProcess, options.KillWaitTimeout, "kill").ConfigureAwait(false);
                }

                var stillAlive = true;
                try
                {
                    stillAlive = stoppingProcess.Alive;
                }
                catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    // Failure to observe the child is not evidence that it exited.
                }

                orphanSuspected = stillAlive || !ended;
                // `ShutdownWasGraceful` is derived inside the process from "the monitor write landed and the
                // process then went away without being killed", so an unacknowledged kill can never be described
                // here as a graceful stop. The words below concern the emulator process; they do not infer what
                // the guest did from the monitor request alone.
                stopAcknowledged = stoppingProcess.ShutdownWasGraceful && !orphanSuspected;
                stoppedProcessId = stoppingProcess.ProcessId;
                log?.Info(
                    "exec.015",
                    $"guest process {stoppingProcess.ProcessId} ended={ended} graceful={stoppingProcess.ShutdownWasGraceful} "
                    + $"stillAlive={stillAlive}");
                try
                {
                    stoppingProcess.Dispose();
                }
                catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    log?.Warn("exec.015", $"process disposal failed: {exception.GetType().Name}");
                }
            }

            if (machine.Current == ExecutionState.Stopping)
            {
                machine.MoveTo(
                    ExecutionState.Stopped,
                    orphanSuspected
                        ? "stop finished, but a guest process was still alive at the last look; the record says so"
                        : "guest torn down; no process left behind");
            }
        }
        finally
        {
            stopGate.Release();
        }
    }

    private void CancelBoot(CancellationTokenSource? source)
    {
        try
        {
            source?.Cancel();
        }
        catch (ObjectDisposedException)
        {
            // Start finished between the capture and cancellation; Stop will inspect the process it left behind.
        }
        catch (AggregateException exception)
        {
            log?.Warn("exec.013", $"a boot cancellation callback failed: {exception.GetType().Name}");
        }
    }

    private async Task<bool> WaitForGuestExitAsync(IGuestProcess target, TimeSpan timeout, string phase)
    {
        try
        {
            return await target.WaitExitAsync(timeout, CancellationToken.None).ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is OperationCanceledException or InvalidOperationException
                                          or NotSupportedException or System.ComponentModel.Win32Exception)
        {
            log?.Warn("exec.015", $"guest exit wait during {phase} failed: {exception.GetType().Name}");
            return false;
        }
    }

    public Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default)
    {
        var running = machine.Current is ExecutionState.Running or ExecutionState.Paused;
        var image = configuration?.GuestImage;
        var kind = running ? image?.Kind ?? GuestKind.None : GuestKind.None;

        // The promotion rule, in one place, and it needs both halves: a *generic* guest, and a line
        // the guest itself wrote. Either one alone is a process, a file, or an intention.
        var level = running && completion is not null && kind == GuestKind.GenericGuest
            ? EvidenceLevel.GenericGuest
            : EvidenceLevel.ApplicationBuilds;

        // Three ways a stop can be described, and a reader must be able to tell them apart from the
        // words alone: the orphan names itself, a clean stop names the monitor that answered it, and anything
        // else names what the backend actually did rather than what it hoped. The third clause has to cover
        // the two ways an unacknowledged stop happens — a Kill, and a guest that exited before the request
        // landed — because a sentence that claims only the first would be false about the second, and the
        // whole point of this string is that it is the process's own account. The pid is the one recorded
        // while the process was still held.
        var shutdown = !shutdownAttempted
            ? "shutdown has not been requested"
            : orphanSuspected
                ? stoppedProcessId > 0
                    ? $"pid {stoppedProcessId} still alive after Kill, orphan suspected"
                    : "process ownership ended without an observed exit; orphan suspected"
                : stopAcknowledged
                    ? "emulator honoured its monitor and exited"
                    : "the monitor was not acknowledged; process exit was observed";

        var serialSummary = guestTail.Length == 0 ? "empty" : guestTail;
        if (serialTruncated)
        {
            serialSummary = $"only the last {ExecutionInputLimits.SerialTailMaxBytes} bytes were read; {serialSummary}";
        }

        var detail =
            $"emulator {emulatorVersion ?? "version unread"}; image {Shorten(image?.Sha256 ?? "none")}… as {kind}; "
            + $"completion {(completion is null ? $"not observed in {options.SerialLogPath}" : $"observed at {completion.AtUtc:O}")}; "
            + $"serial tail: {serialSummary}; "
            + $"shutdown: {shutdown}";
        return Task.FromResult(new ExecutionStatus
        {
            State = machine.Current,
            Guest = kind,
            Level = level,
            BackendId = Id,
            Detail = detail,
        });
    }

    private string? ScanForMarker(string marker, string? expectedBootLine)
    {
        var text = ReadSerial();
        string? found = null;
        string last = string.Empty;
        var start = 0;
        while (start <= text.Length)
        {
            var newline = text.IndexOf('\n', start);
            var completeLine = newline >= 0;
            var end = completeLine ? newline : text.Length;
            var exactLine = text.AsSpan(start, end - start).TrimEnd('\r');
            var line = exactLine.Trim();
            if (line.Length > 0)
            {
                last = ClampDiagnosticLine(line);
                var candidate = expectedBootLine is null ? line : exactLine;
                // A process may be polled between the guest's writes. A marker-shaped prefix without its newline
                // is still a partial write, not a completion event the guest has finished publishing.
                if (completeLine && found is null && CarriesMarker(candidate, marker, expectedBootLine))
                {
                    found = candidate.ToString();
                }
            }

            if (newline < 0)
            {
                break;
            }

            start = newline + 1;
        }

        guestTail = last;
        return found;
    }

    /// <summary>Does this guest line carry the awaited marker, and when record-bound match its exact launch nonce?</summary>
    /// <remarks>
    /// Containment was the first rule, and hosted run <c>141641674685</c> measured what it permits: the guest's
    /// pre-completion notice was spelled out of the marker prefix plus "-INIT-RUNNING", so the notice contained
    /// the marker, and the backend logged <c>completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING</c> — a
    /// completion three seconds before the completion line existed, and an <c>E2</c> within a hair of being
    /// granted on ordinary output. Record-backed application launches now use the builder's full expected line:
    /// marker plus the exact nonce plus <c>bootid=</c>, followed only by a canonical UUID from the running guest
    /// kernel. Generic non-record configurations retain the whole-word rule for their marker.
    /// </remarks>
    private static bool CarriesMarker(ReadOnlySpan<char> line, string marker, string? expectedBootLine)
    {
        if (expectedBootLine is not null)
        {
            if (!line.StartsWith(expectedBootLine.AsSpan(), StringComparison.Ordinal))
            {
                return false;
            }

            var bootId = line[expectedBootLine.Length..];
            return bootId.Length == 36 && Guid.TryParseExact(bootId, "D", out _);
        }

        var markerSpan = marker.AsSpan();
        var at = 0;
        while (at <= line.Length - markerSpan.Length)
        {
            var relative = line[at..].IndexOf(markerSpan, StringComparison.Ordinal);
            if (relative < 0)
            {
                break;
            }

            at += relative;
            var extendsBefore = at > 0 && IsWordCharacter(line[at - 1]);
            var after = at + markerSpan.Length;
            var extendsAfter = after < line.Length && IsWordCharacter(line[after]);
            if (!extendsBefore && !extendsAfter)
            {
                return true;
            }

            at++;
        }

        return false;
    }

    private static bool IsWordCharacter(char value) => char.IsLetterOrDigit(value) || value is '-' or '_';

    private static bool IsExpectedBootLine(string marker, string expectedBootLine)
    {
        if (!IsProtocolToken(marker))
        {
            return false;
        }

        var prefix = marker + " nonce=";
        const string suffix = " bootid=";
        if (!expectedBootLine.StartsWith(prefix, StringComparison.Ordinal)
            || !expectedBootLine.EndsWith(suffix, StringComparison.Ordinal))
        {
            return false;
        }

        var nonce = expectedBootLine[prefix.Length..^suffix.Length];
        return nonce.Length == 16 && nonce.All(IsLowerHexCharacter);
    }

    private static bool IsProtocolToken(string value) => value.Length > 0 && value.All(character =>
        character is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '-' or '_');

    private static bool IsHexCharacter(char value) =>
        value is >= '0' and <= '9' or >= 'a' and <= 'f' or >= 'A' and <= 'F';

    private static bool IsLowerHexCharacter(char value) =>
        value is >= '0' and <= '9' or >= 'a' and <= 'f';

    private static bool ArgumentsSpecifyExactly(IReadOnlyList<string> arguments, string option, string expectedValue)
    {
        var options = option switch
        {
            "machine" => new[] { "-machine", "--machine", "-M" },
            "accel" => new[] { "-accel", "--accel" },
            "cpu" => new[] { "-cpu", "--cpu" },
            _ => new[] { "-" + option, "--" + option },
        };
        var count = 0;
        for (var index = 0; index < arguments.Count; index++)
        {
            var argument = arguments[index];
            if (argument.StartsWith(option + "=", StringComparison.Ordinal)
                || options.Any(candidate => argument.StartsWith(candidate + "=", StringComparison.Ordinal)))
            {
                return false;
            }

            if (option == "accel" && argument is ("-enable-kvm" or "--enable-kvm"))
            {
                // QEMU's legacy KVM switch is another way to request acceleration. It conflicts with the
                // explicitly recorded TCG experiment and cannot be left beside a checked `-accel tcg` pair.
                return false;
            }

            if (!options.Contains(argument, StringComparer.Ordinal))
            {
                continue;
            }

            count++;
            if (count > 1 || index + 1 >= arguments.Count
                || !string.Equals(arguments[index + 1], expectedValue, StringComparison.Ordinal))
            {
                return false;
            }
        }

        return count == 1;
    }

    private static bool ArgumentsLoadFile(IReadOnlyList<string> arguments, string option, string expectedPath)
    {
        var count = 0;
        for (var index = 0; index < arguments.Count; index++)
        {
            // Alternate one-/two-dash and option=value spellings must not evade the exactly-one check after an
            // ordinary verified pair (the parser may apply the later value).
            if (string.Equals(arguments[index], "-" + option, StringComparison.Ordinal)
                || arguments[index].StartsWith(option + "=", StringComparison.Ordinal)
                || arguments[index].StartsWith("-" + option + "=", StringComparison.Ordinal))
            {
                return false;
            }

            if (!string.Equals(arguments[index], option, StringComparison.Ordinal))
            {
                continue;
            }

            count++;
            if (count > 1 || index + 1 >= arguments.Count || !SamePath(arguments[index + 1], expectedPath))
            {
                return false;
            }
        }

        return count == 1;
    }

    private static bool SamePath(string first, string second)
    {
        try
        {
            var comparison = OperatingSystem.IsWindows()
                ? StringComparison.OrdinalIgnoreCase
                : StringComparison.Ordinal;
            return string.Equals(Path.GetFullPath(first), Path.GetFullPath(second), comparison);
        }
        catch (Exception exception) when (
            exception is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return false;
        }
    }

    private async Task VerifyFileEvidenceAsync(
        string artifact,
        string expectedPath,
        long expectedSize,
        string expectedSha256,
        string phase,
        CancellationToken cancellationToken)
    {
        if (expectedSize <= 0 || string.IsNullOrWhiteSpace(expectedSha256)
            || expectedSha256.Length != 64 || !expectedSha256.All(IsHexCharacter))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                $"the {artifact} evidence is malformed {phase}: a positive size and 64-hex digest are required",
                "re-read the builder's guest-evidence.json; PC5 will not invent an expected digest from the file "
                + "it is about to pass to QEMU",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        string path;
        try
        {
            path = Path.GetFullPath(expectedPath);
        }
        catch (Exception exception) when (
            exception is ArgumentException or NotSupportedException or PathTooLongException)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Configuration,
                $"the recorded {artifact} path is invalid {phase}: {exception.Message}",
                "use the exact artifact path from the guest image record",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (!File.Exists(path))
        {
            await RefuseAsync(
                Pc5ErrorCategory.BlockedOnInput,
                $"the recorded {artifact} is not present {phase}: `{path}`",
                $"restore the {artifact} the record was written for; do not substitute another file",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        long actualSize;
        try
        {
            actualSize = new FileInfo(path).Length;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Storage,
                $"the recorded {artifact} could not be measured {phase}: {exception.Message}",
                "make the builder-recorded file readable; PC5 must verify it before QEMU is started",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (actualSize != expectedSize)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Storage,
                $"the {artifact} is {actualSize} bytes {phase} and the record says {expectedSize}",
                $"restore the exact {artifact} named by the builder record rather than editing its size",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        string digest;
        try
        {
            await using var stream = File.OpenRead(path);
            digest = Convert.ToHexString(await SHA256.HashDataAsync(stream, cancellationToken).ConfigureAwait(false))
                .ToLowerInvariant();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Storage,
                $"the recorded {artifact} could not be hashed {phase}: {exception.Message}",
                "make the builder-recorded file readable; PC5 must verify it before QEMU is started",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }

        if (!string.Equals(digest, expectedSha256, StringComparison.OrdinalIgnoreCase))
        {
            await RefuseAsync(
                Pc5ErrorCategory.Storage,
                $"the {artifact} hashes to {digest[..16]}… {phase} and the evidence says "
                + $"{Shorten(expectedSha256)}…",
                $"do not run it or rewrite the record; restore the exact {artifact} the builder hashed",
                cancellationToken).ConfigureAwait(false);
            throw Unreachable();
        }
    }

    private string ReadSerial()
    {
        try
        {
            using var stream = new FileStream(
                options.SerialLogPath,
                FileMode.Open,
                FileAccess.Read,
                FileShare.ReadWrite);
            var length = stream.Length;
            var maximum = ExecutionInputLimits.SerialTailMaxBytes;
            serialTruncated = length > maximum;
            var count = (int)Math.Min(length, maximum);
            var start = length - count;
            var startsAtLineBoundary = start == 0;
            if (start > 0)
            {
                stream.Seek(start - 1, SeekOrigin.Begin);
                startsAtLineBoundary = stream.ReadByte() == '\n';
            }

            stream.Seek(start, SeekOrigin.Begin);
            var bytes = new byte[count];
            var total = 0;
            while (total < count)
            {
                var read = stream.Read(bytes, total, count - total);
                if (read == 0)
                {
                    break;
                }

                total += read;
            }

            var retained = bytes.AsSpan(0, total);
            if (serialTruncated && !startsAtLineBoundary)
            {
                // The first retained line may begin midway through a byte sequence or word. Discard its raw bytes
                // through the next newline before decoding; otherwise a cut UTF-8 sequence could be mistaken for
                // malformed guest output, or a cut word could lend the marker a false boundary.
                var firstNewline = Array.IndexOf(bytes, (byte)'\n', 0, total);
                if (firstNewline < 0)
                {
                    return string.Empty;
                }

                retained = retained[(firstNewline + 1)..];
            }

            // A complete line is part of the input protocol and must be valid UTF-8. The final unterminated bytes
            // may be a valid multi-byte character whose remaining bytes have not arrived yet, so keep them only as
            // replacement-decoded diagnostic text; ScanForMarker never accepts that partial line as completion.
            var lastNewline = retained.LastIndexOf((byte)'\n');
            var completeLength = lastNewline + 1;
            var completeText = StrictSerialUtf8.GetString(retained[..completeLength]);
            var partialText = Encoding.UTF8.GetString(retained[completeLength..]);
            return completeText + partialText;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            serialTruncated = false;
            // No readable log yet is a state of the boot, not an error to report as one.
            return string.Empty;
        }
    }

    private async Task RefuseAsync(
        Pc5ErrorCategory category,
        string message,
        string remediation,
        CancellationToken cancellationToken)
    {
        IGuestProcess? processToStop = null;
        var stopping = false;
        lock (operationSync)
        {
            if (machine.Current == ExecutionState.Starting && stopRequested)
            {
                throw new OperationCanceledException(
                    "a stop won the race with a boot refusal", null, cancellationToken);
            }

            machine.MoveTo(
                machine.Current is ExecutionState.Starting ? ExecutionState.Stopping : ExecutionState.Failed,
                message);
            stopping = machine.Current == ExecutionState.Stopping;
            if (stopping)
            {
                processToStop = process;
                process = null;
                if (processToStop is not null)
                {
                    shutdownAttempted = true;
                    stopAcknowledged = false;
                    stoppedProcessId = processToStop.ProcessId;
                }
            }
        }

        if (stopping)
        {
            if (processToStop is not null)
            {
                try
                {
                    processToStop.Kill();
                }
                catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    log?.Warn("exec.016", $"kill request during refusal failed: {exception.GetType().Name}");
                }

                var ended = await WaitForGuestExitAsync(
                    processToStop, options.KillWaitTimeout, "boot refusal").ConfigureAwait(false);
                var stillAlive = true;
                try
                {
                    stillAlive = processToStop.Alive;
                }
                catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    // An unobservable child is not reported as gone.
                }

                lock (operationSync)
                {
                    orphanSuspected = stillAlive || !ended;
                    stoppedProcessId = processToStop.ProcessId;
                }

                try
                {
                    processToStop.Dispose();
                }
                catch (Exception exception) when (exception is InvalidOperationException or NotSupportedException
                                                  or System.ComponentModel.Win32Exception)
                {
                    log?.Warn("exec.016", $"process disposal during refusal failed: {exception.GetType().Name}");
                }
            }

            lock (operationSync)
            {
                if (machine.Current == ExecutionState.Stopping)
                {
                    machine.MoveTo(ExecutionState.Failed, message);
                }
            }
        }

        log?.Error("exec.016", message);
        throw new Pc5Exception(category, message, remediation);
    }

    private static string Shorten(string value) =>
        value.Length <= 16 ? value : value[..16];

    private static string ClampDiagnosticLine(ReadOnlySpan<char> line)
    {
        var maximum = ExecutionInputLimits.DiagnosticLineMaxCharacters;
        var truncated = line.Length > maximum;
        var visibleLength = truncated ? maximum - 1 : line.Length;
        var characters = line[..visibleLength].ToArray();
        for (var index = 0; index < characters.Length; index++)
        {
            if (char.IsControl(characters[index]))
            {
                characters[index] = '?';
            }
        }

        var visible = new string(characters);
        return truncated ? visible + "…" : visible;
    }

    private static string ClampIdentity(string? value)
    {
        if (value is null)
        {
            return "<null>";
        }

        var visible = new string(value.Take(32).Select(character =>
            char.IsControl(character) ? '?' : character).ToArray());
        return value.Length <= 32 ? visible : visible + "…";
    }
}
