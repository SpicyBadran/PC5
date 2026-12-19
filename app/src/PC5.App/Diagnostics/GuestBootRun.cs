using System.Globalization;
using Pc5.Core.Diagnostics;
using Pc5.Core.Execution;
using Pc5.Core.Logging;
using Pc5.Core.Lifecycle;

namespace Pc5.App.Diagnostics;

/// <summary>
/// The headless guest run: the application starts a guest, holds it, stops it, and exits with its own verdict.
///
/// It exists because the question RUN 28 asks — did <c>PC5.exe</c> start a guest, observe it, maintain the
/// session, shut it down and verify cleanup — has no answer that a window can give to a machine. A CI runner has a
/// user session and no desktop to look at, and a person with a screen cannot be asked to certify a lifecycle in a
/// log. So this path takes the same <see cref="HostComposition"/>, the same <see cref="GuestSession"/>, the same
/// <see cref="GuestEngineFactory"/> decision and the same engine the window drives, and adds only what a
/// non-interactive host needs: a bounded hold, a verdict line, and an exit code.
///
/// What it does *not* do is decide anything about evidence. The outcome string is
/// <see cref="GuestSessionOutcome.Outcome"/>, the claim is
/// <see cref="ExecutionStatus.AllowableClaim()"/>, the level is what the engine reported, and the record is
/// <see cref="GuestSessionRecord"/>'s file. The exit code is derived from the outcome and nothing else:
/// <c>0</c> only for a session that booted, held and stopped; <c>4</c> for a refusal, a failure or a cancellation,
/// with the reason in the log; <c>3</c> if this runner itself threw. A marker that could be printed for a run where
/// no guest was observed would be the same mistake as a green step over an experiment that did not happen, which is
/// the rule the <c>real-guest</c> job is built on.
/// </summary>
public static class GuestBootRun
{
    /// <summary>The flag the shell looks for, before any XAML type is touched — as <see cref="StartupSelfCheck"/>
    /// must be, for the same reason: nothing here may depend on a window existing.</summary>
    public const string Argument = "--guest-boot";

    /// <summary>The line a CI step greps for. Its suffixes are <see cref="StartupSelfCheck"/>'s constants, because
    /// one vocabulary for "this headless run reached a verdict" is worth more than two that can drift. It is a
    /// *log* line and not stdout: <c>PC5.exe</c> is a <c>WinExe</c>, the self-check's marker arrived through
    /// <c>FileLog</c> and nothing else, and a second channel would be a second place a reader could look and find
    /// nothing.</summary>
    public const string ResultMarker = "pc5.guestboot.result";

    public static string PassedLine => ResultMarker + StartupSelfCheck.PassedSuffix;

    /// <summary>How long the session is held after the guest's completion line arrives. A hold of zero proves a
    /// start and a stop; a hold of seconds proves the application *maintained* the lifecycle while the guest ran,
    /// which is the half of the objective a start-and-stop pair cannot show.</summary>
    public const string HoldSecondsVariable = "PC5_GUEST_HOLD_SECONDS";

    public static TimeSpan DefaultHold { get; } = TimeSpan.FromSeconds(5);

    public static bool Requested() =>
        Environment.GetCommandLineArgs().Any(a => string.Equals(a, Argument, StringComparison.Ordinal));

    public static TimeSpan HoldFromEnvironment()
    {
        var raw = Environment.GetEnvironmentVariable(HoldSecondsVariable);
        if (string.IsNullOrWhiteSpace(raw))
        {
            return DefaultHold;
        }

        // A malformed value is reported by falling back to the default rather than by refusing to run: this
        // number is a patience setting and not a claim, and a run whose hold was 5 s instead of a mistyped value
        // still says exactly what it did in its own record.
        return double.TryParse(raw.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var seconds)
               && seconds >= 0 && seconds <= 600
            ? TimeSpan.FromSeconds(seconds)
            : DefaultHold;
    }

    /// <summary>Run one owned guest lifecycle to its end and return the process's exit code.</summary>
    public static async Task<int> RunAsync(HostComposition host, CancellationToken cancellation = default)
    {
        var engine = host.Services.Resolve<IExecutionEngine>();
        var failures = new List<string>();
        void Report(string name, bool passed, string observed)
        {
            // One channel, the one that is known to arrive. Each check is a log line and the pass line is the last
            // thing written before the log is flushed, which is what makes `--diagnostics` and this mode readable
            // by the same step.
            if (passed)
            {
                host.Log.Info("guestboot", $"{name}: {observed}");
            }
            else
            {
                failures.Add(name);
                host.Log.Error("guestboot", $"{name} failed: {observed}");
            }
        }

        Report("engine-is-not-the-test-workload",
            engine is not Pc5TestBackend,
            $"backend `{engine.Id}` ({engine.DisplayName})");

        if (engine is Pc5TestBackend)
        {
            // Refused here, in this diagnostic's own name, before a lifecycle is owned. The shipped default has no
            // guest image plan, so asking the session to run one meant probing a workload, starting it, and then
            // sitting in the hold for exactly `PC5_GUEST_HOLD_SECONDS` -- 120 s, which is also the deadline the
            // launch job gave this leg -- so the process was killed before it could write the verdict it was being
            // judged on, and the job read that silence as a fact about the emulator. A control has to answer, not
            // run out of time.
            //
            // The predicate is the engine and deliberately not `host.GuestPlan is null`: a selected emulator whose
            // record was refused has no plan either, and that leg must still reach `GuestSession`, because the
            // session's own guard -- refusing PS5 material before an emulator is named -- is the thing the run is
            // there to prove. Short-circuiting on the missing plan would have replaced a control with a check on
            // the way past it, which is how a green job starts meaning less without meaning anything falsely.
            Report("guest-lifecycle-completed", false,
                "refused before a lifecycle was owned: the shipped default backend owns no guest image plan, and "
                + "--guest-boot is not satisfied by a workload that only looks like a chosen lifecycle");
            host.Log.Error("guestboot",
                $"{ResultMarker}{StartupSelfCheck.FailedPrefix} {string.Join("; ", failures)}");
            return StartupSelfCheck.ExitCheckFailed;
        }

        GuestSessionOutcome? finished = null;
        string? refusal = null;
        try
        {
            // The host's session and not a local one: the gate that keeps a start and a stop from overlapping is
            // worth having only if it is the same gate every caller passes through, and the window is the other
            // caller. A `using` here would also be a bug with a smile on its face — the session is shared, and
            // disposing a shared object on the way out of one run is how the next run finds a closed gate.
            finished = await host.GuestLifecycle
                .RunAsync(HoldFromEnvironment(), cancellation)
                .ConfigureAwait(false);
        }
        catch (Exception exception)
        {
            refusal = $"{exception.GetType().Name}: {exception.Message}";
        }

        if (finished is null)
        {
            Report("guest-lifecycle-completed", false, refusal ?? "no outcome was returned");
            host.Log.Error("guestboot",
                $"{ResultMarker}{StartupSelfCheck.FailedPrefix} {string.Join("; ", failures)}");
            return StartupSelfCheck.ExitCheckFailed;
        }

        // `ObservedBoot` rather than a comparison with the string, so that the definition of "booted" stays in
        // one place: the outcome's own type, which is also what the record files.
        var observedBoot = finished.ObservedBoot;
        Report("guest-lifecycle-completed", observedBoot, finished.Outcome);
        Report("completion-line-observed", observedBoot, finished.Detail);
        Report("session-was-held", observedBoot && finished.EndedAtUtc > finished.StartedAtUtc,
            $"{(finished.EndedAtUtc - finished.StartedAtUtc).TotalSeconds:0.###} s");
        // Not `claim == status.AllowableClaim()`, which would be true by construction and worth nothing. The
        // property worth asserting is that the session's own record did not exceed the ceiling the engine
        // declared before it was used, and that the teardown half reached a state that means "not running".
        Report("observation-stays-under-the-declared-ceiling",
            finished.Status.Level <= engine.MaximumEvidenceLevel
            && finished.FinalStatus.Level <= engine.MaximumEvidenceLevel,
            $"observed {finished.Status.Level}, after teardown {finished.FinalStatus.Level}, "
            + $"ceiling {engine.MaximumEvidenceLevel}");
        Report("lifecycle-ended-outside-a-running-state",
            finished.FinalStatus.State is not (ExecutionState.Running or ExecutionState.Paused
                                                or ExecutionState.Starting),
            $"the engine's final state was {finished.FinalStatus.State}");
        Report("no-guest-overstatement",
            !(engine.MaximumEvidenceLevel > EvidenceLevel.GenericGuest),
            $"the backend's ceiling is {engine.MaximumEvidenceLevel} and its status said {finished.Status.Level}");
        Report("session-record-written",
            host.Log.Tail(200).Contains(GuestSessionRecord.ResultMarker, StringComparison.Ordinal),
            "the record line is in PC5's own log, and the file is under PC5_HOME/reports");

        if (engine is EmulatedGuestBackend guest)
        {
            // The cleanup half of the objective, from the only observer that can report it: the backend looked at
            // the process after its own kill and said whether anything was still alive. `false` here is a
            // measurement; a missing block would be a silence, which is why the check below reads the engine and
            // not the record.
            Report("no-survivor-reported", !guest.SuspectedOrphan,
                guest.SuspectedOrphan
                    ? "a guest process was still alive at the backend's last look"
                    : "the backend saw its process end, and reported no survivor");
        }

        if (failures.Count == 0)
        {
            host.Log.Info("guestboot", PassedLine);
            return StartupSelfCheck.ExitPassed;
        }

        host.Log.Error("guestboot",
            $"{ResultMarker}{StartupSelfCheck.FailedPrefix} {string.Join("; ", failures)}");
        return StartupSelfCheck.ExitCheckFailed;
    }
}
