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
        GuestMachine = Record.QemuMachine,
        GuestAcceleration = Record.QemuAcceleration,
        GuestCpuModel = Record.QemuCpuModel,
        // Both image files, the marker and the virtual CPU profile come from the builder's record and neither is
        // inferred from host CPUID. The backend checks these values against the final argv before process creation.
        GuestImage = Record.Image,
        GuestInitramfs = Record.Initramfs,
        BootMarker = Record.BootMarker,
        ExpectedBootLine = Record.ExpectedBootLine,
        BootTimeout = TimeSpan.FromSeconds(Math.Max(5, settings.BootTimeoutSeconds)),
        Label = string.Format(
            CultureInfo.InvariantCulture,
            "generic guest nonce {0} started by PC5.exe on {1}",
            Record.Nonce,
            DateTimeOffset.UtcNow.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture)),
    };
}

/// <summary>One lifecycle result, in the words the engine used about itself. Interactive Start may leave it active.</summary>
public sealed record GuestSessionOutcome
{
    /// <summary>Which of the five endings this was. A closed set because "it sort of ran" is the sentence a reader
    /// would have to interpret, and an interpretation is where an overstatement starts.</summary>
    public required string Outcome { get; init; }

    /// <summary>The status as the engine reported it while the guest was observed, or at the moment the attempt
    /// ended. It is the status the claim sentence belongs to.</summary>
    public required ExecutionStatus Status { get; init; }

    /// <summary>
    /// The last status this operation sampled: after Stop when <see cref="TeardownCompleted"/> is true, or the
    /// current status when an interactive Start deliberately leaves the guest running.
    ///
    /// A separate field because one status cannot hold both facts honestly: <see cref="ExecutionStatus"/> describes
    /// the state a lifecycle is in *now*, so a status after a stop cannot also preserve the observation made while
    /// the guest was running. The record labels a live snapshot separately rather than calling it teardown.
    /// </summary>
    public required ExecutionStatus FinalStatus { get; init; }

    public IReadOnlyList<string> Problems { get; init; } = Array.Empty<string>();

    /// <summary>True only when this session's stop operation returned before the record was written.</summary>
    public bool TeardownCompleted { get; init; }

    public DateTimeOffset StartedAtUtc { get; init; }

    public DateTimeOffset EndedAtUtc { get; init; }

    /// <summary>The claim the observation supports. On a refusal the engine's status says what it says, and the
    /// first sentence a reader needs is the refusal's own — which is why <see cref="Problems"/> is printed beside
    /// it by the window rather than folded into this string.</summary>
    public string Claim => Status.AllowableClaim();

    public string Detail => Status.Detail;

    public bool ObservedBoot => Outcome is GuestSession.OutcomeBooted or GuestSession.OutcomeRunning;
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
    public const string OutcomeRunning = "booted-observed-and-running";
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
    private readonly SemaphoreSlim stopGate = new(1, 1);
    private readonly object activeSync = new();
    private CancellationTokenSource? active;
    private string? pendingTeardownRecordPath;
    private GuestSessionOutcome? pendingTeardownOutcome;
    private bool stopPending;
    private bool stopCompleted;
    private bool backendStopCompleted;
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
    /// True while this session owns a start attempt, including the selected-engine preflight before the backend
    /// has moved the shared machine into <see cref="ExecutionState.Initializing"/>.
    /// </summary>
    public bool HasActiveAttempt
    {
        get
        {
            lock (activeSync)
            {
                return active is not null;
            }
        }
    }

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
    /// the reason. On success the guest remains running until <see cref="StopAsync"/>; its report therefore labels
    /// the current status and does not claim teardown. The returned string is the engine's
    /// <see cref="ExecutionStatus.AllowableClaim()"/> and nothing else: the sentence a caller shows is the sentence
    /// the status supports, computed in the engine.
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
        await stopGate.WaitAsync(caller).ConfigureAwait(false);
        try
        {
            CancellationTokenSource? current;
            lock (activeSync)
            {
                stopPending = true;
                current = active;
            }

            // A start registers its cancellation source before it can queue on the lifecycle gate. Marking stop as
            // pending first prevents a new start from slipping in after this cancellation and then escaping it.
            Cancel(current);
            await gate.WaitAsync(CancellationToken.None).ConfigureAwait(false);
            try
            {
                // Once a stop has been accepted, finish teardown even if the caller later cancels. Returning early
                // here would discard process ownership at the exact point the caller asked us to clean it up.
                // A failure path may already have completed that same teardown while this caller waited for `gate`;
                // reuse its observed status rather than issuing a second stop after the race has resolved.
                var status = CompletedStopStatus();
                if (status is null)
                {
                    if (machine.Current is ExecutionState.Starting or ExecutionState.Running
                        or ExecutionState.Paused or ExecutionState.Stopping)
                    {
                        status = await StopCoreAsync(CancellationToken.None).ConfigureAwait(false);
                    }
                    else
                    {
                        // A Start can be cancelled while a backend is still initializing. Once its operation has
                        // left the gate, a failed/ready/unsupported state has no guest process to stop; asking a
                        // backend such as the test workload to move Failed -> Stopping would replace the original
                        // cancellation with an illegal-transition error. Preserve its actual status instead.
                        status = await SafeStatusAsync().ConfigureAwait(false);
                        LastStatus = status;
                        lock (activeSync)
                        {
                            stopCompleted = true;
                        }

                        ReleaseActive();
                    }
                }

                var backendStopReturned = BackendStopCompleted();
                await UpdateActiveRecordAfterStopAsync(status, backendStopReturned).ConfigureAwait(false);
                return status.State == ExecutionState.Stopped
                    ? $"stopped. {status.AllowableClaim()}"
                    : $"stop completed with {status.State}. {status.AllowableClaim()}";
            }
            finally
            {
                gate.Release();
            }
        }
        finally
        {
            lock (activeSync)
            {
                stopPending = false;
            }

            stopGate.Release();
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
        if (!HasActiveAttempt && machine.Current is not (ExecutionState.Initializing or ExecutionState.Starting
            or ExecutionState.Running or ExecutionState.Paused or ExecutionState.Stopping))
        {
            return;
        }

        // The backend has not entered Initializing yet while selected-engine preflight is in flight, but it is
        // still this session's cancellable start attempt. A closed window must not allow that probe to finish and
        // launch a guest after the UI that owned it has disappeared.
        var stopping = StopAsync();
        try
        {
            if (!stopping.Wait(limit))
            {
                // The close path cannot await, but its task still owns cleanup. Observe a late fault so an
                // unhandled teardown exception does not disappear after this synchronous wait has returned.
                _ = stopping.ContinueWith(
                    completed =>
                    {
                        var failure = completed.Exception?.GetBaseException();
                        if (failure is not null)
                        {
                            log?.Error("ui.004", $"window-close stop failed after the wait expired: "
                                                  + $"{failure.GetType().Name}: {failure.Message}; an emulator orphan may remain");
                        }
                    },
                    CancellationToken.None,
                    TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously,
                    TaskScheduler.Default);
                log?.Warn("ui.004", $"the guest was still being stopped {limit.TotalSeconds:0} s after the request; "
                                    + "the emulator may survive this process, and PC5 will not pretend otherwise by "
                                    + "waiting silently");
            }
        }
        catch (AggregateException exception)
        {
            var failure = exception.GetBaseException();
            log?.Error("ui.004", $"window-close stop failed with {failure.GetType().Name}: {failure.Message}; "
                                  + "an emulator orphan may remain");
        }
    }

    private CancellationTokenSource BeginActive(CancellationToken caller)
    {
        lock (activeSync)
        {
            if (disposed)
            {
                throw new ObjectDisposedException(nameof(GuestSession));
            }

            if (stopPending)
            {
                throw new Pc5Exception(
                    Pc5ErrorCategory.InvalidTransition,
                    "a guest stop is in progress",
                    "wait for the current stop to finish before starting another lifecycle");
            }

            if (active is not null)
            {
                throw new Pc5Exception(
                    Pc5ErrorCategory.InvalidTransition,
                    "a guest lifecycle is already active in this session",
                    "stop the current lifecycle before starting another; PC5 runs one lifecycle at a time");
            }

            pendingTeardownRecordPath = null;
            pendingTeardownOutcome = null;
            stopCompleted = false;
            backendStopCompleted = false;
            active = CancellationTokenSource.CreateLinkedTokenSource(caller);
            return active;
        }
    }

    private void Cancel(CancellationTokenSource? current)
    {
        try
        {
            current?.Cancel();
        }
        catch (ObjectDisposedException)
        {
            // A concurrently completed attempt already released its source; there is nothing left to cancel.
        }
        catch (AggregateException exception)
        {
            log?.Warn("ui.007", $"a lifecycle cancellation callback failed: {exception.GetType().Name}");
        }
    }

    private void ReleaseActive(CancellationTokenSource? expected = null)
    {
        CancellationTokenSource? finished = null;
        lock (activeSync)
        {
            if (active is not null && (expected is null || ReferenceEquals(active, expected)))
            {
                finished = active;
                active = null;
            }
        }

        finished?.Dispose();
    }

    private bool IsStopPending()
    {
        lock (activeSync)
        {
            return stopPending;
        }
    }

    private bool IsLifecycleInProgress() => machine.Current is ExecutionState.Starting or ExecutionState.Running
        or ExecutionState.Paused or ExecutionState.Stopping;

    private ExecutionStatus? CompletedStopStatus()
    {
        lock (activeSync)
        {
            return stopCompleted && active is null ? LastStatus : null;
        }
    }

    private bool BackendStopCompleted()
    {
        lock (activeSync)
        {
            return backendStopCompleted;
        }
    }

    private async Task<ExecutionStatus> StopCoreAsync(CancellationToken caller)
    {
        await engine.StopAsync(caller).ConfigureAwait(false);
        lock (activeSync)
        {
            backendStopCompleted = true;
        }

        var status = await engine.GetStatusAsync(caller).ConfigureAwait(false);
        LastStatus = status;
        lock (activeSync)
        {
            stopCompleted = true;
        }

        ReleaseActive();
        log?.Info("ui.003", $"lifecycle stopped ({status.State}); claim: {status.AllowableClaim()}");
        return status;
    }

    private async Task UpdateActiveRecordAfterStopAsync(ExecutionStatus status, bool teardownCompleted)
    {
        if (pendingTeardownRecordPath is not { } path || pendingTeardownOutcome is not { } started)
        {
            return;
        }

        var completedOutcome = started with
        {
            Outcome = started.Outcome == OutcomeRunning
                ? status.State == ExecutionState.Stopped ? OutcomeBooted : OutcomeFailed
                : started.Outcome,
            FinalStatus = status,
            Problems = status.State == ExecutionState.Stopped
                ? started.Problems
                : started.Problems.Concat(new[]
                {
                    teardownCompleted
                        ? $"stop returned {status.State}: {status.Detail}"
                        : $"no backend stop was issued from non-active state {status.State}: {status.Detail}",
                }).ToArray(),
            TeardownCompleted = teardownCompleted,
            EndedAtUtc = DateTimeOffset.UtcNow,
        };
        var updatedPath = await GuestSessionRecord.UpdateAfterTeardownAsync(
            log, settings, machine, engine, plan, completedOutcome, recordLoad, path).ConfigureAwait(false);
        if (updatedPath is not null)
        {
            pendingTeardownRecordPath = null;
            pendingTeardownOutcome = null;
        }
    }

    private async Task<GuestSessionOutcome> RunAsyncCoreAsync(
        TimeSpan hold,
        DateTimeOffset started,
        bool stopWhenDone,
        CancellationToken caller)
    {
        GuestImageLoadResult? refusedLoad = null;
        ExecutionStatus? observed = null;
        CancellationTokenSource? lifecycle = null;
        var enteredGate = false;
        var teardownCompleted = false;
        var stage = "refused-before-start";
        try
        {
            // Registration is inside the attempt's try/catch too: a duplicate start, a start racing a stop, or a
            // call after disposal is itself a refusal that must be filed, not an exception that bypasses the record.
            lifecycle = BeginActive(caller);
            await gate.WaitAsync(lifecycle.Token).ConfigureAwait(false);
            enteredGate = true;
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

            stage = "compose";
            log?.Info(
                "ui.002",
                configured is null
                    ? $"start requested on backend {engine.Id} (label: {configuration.Label})"
                    : $"guest start requested on backend {engine.Id} (image {Shorten(configured.Record.Image.Sha256)}"
                      + $", marker {configured.Record.BootMarker})");

            var preflight = await ExecutionPreflight.CaptureAsync(engine, lifecycle.Token).ConfigureAwait(false);
            stage = "probe";
            LastStatus = preflight.Status;
            if (preflight.Refusal() is { } preflightRefusal)
            {
                // The engine's probe and status are checked against the ceiling it declared before use. This is
                // also the same assessment the diagnostics view files; a backend that exceeds its own contract
                // cannot pass the UI's preflight and then start through a different, weaker rule here.
                throw preflightRefusal;
            }

            // A refusal inside `InitializeAsync` is still attributed to the stage before it, and `Classify` maps
            // any stage short of a started boot to `refused-before-start`: no process had been created, so the
            // honest word for it is the refusal's own and not a failure of a guest.
            await engine.InitializeAsync(configuration, lifecycle.Token).ConfigureAwait(false);
            stage = "boot-wait";
            await engine.StartAsync(lifecycle.Token).ConfigureAwait(false);
            stage = "started";

            if (hold > TimeSpan.Zero)
            {
                // The session is *maintained* here, which is the half a start-and-stop pair skips: the guest keeps
                // running while the caller keeps the lifecycle, and the hold is the window in which a `Running`
                // status means something that was measured rather than sampled once.
                stage = "hold";
                await Task.Delay(hold, lifecycle.Token).ConfigureAwait(false);
            }

            observed = await engine.GetStatusAsync().ConfigureAwait(false);
            LastStatus = observed;
            ExecutionStatus final;
            if (stopWhenDone)
            {
                final = await StopCoreAsync(CancellationToken.None).ConfigureAwait(false);
                teardownCompleted = true;
            }
            else
            {
                final = observed;
            }

            var succeeded = new GuestSessionOutcome
            {
                Outcome = stopWhenDone ? OutcomeBooted : OutcomeRunning,
                Status = observed,
                FinalStatus = final,
                TeardownCompleted = teardownCompleted,
                StartedAtUtc = started,
                EndedAtUtc = DateTimeOffset.UtcNow,
            };
            var recordPath = await GuestSessionRecord.WriteAndReturnPathAsync(
                log, settings, machine, engine, configured, succeeded, refusedLoad).ConfigureAwait(false);
            if (!succeeded.TeardownCompleted && recordPath is not null)
            {
                pendingTeardownRecordPath = recordPath;
                pendingTeardownOutcome = succeeded;
            }

            return succeeded;
        }
        catch (Exception exception)
        {
            if (machine.Current == ExecutionState.Initializing
                && ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
            {
                // A backend may throw while preparing a path or another host-side input before it has a chance to
                // record its own terminal state. Do not leave the shared UI machine stuck in Initializing, where
                // the next preflight must correctly refuse to overlap rather than recover. The session can name
                // this attempt as failed because no guest process has been entered yet.
                machine.MoveTo(ExecutionState.Failed,
                    $"backend initialization did not complete: {exception.GetType().Name}");
            }

            // Preserve what the engine says before teardown. Asking only after cleanup would turn a guest that
            // reached Running and then failed into a record whose two statuses both say Stopped, erasing the
            // observation the failure path is supposed to file.
            var statusAtFailure = await SafeStatusAsync().ConfigureAwait(false);
            if (stage is ("boot-wait" or "started" or "hold")
                && IsLifecycleInProgress() && !IsStopPending())
            {
                // A failure after start needs cleanup for both API shapes. An explicit Stop owns cleanup once it
                // has been accepted, so the cancelled operation leaves teardown to that caller rather than issuing
                // a second Stop concurrently or serially.
                try
                {
                    await StopCoreAsync(CancellationToken.None).ConfigureAwait(false);
                    teardownCompleted = true;
                }
                catch (Exception cleanupException)
                {
                    log?.Warn(
                        "ui.007",
                        $"cleanup after {exception.GetType().Name} also failed with "
                        + cleanupException.GetType().Name + "; the final status is read separately");
                }
            }

            teardownCompleted |= BackendStopCompleted();
            var finalStatus = await SafeStatusAsync().ConfigureAwait(false);
            LastStatus = finalStatus;
            var outcome = new GuestSessionOutcome
            {
                // Which half it died in is the difference between "we never asked the host for a process" and "the
                // guest was running and then stopped being observable", and a reader of the report needs those two
                // spelled differently.
                Outcome = Classify(stage, exception),
                Status = observed ?? statusAtFailure,
                FinalStatus = finalStatus,
                Problems = refusedLoad?.Problems ?? new[] { $"{exception.GetType().Name}: {exception.Message}" },
                TeardownCompleted = teardownCompleted,
                StartedAtUtc = started,
                EndedAtUtc = DateTimeOffset.UtcNow,
            };
            var recordPath = await GuestSessionRecord.WriteAndReturnPathAsync(
                log, settings, machine, engine, plan, outcome, refusedLoad).ConfigureAwait(false);
            if (!teardownCompleted
                && stage is ("boot-wait" or "started" or "hold")
                && IsLifecycleInProgress()
                && recordPath is not null)
            {
                pendingTeardownRecordPath = recordPath;
                pendingTeardownOutcome = outcome;
            }

            log?.Error("ui.005", $"the lifecycle ended as {outcome.Outcome}: {exception.Message}");
            throw;
        }
        finally
        {
            var mayNeedExplicitStop = stage is ("boot-wait" or "started" or "hold")
                                     && IsLifecycleInProgress();
            if (lifecycle is not null && !mayNeedExplicitStop)
            {
                // A non-active engine status has no live lifecycle for a later Stop to own. Release even when the
                // backend failed before entering Starting; otherwise the cancelled/failed attempt would strand the
                // session's active source and block a legitimate retry. An accepted Stop keeps its own reservation
                // through stopPending while it waits for this gate.
                ReleaseActive(lifecycle);
            }

            if (enteredGate)
            {
                gate.Release();
            }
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
        CancellationTokenSource? current;
        lock (activeSync)
        {
            if (disposed)
            {
                return;
            }

            disposed = true;
            current = active;
        }

        // This synchronous contract can request cancellation but cannot await ownership of the process. The active
        // operation remains responsible for releasing its source and semaphore; disposing either underneath its
        // await would turn a cancellation into an ObjectDisposedException and can strand the child process.
        Cancel(current);
    }
}
