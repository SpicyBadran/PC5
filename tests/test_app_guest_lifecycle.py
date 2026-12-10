#!/usr/bin/env python3
"""RUN 28 phase C-E: the application owns a guest lifecycle, and says no more than that.

`app/tests/PC5.Core.Tests/` proves the C# behaviour where a .NET SDK exists. This file proves the *shape* where
one does not — which is the only host this repository can be reviewed from, and the reason five other tool gates
in `tests/` read C# source rather than trusting it. Six properties are pinned, each one a way the integration
could quietly become an overstatement:

1. **The engine is selected, not assumed.** One registration, chosen by the settings, with a refusal for a name
   the build does not have — never a fall-back to the test backend.
2. **The image's identity comes from the builder's record.** Nothing in `app/` may compute a digest to be verified
   against itself, or default a boot marker.
3. **The layers stay apart.** The window owns no lifecycle rule, the session owns no process, and PC5.Core owns
   no WinUI type.
4. **Cancellation and teardown are owned by the application.** A stop reaches the engine through a token the
   session can cancel; the boot's two cancellation halves share one idempotent failure record.
5. **The claim line is the engine's, and both statuses are filed** — the one that says a guest was observed, and
   the one that says nothing was left running.
6. **No PS5 claim, and no invented Windows proof.** The headless mode's exit code is derived from the engine's
   outcome, and every substitute-process path says it was a substitute.

Run: python3 -m unittest tests.test_app_guest_lifecycle
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app" / "src" / "PC5.App"
CORE = ROOT / "app" / "src" / "PC5.Core"
TESTS = ROOT / "app" / "tests" / "PC5.Core.Tests"


def source(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def code(text: str) -> str:
    """The file with its doc-comment lines removed.

    Every assertion in this file is about what the application *says when it runs*, and a `<c>` quote inside a
    comment restating a sentence that was deleted from the code is the file explaining its own history. Both belong
    to a reader; neither is a claim the program makes, so only the code is searched.
    """
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("///"))


def body(text: str, start_marker: str, end_marker: str = "") -> str:
    """The span from `start_marker` to `end_marker` (or the end), for assertions about one member."""
    start = text.index(start_marker)
    end = text.index(end_marker, start) if end_marker else len(text)
    return text[start:end]


class CompositionTests(unittest.TestCase):
    """Who owns the engine, and what happens when the settings name something else."""

    def setUp(self) -> None:
        self.app = source("app", "src", "PC5.App", "App.xaml.cs")
        self.factory = source("app", "src", "PC5.Core", "Execution", "GuestEngineFactory.cs")

    def test_exactly_one_engine_is_registered_and_it_comes_from_the_factory(self) -> None:
        # Both spellings of the same registration count: the import style is not the property. The property is
        # that exactly one component in the shipped graph may install an engine -- a second `Register<...>` would
        # let two components hold different truths about what is running, which is what the shared machine
        # two lines above the registration exists to prevent.
        compositions = re.findall(r"Services\.Register<(?:Pc5\.Core\.Execution\.)?IExecutionEngine>\(", self.app)
        self.assertEqual(1, len(compositions), "a second engine registration in the composition root")
        self.assertIn("GuestEngineFactory.Compose(log, settings, Machine)", self.app)
        self.assertIn("Services.Register<IExecutionEngine>(engine)", self.app)
        self.assertIn("using Pc5.Core.Execution;", self.app,
                      "the engine registered here is PC5.Core's contract, named by its namespace import")
        # The literal construction that used to be the only one is gone: keeping it beside the factory would put a
        # second, unreachable answer in the file a reader trusts.
        self.assertNotIn("new Pc5.Core.Execution.Pc5TestBackend(Machine, log)", self.app)

    def test_the_factory_maps_the_two_ids_and_refuses_a_third(self) -> None:
        for needle in ("KnownBackends.Contains(name)", "new UnsupportedBackend(name, machine, log)",
                       "new Pc5TestBackend(machine, log)",
                       "new EmulatedGuestBackend(configured, new ProcessGuestLauncher(), machine, log)"):
            self.assertIn(needle, self.factory, needle)
        # An unreadable record must not become the test backend. The engine stays the emulator's, and `null` plan
        # is what makes the session refuse at the moment a guest was asked for.
        self.assertIn("return (new EmulatedGuestBackend(options, new ProcessGuestLauncher(), machine, log), null, load)",
                      self.factory)

    def test_the_backend_ids_the_factory_compares_are_the_ones_the_settings_accept(self) -> None:
        settings = source("app", "src", "PC5.Core", "Configuration", "Pc5Settings.cs")
        declared = set(re.findall(r'"([a-z0-9-]+)"', settings[settings.index("KnownBackends ="):
                                                                settings.index("KnownBackends =") + 400]))
        factory_ids = set(re.findall(r'public const string \w+ = "([a-z0-9-]+)"', self.factory))
        self.assertTrue(factory_ids, "the factory names the ids it compares against, and the test needs them")
        self.assertEqual(factory_ids, declared & factory_ids,
                         f"the settings accept {sorted(declared)} but the factory branches on {sorted(factory_ids)}")

    def test_an_unknown_backend_refuses_in_its_own_name_and_declares_the_lowest_ceiling(self) -> None:
        refused = source("app", "src", "PC5.Core", "Execution", "UnsupportedBackend.cs")
        self.assertIn("EvidenceLevel MaximumEvidenceLevel => EvidenceLevel.Research", refused)
        self.assertIn("ExecutionState.Unsupported", refused,
                      "the state vocabulary already had a name for this; inventing a state would be the other way "
                      "a status stops meaning what it says")
        for verb in ("initialize", "start", "stop", "pause", "resume"):
            self.assertIn(f'RefuseAsync<object>("{verb}")' if verb != "pause" else f'RefuseAsync<PauseHandle>("{verb}")',
                          refused, f"{verb} must be refused, not silently accepted")


class ImageSupplyTests(unittest.TestCase):
    """An image the application identifies for itself is an image nothing verified."""

    def setUp(self) -> None:
        self.reader = source("app", "src", "PC5.Core", "Execution", "GuestImageRecord.cs")

    def test_no_digest_is_hashed_and_no_marker_invented_inside_the_application(self) -> None:
        for path in sorted(APP.rglob("*.cs")):
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("SHA256.HashData", text,
                                 f"{path.name} would be producing the value the backend is built to verify")
                self.assertNotIn("Convert.ToHexString", text, path.name)
                for marker in ("PC5-GUEST-BOOT-COMPLETE", "BOOT-COMPLETE", "BootMarker = \""):
                    self.assertNotIn(marker, text,
                                     f"{path.name} spells a completion marker: only the guest's builder may name one")

    def test_the_plan_takes_both_halves_from_the_record(self) -> None:
        self.plan = source("app", "src", "PC5.Core", "Execution", "GuestSession.cs")
        config = body(self.plan, "public ExecutionConfiguration ConfigurationFor", "};")
        self.assertIn("GuestImage = Record.Image", config)
        self.assertIn("BootMarker = Record.BootMarker", config)
        self.assertIn("BootTimeout = TimeSpan.FromSeconds(Math.Max(5, settings.BootTimeoutSeconds))", config)

    def test_the_reader_refuses_a_record_that_is_not_the_builders_own_shape(self) -> None:
        required = re.findall(r'\("([a-z_.]+)", "([^"]+)"\)', body(self.reader, "Required =", "};"))
        keys = [key for key, _ in required]
        for needed in ("experiment", "built_at", "marker.prefix", "marker.nonce", "kernel.path", "kernel.bytes",
                       "kernel.kind", "qemu.kernel", "qemu.serial"):
            self.assertIn(needed, keys, f"a builder record without `{needed}` must not load: {keys}")
        self.assertIn('kind is GuestKind.Ps5Component or GuestKind.Ps5SystemSoftware', self.reader)
        self.assertIn("PC5 cannot run PS5 material", self.reader)
        self.assertIn("will not try", self.reader)

    def test_the_settings_accept_a_record_path_and_refuse_a_relative_one(self) -> None:
        settings = source("app", "src", "PC5.Core", "Configuration", "Pc5Settings.cs")
        self.assertIn("public string? GuestImageRecord { get; init; }", settings)
        self.assertIn("GuestImageRecord is { Length: > 0 } record && PathChecks.IsRelative(record)", settings)
        # The default is *no* image: a settings default that named an image path would be the application
        # supplying the thing it claims only a builder may supply.
        self.assertIsNone(re.search(r'GuestImageRecord \{ get; init; \} = ', settings),
                          "GuestImageRecord must have no default")


class SeparationTests(unittest.TestCase):
    """No monolithic application service, in either direction."""

    def test_the_window_holds_no_lifecycle_rule_and_no_claim_of_its_own(self) -> None:
        window = source("app", "src", "PC5.App", "MainWindow.xaml.cs")
        self.assertNotIn("InitializeAsync", window)
        self.assertNotIn("StartAsync(", window.replace("viewModel.StartAsync", ""))
        self.assertNotIn("AllowableClaim", window, "the claim sentence is composed in PC5.Core and printed here")
        self.assertIn("viewModel.Observation", window)
        self.assertIn("this session observed:", window,
                      "the build ceiling line alone used to make a window that had booted a guest identical to "
                      "one that had started nothing")

    def test_the_view_model_delegates_and_keeps_no_hardcoded_result(self) -> None:
        model = code(source("app", "src", "PC5.App", "ViewModels", "LifecycleViewModel.cs"))
        self.assertIn("host.GuestLifecycle.StartAsync()", model)
        # the app-side wiring is one expression long, and nothing else in `PC5.App` may name the engine's members
        composition = source("app", "src", "PC5.App", "App.xaml.cs")
        self.assertIn("new GuestSession(\n        Services.Resolve<IExecutionEngine>(), GuestPlan, Settings, "
                      "Machine, Log, GuestRecordLoad);", composition)
        self.assertEqual(1, composition.count("new GuestSession("), "a second session would be a second gate")
        # The lifetime of the shared session is a stated decision, not a gap: a `Dispose` on the window's
        # `Closed` path would close the gate the headless run is standing on.
        self.assertIn("It is process-lifetime and never disposed", composition,
                      "the shared session's lifetime has to be written down where it is created")
        self.assertNotIn("GuestLifecycle.Dispose()", composition,
                         "disposing the shared session from the shell would break the other caller")
        self.assertIn("host.GuestLifecycle.StopAsync()", model)
        self.assertNotIn('"stopped. no guest of any kind is running"', model,
                         "that sentence was true of every run this build had ever had, which is why it was "
                         "hard-coded and why it cannot survive an application that starts a guest")
        # No configuration built in the view model any more: an image and a marker are a plan's business.
        self.assertNotIn("new ExecutionConfiguration", model)

    def test_core_never_names_a_window_and_the_session_never_starts_a_process(self) -> None:
        for path in sorted(CORE.rglob("*.cs")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("Microsoft.UI", text, path.name)
            self.assertNotIn("Windows.UI", text, path.name)
        session = source("app", "src", "PC5.Core", "Execution", "GuestSession.cs")
        for forbidden in ("Process.Start", "GuestProcessSpec", "File.AppendAllText"):
            self.assertNotIn(forbidden, session,
                             "the session drives `IExecutionEngine`; reaching past it for a process would be a "
                             "second guest lifecycle competing with the tested one")

    def test_the_real_backend_is_reused_and_no_second_emulator_path_appears(self) -> None:
        """The files allowed to construct the emulator backend, and nobody else.

        The count inside each of them is not what matters — unit and readiness-preflight fixtures drive the same
        type through a fake launcher that refuses process creation. What matters is that the list of *files* is
        closed: the application's factory, the real-guest harness, and the two test files that exercise the backend
        and the shared readiness report. A construction elsewhere would be a second guest lifecycle competing with
        the tested one, which is the failure this phase's brief names.
        """
        allowed = {"app/src/PC5.Core/Execution/GuestEngineFactory.cs",
                   "app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs",
                   "app/tests/PC5.Core.Tests/RuntimeReadinessReportTests.cs",
                   "app/tests/PC5.Core.RealGuest.Tests/RealGuestBootTests.cs"}
        found = {str(path.relative_to(ROOT)) for path in (ROOT / "app").rglob("*.cs")
                 if re.search(r"new EmulatedGuestBackend\(", path.read_text(encoding="utf-8"))}
        self.assertEqual(found, found & allowed, f"an emulator backend is constructed outside the closed set: "
                         f"{sorted(found - allowed)}")
        self.assertIn("app/src/PC5.Core/Execution/GuestEngineFactory.cs", found,
                      "the shipped composition must actually reach the backend that has booted a guest")


class CancellationAndTeardownTests(unittest.TestCase):
    """Cancellation during boot, one lifecycle at a time, and no orphan narrated as a stop."""

    def setUp(self) -> None:
        self.session = source("app", "src", "PC5.Core", "Execution", "GuestSession.cs")
        self.backend = source("app", "src", "PC5.Core", "Execution", "EmulatorGuestBackend.cs")

    def test_a_stop_reaches_a_booting_guest_before_it_queues_behind_it(self) -> None:
        stop = body(self.session, "public async Task<string> StopAsync", "private async Task<ExecutionStatus>")
        self.assertIn("await stopGate.WaitAsync(caller).ConfigureAwait(false);", stop)
        pending = stop.index("stopPending = true")
        cancel = stop.index("Cancel(current)")
        gate = stop.index("await gate.WaitAsync(CancellationToken.None).ConfigureAwait(false);")
        self.assertLess(pending, cancel,
                        "a new start must see the pending stop before the current boot is cancelled")
        self.assertLess(cancel, gate,
                        "cancelling after taking the lifecycle gate would make Stop wait for the boot")
        self.assertIn("await StopCoreAsync(CancellationToken.None).ConfigureAwait(false);", stop,
                      "once accepted, teardown must finish even if the Stop caller cancels")

    def test_the_engine_sees_the_token_on_every_step_that_can_block(self) -> None:
        for needle in ("ExecutionPreflight.CaptureAsync(engine, lifecycle.Token)",
                       "await engine.InitializeAsync(configuration, lifecycle.Token)",
                       "await engine.StartAsync(lifecycle.Token)",
                       "await Task.Delay(hold, lifecycle.Token)"):
            self.assertIn(needle, self.session, needle)

    def test_the_backend_records_a_cancelled_boot_once_from_either_half(self) -> None:
        self.assertIn("private void RecordBootCancellation(string reason)", self.backend)
        record = body(self.backend, "private void RecordBootCancellation(string reason)",
                      "private async Task CancelStartedBootAsync")
        self.assertIn("if (!stopRequested && ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))",
                      record,
                      "a stop and an independent cancellation must not both claim the terminal transition")
        self.assertEqual(1, len(re.findall(r"machine\.MoveTo\(ExecutionState\.Failed", record)),
                         "all cancellation paths must share one guarded transition")

        start = body(self.backend, "private async Task StartCoreAsync",
                     "private void ThrowIfBootCancellationRequested")
        self.assertIn("no emulator was started", start,
                      "cancellation during the prelaunch digest check must be named before process creation")
        launch = start.index("launcher.Start(")
        launch_check = start.rindex("ThrowIfBootCancellationRequested(cancellationToken);", 0, launch)
        self.assertLess(launch_check, launch, "honour cancellation immediately before process creation")
        loop = body(start, "while (true)", "if (!started.Alive)")
        self.assertEqual(3, loop.count("ThrowIfBootCancellationRequested(cancellationToken);"),
                         "check before and after reading the marker, then again while holding the transition lock")
        self.assertIn("await CancelStartedBootAsync(", start,
                      "the asynchronous cancellation half must kill and observe the launched process")

        cleanup = body(self.backend, "private async Task CancelStartedBootAsync(",
                       "/// <summary>Only reachable if")
        self.assertIn("started.Kill();", cleanup)
        self.assertIn("WaitExitAsync(options.KillWaitTimeout, CancellationToken.None)", cleanup)
        self.assertIn("RecordBootCancellation(", cleanup)

    def test_one_lifecycle_at_a_time_is_a_gate_and_not_only_a_look(self) -> None:
        self.assertIn("private readonly SemaphoreSlim gate = new(1, 1)", self.session)
        self.assertIn("private readonly SemaphoreSlim stopGate = new(1, 1)", self.session)
        for needle in ("await gate.WaitAsync(lifecycle.Token).ConfigureAwait(false);",
                       "await gate.WaitAsync(CancellationToken.None).ConfigureAwait(false);",
                       "await stopGate.WaitAsync(caller).ConfigureAwait(false);",
                       "gate.Release();",
                       "stopGate.Release();"):
            self.assertIn(needle, self.session, needle)
        self.assertEqual(2, self.session.count("gate.Release();"),
                         "the run and stop paths each release the lifecycle gate they acquired")
        self.assertIn("if (stopPending)", self.session,
                      "a new lifecycle cannot slip in after Stop reserves teardown")
        self.assertIn("a lifecycle is already in progress", self.session,
                      "the state check is kept beside the gate: the machine is shared, and a second session must "
                      "find the same refusal")

    def test_a_closed_window_stops_the_guest_it_was_holding(self) -> None:
        window = source("app", "src", "PC5.App", "MainWindow.xaml.cs")
        self.assertIn("Closed += (_, _) => host.GuestLifecycle.StopOnClose(", window)
        teardown = body(self.session, "public void StopOnClose", "private async Task<GuestSessionOutcome>")
        self.assertIn("if (!HasActiveAttempt && machine.Current is not (ExecutionState.Initializing or ExecutionState.Starting "
                      "or ExecutionState.Running or ExecutionState.Paused or ExecutionState.Stopping))",
                      " ".join(teardown.split()),
                      "a close with nothing running must not enter the stop path, or every window close would "
                      "write a `stopped` line about a lifecycle that never started")
        self.assertIn("may survive", teardown,
                      "an expired bound is filed as a process that may have survived, not as a stop")
        self.assertIn("will not pretend", teardown)
        self.assertIn("catch (AggregateException exception)", teardown,
                      "a failed teardown from the Closed handler must be logged instead of escaping the UI event")
        self.assertIn("window-close stop failed", teardown)
        self.assertIn("OnlyOnFaulted", teardown,
                      "a teardown that faults after the close wait expires must remain observed")


class ClaimAndRecordTests(unittest.TestCase):
    """A truthful execution result: the engine's words, filed in every ending, with what it does not prove."""

    def setUp(self) -> None:
        self.record = source("app", "src", "PC5.Core", "Diagnostics", "GuestSessionRecord.cs")
        self.session = source("app", "src", "PC5.Core", "Execution", "GuestSession.cs")

    def test_both_halves_of_the_objective_are_filed_as_two_statuses(self) -> None:
        self.assertIn('["observed"] = Describe(outcome.Status)', self.record)
        self.assertIn('document[outcome.TeardownCompleted ? "after_teardown" : "current_status"]', self.record)
        self.assertIn('["teardown_completed"] = outcome.TeardownCompleted', self.record)
        for field in ("state", "level", "guest", "claim", "detail", "at_utc"):
            self.assertIn(f'["{field}"]', self.record, field)

    def test_the_record_files_the_refusals_and_the_write_cannot_bring_the_app_down(self) -> None:
        self.assertIn('["problems"]', self.record)
        self.assertIn('["image_record"]', self.record, "a record that was not read is filed as not read")
        self.assertIn("catch (Exception exception) when (exception is IOException or UnauthorizedAccessException",
                      self.record)
        self.assertNotIn("throw;", self.record, "a failed write is reported, never rethrown over a guest")
        self.assertIn("not_claimed", self.record)
        self.assertIn("GuestImageLoadResult.NotClaimed", self.record)

    def test_the_application_invents_no_claim_sentence(self) -> None:
        for path in sorted(APP.rglob("*.cs")):
            text = code(path.read_text(encoding="utf-8"))
            with self.subTest(file=path.name):
                self.assertNotIn('"a generic guest ran', text)
                self.assertNotIn('"the genuine PS5', text)
                # Granting a level is the engine's job and nobody else's, so the object-initialiser form is what
                # is refused here -- a comparison against `EvidenceLevel.GenericGuest` in a check is the
                # self-check doing its job, and stays.
                self.assertNotIn("Level = EvidenceLevel.GenericGuest", text,
                                 "an application-level file must not hand out a level; the engine reports one")
        # Where a claim sentence may be written: the field is assigned from the outcome, and the outcome's own
        # `Claim` is a one-line pass-through to the core. Anything else assigning either of them would be the
        # application composing a sentence about a guest, which is the mistake EXP-BF had to correct in the
        # backend and which this phase must not reintroduce one layer up.
        assignments = re.findall(r'\[\s*"claim"\s*\]\s*=\s*([^,\n]+)', code(self.record))
        self.assertEqual({"outcome.Claim", "status.AllowableClaim()"}, set(assignments),
                         f"only the two pass-throughs may assign a claim; found {assignments}")
        self.assertEqual(2, len(assignments), assignments)
        self.assertIn("public string Claim => Status.AllowableClaim();", self.session)
        self.assertNotIn("Claim => $", self.session, "a claim assembled by interpolation is a claim authored here")

    def test_every_ending_writes_a_record(self) -> None:
        self.assertEqual(2, self.session.count("await GuestSessionRecord.WriteAndReturnPathAsync("),
                         "the success path and the catch path both file; a directory of only successes is a "
                         "highlight reel")
        self.assertIn("GuestSessionRecord.UpdateAfterTeardownAsync", self.session,
                      "an interactive or cancelled start must not leave a stale running snapshot after Stop")
        outcomes = set(re.findall(r'public const string Outcome(\w+) = "([^"]+)"', self.session))
        self.assertEqual({("Booted", "booted-observed-and-stopped"),
                          ("Running", "booted-observed-and-running"), ("Cancelled", "cancelled-by-request"),
                          ("Refused", "refused-before-start"), ("Failed", "started-and-failed")}, outcomes)
        classify = body(self.session, "private static string Classify", "/// <summary>The status as the engine")
        for name in ("OutcomeCancelled", "OutcomeRefused", "OutcomeFailed"):
            self.assertIn(name, classify, name)


class HeadlessModeTests(unittest.TestCase):
    """The Windows-provable half, and the ceiling it may not cross."""

    def setUp(self) -> None:
        self.boot = source("app", "src", "PC5.App", "Diagnostics", "GuestBootRun.cs")
        self.app = source("app", "src", "PC5.App", "App.xaml.cs")
        self.selfcheck = source("app", "src", "PC5.App", "Diagnostics", "StartupSelfCheck.cs")

    def test_the_default_backend_refuses_in_its_own_name_before_the_hold(self) -> None:
        """`--guest-boot` on the shipped default must answer, and not run out of the caller's patience.

        In every run of the launch job that reported this leg, it ran a whole lifecycle: probe, start, then a hold of exactly
        `PC5_GUEST_HOLD_SECONDS` (120 s) inside a step whose own limit was also 120 s, so it was killed before
        `pc5.guestboot.result` existed and the job reported the absence as a mystery about the emulator. The prompt
        refusal is the same verdict reached without the collision. What it must NOT do is move the guard: a selected
        emulator with a refused record has no plan either, and that leg has to reach `GuestSession`, whose own
        refusal of PS5 material before an emulator is named is the control the run exists to demonstrate.
        """
        session = source("app", "src", "PC5.Core", "Execution", "GuestSession.cs")
        refusal = body(self.boot, "if (engine is Pc5TestBackend)", "GuestSessionOutcome? finished = null;")
        self.assertIn("refused before a lifecycle was owned", refusal,
                      "the refusal has to say what it refused, in the leg's own words")
        self.assertLess(self.boot.index("if (engine is Pc5TestBackend)"),
                        self.boot.index("host.GuestLifecycle"),
                        "the refusal belongs before the lifecycle is owned, or the hold is already running")
        self.assertIn("ResultMarker", refusal, "and it still writes the verdict line, because that line is what "
                                               "the job reads the leg on")
        self.assertIn("StartupSelfCheck.ExitCheckFailed", refusal)
        self.assertNotIn("HoldFromEnvironment", refusal,
                         "a refusal that consults the hold has already accepted the collision")
        # The comment in that block names the predicate it rejects, in backquotes, on purpose; what must not exist
        # is a *condition* that uses it. So the assertion is about the `if`, and an assertion written against the
        # whole file would be a test of the prose.
        self.assertNotIn("if (host.GuestPlan", self.boot,
                         "gating on the missing plan would short-circuit the emulator leg too and bypass the "
                         "session-level PS5 guard the run exists to prove")
        self.assertIn("if (engine is Pc5TestBackend)", self.boot)
        self.assertIn("no guest can be started:", session,
                      "the session's own guard stays where it was: this gate adds a refusal in front of a wasted "
                      "hold, it does not move the one that bites")

    def test_the_mode_shares_the_composition_and_the_exit_vocabulary(self) -> None:
        self.assertIn('public const string Argument = "--guest-boot"', self.boot)
        self.assertIn('public const string ResultMarker = "pc5.guestboot.result"', self.boot)
        self.assertIn("StartupSelfCheck.PassedSuffix", self.boot)
        self.assertIn("StartupSelfCheck.ExitCheckFailed", self.boot)
        self.assertIn("StartupSelfCheck.ExitPassed", self.boot)
        # One channel: the log. A WinExe's stdout is not a thing a CI step can read.
        self.assertNotIn("Console.", self.boot)
        self.assertIn("? GuestBootRun.RunAsync(host).GetAwaiter().GetResult()", self.app)
        self.assertNotIn("Pc5.App.Execution", self.boot + self.app,
                         "the session moved to PC5.Core so that a host with an emulator could drive it; an "
                         "`app/Execution` import left behind would be a second copy of a type that no longer exists")
        self.assertIn("if (headless || guestBoot)", self.app)

    def test_pass_is_only_for_a_session_that_ran_and_stopped_cleanly(self) -> None:
        # `ObservedBoot` is the outcome's own definition of "booted", so the runner reads it instead of spelling
        # the string: two places that write `booted-observed-and-stopped` are two places that can disagree, and the
        # record's `outcome` field is written by a third.
        self.assertIn("var observedBoot = finished.ObservedBoot;", self.boot)
        self.assertNotIn("GuestSessionOutcome.OutcomeBooted", self.boot,
                         "the runner must not re-implement the outcome's definition of a boot")
        # The runner drives the host's session and never builds one. A local `new GuestSession(host)` would
        # compile into a second gate -- a start and a stop able to overlap -- and a `using` on the shared object
        # would dispose the gate the window is still holding, which arrives as an `ObjectDisposedException` in
        # whichever half loses the race.
        flat = " ".join(self.boot.split())
        self.assertIn("await host.GuestLifecycle .RunAsync(HoldFromEnvironment(), cancellation)", flat,
                      "the headless run has to pass through the same session the window holds")
        self.assertNotIn("new GuestSession(", self.boot, "the runner must not build its own session")
        self.assertNotIn("using var session", self.boot, "a shared session is not disposed by one run of it")
        self.assertIn("SuspectedOrphan", self.boot, "the cleanup half is read from the engine, not from the file")
        self.assertIn("engine is not Pc5TestBackend", self.boot,
                      "the mode is the guest path; running it on the test workload backend has to fail loudly")
        self.assertIn("is not (ExecutionState.Running or ExecutionState.Paused", self.boot)

    def test_the_ceiling_stays_where_the_engine_put_it(self) -> None:
        # The self-check still asserts the shipped default by name, and no longer *only* by that name: the engine
        # must be the one the settings named, which is the property that matters once a second engine exists.
        self.assertIn("engine-is-the-shipped-backend", self.selfcheck)
        self.assertIn("settings named '{named}'", self.selfcheck)
        self.assertIn("selfcheck-moved-no-lifecycle", self.selfcheck)
        self.assertIn("guest-plan-supplies-nothing-it-did-not-read", self.selfcheck)
        ceiling = body(self.selfcheck, 'Check("status-carries-its-own-claim"', "Check(\"ceiling-is-a-limit")
        self.assertIn("ExecutionState.Unsupported", ceiling,
                      "a probe that found no emulator records a host, and the composition check must not read "
                      "that as a lifecycle the self-check itself moved")

    def test_no_document_or_code_calls_a_substitute_a_guest(self) -> None:
        """The rule that keeps phase D honest, asserted where the strings live."""
        forbidden = re.compile(r"(?i)\bpc5\.exe (now )?(boots|runs|started) (a |the )?(real )?ps5")
        for path in sorted((ROOT / "app").rglob("*.cs")) + sorted((ROOT / "docs").rglob("*.md")):
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertIsNone(forbidden.search(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
