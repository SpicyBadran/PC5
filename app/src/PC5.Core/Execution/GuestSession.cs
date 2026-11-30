using System.Globalization;
using Pc5.Core.Configuration;
using Pc5.Core.Diagnostics;
using Pc5.Core.Errors;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;

namespace Pc5.Core.Execution;

/// <summary>
/// What the application will run, decided before it runs: the image, the line that proves it booted, and where
/// its output will be found.
///
/// It is a separate type because the decision has three sources that must not be blended: the settings file (what
/// the person asked for), the builder's record (what the image is), and the engine (what may be claimed). A
/// composition that folded them together would be the monolithic service this project's rules exist to prevent,
/// and it would make it possible — which is to say, likely — for one of the three to be invented at the moment the
/// other two disagreed.
/// </summary>
public sealed record GuestLaunchPlan
{
    public required GuestImageRecord Record { get; init; }

    public required EmulatedGuestOptions Options { get; init; }

    /// <summary>The serial file the backend truncates, reads, and hands to the emulator.</summary>
    public required string SerialLogPath { get; init; }

    public ExecutionConfiguration ConfigurationFor(Pc5Settings settings) => new()
    {
        BackendId = Options.BackendId,
        GuestMemoryMiB = settings.GuestMemoryMiB,
        GuestProcessors = settings.GuestProcessors,
        StorageDirectory = settings.StorageDirectory,
        FirmwarePath = settings.FirmwarePath,
        // Both halves come from the record and neither is defaulted here. The image is what the builder hashed,
        // the marker is the token the payload was compiled to print, and a plan that could substitute either would
        // turn the backend's two verification steps into a restatement of its own input.
        GuestImage = Record.Image,
        BootMarker = Record.BootMarker,
        BootTimeout = TimeSpan.FromSeconds(Math.Max(5, settings.BootTimeoutSeconds)),
        Label = string.Format(
            CultureInfo.InvariantCulture,
            "generic guest nonce {0} started by PC5.exe on {1}",
            Record.Nonce,
            DateTimeOffset.UtcNow.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture)),
    };
}

/// <summary>One finished attempt, in the words the engine used about itself.</summary>
public sealed record GuestSessionOutcome
{
    /// <summary>Which of the four endings this was. A closed set because "it sort of ran" is the sentence a reader
    /// would have to interpret, and an interpretation is where an overstatement starts.</summary>
    public required string Outcome { get; init; }

    /// <summary>The status as the engine reported it while the guest was observed, or at the moment the attempt
    /// ended. It is the status the claim sentence belongs to.</summary>
    public required ExecutionStatus Status { get; init; }

    /// <summary>
    /// The status after teardown, or the same status when nothing was stopped.
    ///
    /// A separate field because one status cannot hold both facts honestly: <see cref="ExecutionStatus"/> describes
    /// the state a lifecycle is in *now*, so the status read after a stop says <c>ApplicationBuilds</c> and "no
    /// guest has been started" — true of that moment, and useless as the record of a guest that had just run and
    /// been shut down. Filing the pair is what lets a reader see both halves of the objective: something was
    /// observed, and it is no longer running.
    /// </summary>
    public required ExecutionStatus FinalStatus { get; init; }

    public IReadOnlyList<string> Problems { get; init; } = Array.Empty<string>();

    public DateTimeOffset StartedAtUtc { get; init; }

    public DateTimeOffset EndedAtUtc { get; init; }

    /// <summary>The claim the observation supports. On a refusal the engine's status says what it says, and the
    /// first sentence a reader needs is the refusal's own — which is why <see cref="Problems"/> is printed beside
    /// it by the window rather than folded into this string.</summary>
    public string Claim => Status.AllowableClaim();

    public string Detail => Status.Detail;

    public bool ObservedBoot => Outcome == GuestSession.OutcomeBooted;
}

/// <summary>
/// The ownership of one guest lifecycle: start it, observe it, stop it, and write down what happened.
///
/// This is the seam RUN 28 exists to close. Until it, <c>PC5.exe</c> could only drive
/// <see cref="Pc5TestBackend"/>, and the emulator backend that had booted a real generic guest in CI was reachable
/// only from its own test project — so the application's most honest sentence about a guest was that it had never
/// started one. This type does not add a lifecycle: <see cref="IExecutionEngine"/> and
/// <see cref="ExecutionStateMachine"/> already own the states, the transitions and the refusal of an illegal one,
/// and <see cref="EmulatedGuestBackend"/> already verifies the image, waits for the guest's own line, handles the
/// monitor, and reports an orphan. What is added is the *calling* of those, with a cancellation a caller can reach
/// and a record the run can be audited from.
///
/// It lives in PC5.Core for one reason, and it is the reason the file is not in <c>PC5.App</c>: its dependencies
/// are four Core contracts (engine, plan, settings, machine) plus a log, and a session that reached for the
/// application's composition object could only ever be driven from a Windows GUI process — where no emulator and
/// no image exist. As it stands, <c>PC5.exe</c> drives this code on Windows and <c>PC5.Core.RealGuest.Tests</c>
/// drives the same code against a real guest on Linux, so the path the application runs is a path something has
/// actually executed.
///
/// Four rules, each because the alternative was a specific way to overstate:
///
/// 1. <strong>One lifecycle at a time, enforced by a gate and not by a look.</strong> The state machine cannot
///    serialise a start against a stop that arrives mid-boot, and <c>Starting → Stopping → Running</c> is not a
///    legal path: a reader of that failure would see a lifecycle bug rather than their own double click. The
///    semaphore makes the check ("is anything running?") and the act ("start it") one step, which is the property
///    the previous state check could only intend.
/// 2. <strong>A live process is not a booted guest.</strong> Only the engine's own <see cref="ExecutionStatus"/>
///    reaches the record and the caller, so a session can never report more than the engine observed.
/// 3. <strong>Cancellation kills on the way out.</strong> The token handed to the engine is the one this type
///    cancels, so a Stop during a boot ends the emulator instead of queueing behind it — and the backend's own
///    cancellation path is what files the survivor check.
/// 4. <strong>The record is written in every ending</strong>, including the refusal to start, because a session
///    that files only successes turns a reports directory into a highlight reel.
/// </summary>
public sealed class GuestSession : IDisposable
{
    public const string OutcomeBooted = "booted-observed-and-stopped";
    public const string OutcomeCancelled = "cancelled-by-request";
    public const string OutcomeRefused = "refused-before-start";
    public const string OutcomeFailed = "started-and-failed";

    private readonly IExecutionEngine engine;
    private readonly GuestLaunchPlan? plan;
    private readonly Pc5Settings settings;
    private readonly ExecutionStateMachine machine;
    private readonly ILog? log;
    private readonly GuestImageLoadResult? recordLoad;
    private readonly SemaphoreSlim gate = new(1, 1);
    private CancellationTokenSource? active;
    private bool disposed;

    public GuestSession(
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        Pc5Settings settings,
        ExecutionStateMachine machine,
        ILog? log = null,
        GuestImageLoadResult? recordLoad = null)
    {
        this.engine = engine ?? throw new ArgumentNullException(nameof(engine));
        this.plan = plan;
        this.settings = settings ?? throw new ArgumentNullException(nameof(settings));
        this.machine = machine ?? throw new ArgumentNullException(nameof(machine));
        this.log = log;
        this.recordLoad = recordLoad;
    }

    public ExecutionState State => machine.Current;

    /// <summary>
    /// The last status the engine reported, or null until this session has asked for one.
    ///
    /// A cached value and not a re-read, because a caller that redraws a view synchronously would otherwise have
    /// to await into it, and an <c>async void</c> redraw is a redraw that sometimes shows the previous
    /// lifecycle's state. What is cached is whatever the engine said at the end of the last operation, so the
    /// claim a person reads is a sentence PC5.Core produced about an attempt, and never a phrase this file made up.
    /// </summary>
    public ExecutionStatus? LastStatus { get; private set; }

    /// <summary>The claim line for a view, in the engine's words, with the absence said out loud.</summary>
    public string ClaimLine => LastStatus is { } status
        ? $"{status.Level}: {status.AllowableClaim()}"
        : "no lifecycle has run in this session; nothing is claimed about a guest";

    /// <summary>
    /// Start the configured guest and return once the guest has written its own completion line, or refuse with
    /// the reason. The returned string is the engine's <see cref="ExecutionStatus.AllowableClaim()"/> and nothing
    /// else: the sentence a caller shows is the sentence the status supports, computed in the engine.
    /// </summary>
    public async Task<string> StartAsync(CancellationToken caller = default)
    {
        var outcome = await RunAsyncCoreAsync(
            TimeSpan.Zero, DateTimeOffset.UtcNow, stopWhenDone: false, caller).ConfigureAwait(false);
        return outcome.Claim;
    }

    /// <summary>
    /// Start, hold the session for <paramref name="hold"/>, stop it, and return what the engine said. This is the
    /// shape a headless run needs and the shape a reviewer can check: one call, the whole lifecycle owned by the
    /// caller, and a record on disk in every ending.
    /// </summary>
    public Task<GuestSessionOutcome> RunAsync(TimeSpan hold, CancellationToken caller = default) =>
        RunAsyncCoreAsync(hold, DateTimeOffset.UtcNow, stopWhenDone: true, caller);

    /// <summary>Stop the guest this session started, and report the engine's status afterwards.</summary>
    public async Task<string> StopAsync(CancellationToken caller = default)
    {
        // Cancel before taking the gate: if a boot is mid-flight the cancellation is what reaches the emulator,
        // and a stop that waited for the poll loop to notice would be a stop that waits for a guest that is
        // already over. The order is the difference between "stopped during a boot" and "hung until the boot timed
        // out", and it is why `active` is read before `WaitAsync` rather than inside it.
        active?.Cancel();
        await gate.WaitAsync(caller).ConfigureAwait(false);
        try
        {
            var status = await StopCoreAsync(caller).ConfigureAwait(false);
            return $"stopped. {status.AllowableClaim()}";
        }
        finally
        {
            gate.Release();
        }
    }

    /// <summary>
    /// Stop on the way out of a UI event, blocking briefly and deliberately.
    ///
    /// A window's <c>Closed</c> handler has no await to return to, and the failure this prevents is the one the
    /// whole file is about: an <c>async void</c> stop that loses the race with process exit and leaves a QEMU
    /// running behind a closed window. The bound is a ceiling on patience and not a claim that the stop succeeded:
    /// when it expires, the log says an orphan is possible.
    /// </summary>
    public void StopOnClose(TimeSpan limit)
    {
        if (machine.Current is not (ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused))
        {
            return;
        }

        var stopping = StopAsync();
        if (!stopping.Wait(limit))
        {
            log?.Warn("ui.004", $"the guest was still being stopped {limit.TotalSeconds:0} s after the request; "
                                + "the emulator may survive this process, and PC5 will not pretend otherwise by "
                                + "waiting silently");
        }
    }

    private async Task<ExecutionStatus> StopCoreAsync(CancellationToken caller)
    {
        await engine.StopAsync(caller).ConfigureAwait(false);
        var status = await engine.GetStatusAsync(caller).ConfigureAwait(false);
        LastStatus = status;
        var finished = Interlocked.Exchange(ref active, null);
        finished?.Dispose();
        log?.Info("ui.003", $"lifecycle stopped ({status.State}); claim: {status.AllowableClaim()}");
        return status;
    }

    private async Task<GuestSessionOutcome> RunAsyncCoreAsync(
        TimeSpan hold,
        DateTimeOffset started,
        bool stopWhenDone,
        CancellationToken caller)
    {
        GuestImageLoadResult? refusedLoad = null;
        ExecutionStatus? observed = null;
        var stage = "refused-before-start";
        await gate.WaitAsync(caller).ConfigureAwait(false);
        try
        {
            if (machine.Current is ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused)
            {
                // Unreachable while every caller comes through this gate, and kept anyway: the state machine is
                // the shared object, and a second session over the same one must find the same refusal here.
                throw new Pc5Exception(
                    Pc5ErrorCategory.InvalidTransition,
                    $"a lifecycle is already in progress ({machine.Current})",
                    "stop the running lifecycle before starting another; PC5 runs one lifecycle at a time");
            }

            var configured = plan;
            if (configured is null && string.Equals(
                    engine.Id, GuestEngineFactory.BackendId, StringComparison.OrdinalIgnoreCase))
            {
                // The engine is the emulator's and there is nothing to hand it: the state a reader who set
                // `backend` without a `guestImageRecord` is in. The answer is the builder's own list of what its
                // record lacked -- not a start, and not the test backend instead.
                refusedLoad = recordLoad ?? GuestImageRecordReader.TryLoad(settings.GuestImageRecord ?? string.Empty);
                throw new Pc5Exception(
                    Pc5ErrorCategory.Configuration,
                    $"no guest can be started: {string.Join("; ", refusedLoad.Problems.Take(4))}",
                    "build the image with tools/guest_image.py, point guestImageRecord at the guest-evidence.json "
                    + $"it wrote, and start {GuestEngineFactory.BackendId} again; PC5 will not run an image it "
                    + "cannot identify, and will not fall back to a workload and call the difference cosmetic");
            }

            var configuration = configured?.ConfigurationFor(settings) ?? new ExecutionConfiguration
            {
                BackendId = engine.Id,
                GuestMemoryMiB = settings.GuestMemoryMiB,
                GuestProcessors = settings.GuestProcessors,
                StorageDirectory = settings.StorageDirectory,
                FirmwarePath = settings.FirmwarePath,
                Label = "interactive test workload from PC5.exe",
            };

            active = new CancellationTokenSource();
            stage = "compose";
            log?.Info(
                "ui.002",
                configured is null
                    ? $"start requested on backend {engine.Id} (label: {configuration.Label})"
                    : $"guest start requested on backend {engine.Id} (image {Shorten(configured.Record.Image.Sha256)}"
                      + $", marker {configured.Record.BootMarker})");

            var support = await engine.ProbeAsync(active.Token).ConfigureAwait(false);
            stage = "probe";
            if (!support.Supported)
            {
                // The probe's own sentence, before an image is opened or a process is named. On a host with no
                // emulator this is the whole truth of the run, and a session that carried on would produce a
                // failure whose reason had already been read and discarded.
                throw new Pc5Exception(
                    Pc5ErrorCategory.Capability,
                    $"the host cannot run this backend: {support.Reason}",
                    "install or name the emulator in emulatorPath, or select the test backend; PC5 reports a host "
                    + "that cannot start one rather than starting nothing and calling that a guest");
            }

            // A refusal inside `InitializeAsync` is still attributed to the stage before it, and `Classify` maps
            // any stage short of a started boot to `refused-before-start`: no process had been created, so the
            // honest word for it is the refusal's own and not a failure of a guest.
            await engine.InitializeAsync(configuration, active.Token).ConfigureAwait(false);
            stage = "boot-wait";
            await engine.StartAsync(active.Token).ConfigureAwait(false);
            stage = "started";

            if (hold > TimeSpan.Zero)
            {
                // The session is *maintained* here, which is the half a start-and-stop pair skips: the guest keeps
                // running while the caller keeps the lifecycle, and the hold is the window in which a `Running`
                // status means something that was measured rather than sampled once.
                stage = "hold";
                await Task.Delay(hold, active.Token).ConfigureAwait(false);
            }

            observed = await engine.GetStatusAsync().ConfigureAwait(false);
            LastStatus = observed;
            var final = stopWhenDone
                ? await StopCoreAsync(caller).ConfigureAwait(false)
                : observed;
            var succeeded = new GuestSessionOutcome
            {
                Outcome = OutcomeBooted,
                Status = observed,
                FinalStatus = final,
                StartedAtUtc = started,
                EndedAtUtc = DateTimeOffset.UtcNow,
            };
            await GuestSessionRecord.WriteAsync(log, settings, machine, engine, configured, succeeded, refusedLoad)
                .ConfigureAwait(false);
            return succeeded;
        }
        catch (Exception exception)
        {
            var status = await SafeStatusAsync().ConfigureAwait(false);
            var outcome = new GuestSessionOutcome
            {
                // Which half it died in is the difference between "we never asked the host for a process" and "the
                // guest was running and then stopped being observable", and a reader of the report needs those two
                // spelled differently.
                Outcome = Classify(stage, exception),
                Status = observed ?? status,
                FinalStatus = status,
                Problems = refusedLoad?.Problems ?? new[] { $"{exception.GetType().Name}: {exception.Message}" },
                StartedAtUtc = started,
                EndedAtUtc = DateTimeOffset.UtcNow,
            };
            await GuestSessionRecord.WriteAsync(log, settings, machine, engine, plan, outcome, refusedLoad)
                .ConfigureAwait(false);
            log?.Error("ui.005", $"the lifecycle ended as {outcome.Outcome}: {exception.Message}");
            throw;
        }
        finally
        {
            if (stage is not ("boot-wait" or "started" or "hold"))
            {
                // Nothing is running to cancel, so the source goes with the refusal. On every other path it stays
                // live until `StopCoreAsync` takes it, because the one thing it exists for is a Stop that arrives
                // while a boot is in flight -- and a source disposed at the end of `StartAsync` would turn that
                // Stop into a no-op that still returns a green "stopped".
                var cancellation = Interlocked.Exchange(ref active, null);
                cancellation?.Dispose();
            }

            gate.Release();
        }
    }

    /// <summary>
    /// The one place an ending is named, so the record and its reader cannot disagree about what happened.
    ///
    /// A cancellation is <see cref="OutcomeCancelled"/> once the emulator had been reached — the caller asked, the
    /// backend killed the process, nothing failed — and <see cref="OutcomeRefused"/> before that, because nothing
    /// was started and the refusal's own words are the honest ones. Anything that reached a live process and did
    /// not end cleanly is <see cref="OutcomeFailed"/>, the boot timeout included, which the backend has already
    /// filed as a refusal carrying the guest's last line.
    /// </summary>
    private static string Classify(string stage, Exception exception) => (exception, stage) switch
    {
        (OperationCanceledException, "boot-wait" or "started" or "hold") => OutcomeCancelled,
        (OperationCanceledException, _) => OutcomeRefused,
        (_, "boot-wait" or "started" or "hold") => OutcomeFailed,
        _ => OutcomeRefused,
    };

    /// <summary>The status as the engine reports it, or a status that says the engine could not be asked.</summary>
    private async Task<ExecutionStatus> SafeStatusAsync()
    {
        try
        {
            return await engine.GetStatusAsync().ConfigureAwait(false);
        }
        catch (Exception exception)
        {
            log?.Warn("ui.006", $"status unread after {exception.GetType().Name}");
            return new ExecutionStatus
            {
                State = machine.Current,
                Guest = GuestKind.None,
                Level = EvidenceLevel.Research,
                BackendId = engine.Id,
                Detail = $"the engine threw ({exception.GetType().Name}) and its status could not be read; this "
                         + "record files the attempt as unobserved rather than guessing a state for it",
            };
        }
    }

    private static string Shorten(string value) => value.Length <= 12 ? value : value[..12];

    public void Dispose()
    {
        if (disposed)
        {
            return;
        }

        disposed = true;
        active?.Cancel();
        active?.Dispose();
        active = null;
        gate.Dispose();
    }
}
