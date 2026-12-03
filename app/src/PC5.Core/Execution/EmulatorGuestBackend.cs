using System.Security.Cryptography;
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
    public string BackendId { get; init; } = "qemu-ovmf";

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
    private readonly ExecutionStateMachine machine;
    private readonly IGuestLauncher launcher;
    private readonly EmulatedGuestOptions options;
    private readonly ILog? log;
    private ExecutionConfiguration? configuration;
    private GuestCompletionEvidence? completion;
    private IGuestProcess? process;
    private string? emulatorVersion;
    private string guestTail = string.Empty;
    private bool orphanSuspected;

    /// <summary>Set only from what the guest process itself reported during <see cref="StopAsync"/>: a
    /// graceful stop is one the emulator's monitor answered, never one the backend merely attempted.</summary>
    private bool stopAcknowledged;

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

    public Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var banner = launcher.ReadVersion(options.Executable);
        emulatorVersion = banner;
        if (banner is null)
        {
            if (machine.Current == ExecutionState.NotInitialized)
            {
                machine.MoveTo(
                    ExecutionState.Unsupported,
                    $"`{options.Executable}` did not answer `--version`, so no guest can be run here");
            }

            return Task.FromResult(new HostSupportResult(
                false,
                $"the emulator at `{options.Executable}` produced no version banner; refusing to report a guest "
                + "run on a host that cannot start one",
                EvidenceLevel.ApplicationBuilds));
        }

        return Task.FromResult(new HostSupportResult(true, banner, MaximumEvidenceLevel));
    }

    public async Task InitializeAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken = default)
    {
        this.configuration = configuration ?? throw new ArgumentNullException(nameof(configuration));
        machine.MoveTo(ExecutionState.Initializing, $"guest backend {Id} initializing for '{configuration.Label}'");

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

        var actualSize = new FileInfo(image.Path).Length;
        if (actualSize != image.SizeBytes)
        {
            await RefuseAsync(
                Pc5ErrorCategory.Storage,
                $"the guest image is {actualSize} bytes and the evidence says {image.SizeBytes}",
                "the artifact and its record disagree; re-identify the image rather than editing the record",
                cancellationToken).ConfigureAwait(false);
                throw Unreachable();
        }

        await using (var stream = File.OpenRead(image.Path))
        {
            var digest = Convert.ToHexString(await SHA256.HashDataAsync(stream, cancellationToken).ConfigureAwait(false))
                .ToLowerInvariant();
            if (!string.Equals(digest, image.Sha256, StringComparison.OrdinalIgnoreCase))
            {
                await RefuseAsync(
                    Pc5ErrorCategory.Storage,
                    $"the guest image hashes to {digest[..16]}… and the evidence says {Shorten(image.Sha256)}…",
                    "do not run it and do not rewrite the record: find the artifact the record was written about",
                    cancellationToken).ConfigureAwait(false);
                    throw Unreachable();
            }
        }

        var directory = Path.GetDirectoryName(Path.GetFullPath(options.SerialLogPath));
        if (!string.IsNullOrEmpty(directory))
        {
            Directory.CreateDirectory(directory);
        }

        File.WriteAllText(options.SerialLogPath, string.Empty);
        completion = null;
        guestTail = string.Empty;
        machine.MoveTo(
            ExecutionState.Ready,
            $"image {Shorten(image.Sha256)} verified as {image.Kind}; marker `{configuration.BootMarker}` awaited "
            + $"in {options.SerialLogPath}; no guest has run yet");
        log?.Info("exec.011", $"initialized backend={Id} label={configuration.Label} kind={image.Kind}");
    }

    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        var configuration = this.configuration ?? throw new Pc5Exception(
            Pc5ErrorCategory.InvalidTransition,
            "start requested before initialize",
            "call InitializeAsync first; PC5 never starts a guest it has not identified");
        var marker = configuration.BootMarker!;

        machine.MoveTo(ExecutionState.Starting, "guest start requested");
        IGuestProcess started;
        try
        {
            started = launcher.Start(new GuestProcessSpec
            {
                Executable = options.Executable,
                Arguments = options.ArgumentsFor(configuration),
                SerialLogPath = options.SerialLogPath,
                MonitorOnStdin = options.MonitorOnStdin,
            });
        }
        catch (Pc5Exception)
        {
            machine.MoveTo(ExecutionState.Failed, "the emulator could not be started");
            throw;
        }

        process = started;
        log?.Info("exec.012", $"emulator started pid={started.ProcessId} marker={marker}");

        var deadline = DateTimeOffset.UtcNow + configuration.BootTimeout;
        try
        {
        while (true)
        {
            if (cancellationToken.IsCancellationRequested)
            {
                // The cooperative half of the same event as the `catch` below, and it has to reach the same
                // state: kill first, record once. `FailFromBoot` exists because a second `MoveTo(Failed)` from
                // `Failed` is not a no-op in a total transition table -- it throws, and the caller would read a
                // lifecycle complaint where it asked for a cancellation.
                started.Kill();
                FailFromBoot("cancelled by request while the guest was booting; the emulator was killed rather "
                             + "than left running");
                log?.Warn("exec.013", "guest start cancelled");
                cancellationToken.ThrowIfCancellationRequested();
            }

            var observed = ScanForMarker(marker);
            if (observed is not null)
            {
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
                started.Kill();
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
            started.Kill();
            FailFromBoot("cancelled by request while the guest was booting; the emulator was killed rather than "
                         + "left running");
            log?.Warn("exec.013", "guest start cancelled; the emulator was killed rather than left running");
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
    private void FailFromBoot(string reason)
    {
        if (ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
        {
            machine.MoveTo(ExecutionState.Failed, reason);
        }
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
        var current = machine.Current;
        if (current is ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused)
        {
            machine.MoveTo(ExecutionState.Stopping, "stop requested");
        }

        var process = this.process;
        this.process = null;
        if (process is not null)
        {
            process.RequestGracefulShutdown();
            var ended = await process.WaitExitAsync(options.GracefulShutdownTimeout, cancellationToken)
                .ConfigureAwait(false);
            if (!ended)
            {
                process.Kill();
                ended = await process.WaitExitAsync(options.KillWaitTimeout, cancellationToken).ConfigureAwait(false);
            }

            orphanSuspected = process.Alive || !ended;
            // `ShutdownWasGraceful` is derived inside the process from "the monitor write landed and the
            // process then went away without being killed", so an unacknowledged kill can never be described
            // here as a graceful stop. The detail below repeats those words rather than inventing new ones,
            // and it is deliberately about the *emulator*: a guest that powered itself off in answer to the
            // first line of the request and an emulator that obeyed the second are two different events, and
            // this backend can only tell that the monitor answered and that nothing had to be killed.
            stopAcknowledged = process.ShutdownWasGraceful && !orphanSuspected;
            stoppedProcessId = process.ProcessId;
            log?.Info(
                "exec.015",
                $"guest process {process.ProcessId} ended={ended} graceful={process.ShutdownWasGraceful} "
                + $"stillAlive={process.Alive}");
            process.Dispose();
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
        var shutdown = orphanSuspected
            ? $"pid {stoppedProcessId} still alive after Kill, orphan suspected"
            : stopAcknowledged ? "emulator honoured its monitor and exited" : "the monitor never answered; the process ended by Kill or on its own";

        var detail =
            $"emulator {emulatorVersion ?? "version unread"}; image {Shorten(image?.Sha256 ?? "none")}… as {kind}; "
            + $"completion {(completion is null ? $"not observed in {options.SerialLogPath}" : $"observed at {completion.AtUtc:O}")}; "
            + $"serial tail: {(guestTail.Length == 0 ? "empty" : guestTail)}; "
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

    private string? ScanForMarker(string marker)
    {
        var text = ReadSerial();
        string? found = null;
        string last = string.Empty;
        foreach (var raw in text.Split('\n'))
        {
            var line = raw.Trim();
            if (line.Length == 0)
            {
                continue;
            }

            last = line;
            if (found is null && CarriesMarker(line, marker))
            {
                found = line;
            }
        }

        guestTail = last;
        return found;
    }

    /// <summary>Does this guest line carry the awaited marker as a word of its own?</summary>
    /// <remarks>
    /// Containment was the first rule, and hosted run <c>141641674685</c> measured what it permits: the guest's
    /// pre-completion notice was spelled out of the marker prefix plus "-INIT-RUNNING", so the notice contained
    /// the marker, and the backend logged <c>completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING</c> — a
    /// completion three seconds before the completion line existed, and an <c>E2</c> within a hair of being
    /// granted on ordinary output. A completion is an event, so the token has to be whole: a longer word with the
    /// marker at its front is some other message, and the tool that builds this guest now refuses an image whose
    /// payload could print one. Punctuation is not a word character, so a marker inside backquotes or at the end
    /// of a sentence still matches; only letters, digits, <c>-</c> and <c>_</c> extend a token.
    /// </remarks>
    private static bool CarriesMarker(string line, string marker)
    {
        for (var at = line.IndexOf(marker, StringComparison.Ordinal); at >= 0;
             at = line.IndexOf(marker, at + 1, StringComparison.Ordinal))
        {
            var extendsBefore = at > 0 && IsWordCharacter(line[at - 1]);
            var after = at + marker.Length;
            var extendsAfter = after < line.Length && IsWordCharacter(line[after]);
            if (!extendsBefore && !extendsAfter)
            {
                return true;
            }
        }

        return false;
    }

    private static bool IsWordCharacter(char value) => char.IsLetterOrDigit(value) || value is '-' or '_';

    private string ReadSerial()
    {
        try
        {
            using var stream = new FileStream(
                options.SerialLogPath,
                FileMode.Open,
                FileAccess.Read,
                FileShare.ReadWrite);
            using var reader = new StreamReader(stream);
            return reader.ReadToEnd();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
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
        machine.MoveTo(
            machine.Current is ExecutionState.Starting ? ExecutionState.Stopping : ExecutionState.Failed,
            message);
        if (machine.Current == ExecutionState.Stopping)
        {
            var process = this.process;
            this.process = null;
            if (process is not null)
            {
                process.Kill();
                var ended = await process.WaitExitAsync(options.KillWaitTimeout, cancellationToken).ConfigureAwait(false);
                orphanSuspected = process.Alive || !ended;
                process.Dispose();
            }

            machine.MoveTo(ExecutionState.Failed, message);
        }

        log?.Error("exec.016", message);
        throw new Pc5Exception(category, message, remediation);
    }

    private static string Shorten(string value) =>
        value.Length <= 16 ? value : value[..16];
}
