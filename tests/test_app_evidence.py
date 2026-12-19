"""The app dimension's recorder is held to the same rule as everything else here: it may
report what a result file says, and it must refuse the flattering reading. These tests run on
any host, so the refusal is verified even where no .NET SDK exists to produce a TRX."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "tools" / "app_evidence.py"

TRX_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<TestRun id="pc5" name="pc5" xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">
  <Results>
{results}
  </Results>
</TestRun>
"""


def trx(outcomes):
    return TRX_TEMPLATE.format(results="".join(
        f'    <UnitTestResult testName="t{n}" outcome="{o}" duration="00:00:00.010" />'
        for n, o in enumerate(outcomes)))


def write_trx(root, text):
    path = Path(root) / "tests.trx"
    path.write_text(text, encoding="utf-8")
    return path


def run(*argv):
    return subprocess.run([sys.executable, str(TOOL), *argv], capture_output=True, text=True)


class AppEvidenceTests(unittest.TestCase):
    def write(self, root, text):
        path = Path(root) / "tests.trx"
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_green_result_file_becomes_a_passed_record(self):
        with tempfile.TemporaryDirectory() as root:
            result = run("--trx", str(self.write(root, trx(["Passed"] * 7 + ["NotExecuted"]))),
                         "--out", "-", "--subsystem", "app", "--commit", "abc123", "--run", "42")
            self.assertEqual(0, result.returncode, result.stderr)
            record = json.loads(result.stdout)
            self.assertEqual("pc5.app-evidence/1", record["schema"])
            self.assertEqual({"executed": 8, "passed": 7, "failed": 0, "skipped": 1}, record["tests"])
            self.assertEqual("passed", record["status"])
            self.assertEqual("7 of 8 tests passed (1 skipped)", record["status_reason"])
            self.assertEqual("abc123", record["commit"])
            self.assertEqual("app", record["subsystem"])
            self.assertEqual("tools/app_evidence.py", record["recorded_by"])

    def test_a_failure_cannot_be_reported_as_anything_else(self):
        with tempfile.TemporaryDirectory() as root:
            result = run("--trx", str(self.write(root, trx(["Passed", "Failed", "Failed"]))), "--out", "-")
            record = json.loads(result.stdout)
            self.assertEqual("failed", record["status"])
            self.assertEqual(2, record["tests"]["failed"])
            self.assertEqual(1, result.returncode, "a failed dimension must fail the step")

    def test_an_absent_result_file_is_not_run_rather_than_a_zero(self):
        with tempfile.TemporaryDirectory() as root:
            result = run("--trx", str(Path(root) / "missing.trx"), "--out", "-")
            record = json.loads(result.stdout)
            self.assertEqual("not_run", record["status"])
            self.assertEqual(0, record["tests"]["executed"])
            self.assertIn("no result file", record["status_reason"])
            self.assertEqual(0, result.returncode, "not_run is a fact, not a failure")

    def test_an_unparseable_result_file_is_a_stated_inability_to_read_it(self):
        with tempfile.TemporaryDirectory() as root:
            result = run("--trx", str(self.write(root, "<TestRun")), "--out", "-")
            record = json.loads(result.stdout)
            self.assertEqual("not_run", record["status"])
            self.assertTrue(record["status_reason"].startswith("unreadable TRX"))

    def test_a_result_file_full_of_skips_proves_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            record = json.loads(run("--trx", str(self.write(root, trx(["NotExecuted"] * 4))),
                                    "--out", "-").stdout)
            self.assertEqual("unknown", record["status"])
            self.assertEqual(0, record["tests"]["passed"])

    def test_a_supplied_status_is_checked_and_a_green_no_op_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            refused = run("--trx", str(Path(root) / "missing.trx"), "--status", "passed", "--out", "-")
            self.assertEqual(1, refused.returncode)
            self.assertIn("zero executed tests", refused.stderr)
            invented = run("--trx", str(self.write(root, trx(["Passed"]))), "--status", "wat", "--out", "-")
            self.assertIn("--status must be one of", invented.stderr)

    def test_the_record_can_never_be_talked_into_a_guest_execution_claim(self):
        with tempfile.TemporaryDirectory() as root:
            record = json.loads(run("--trx", str(self.write(root, trx(["Passed"] * 3))),
                                   "--out", "-", "--milestone", "M23", "--milestone", "M22",
                                   "--artifact", "pc5-app-msix").stdout)
            joined = json.dumps(record)
            for forbidden in ("E5", "E6", "genuine PS5 operating system booted", "ps5-os-executed"):
                self.assertNotIn(forbidden, joined)
            self.assertIn("no guest of any kind ran here", joined)
            self.assertEqual(["M22", "M23"], record["milestones"])
            self.assertEqual(["pc5-app-msix"], record["artifacts"])

    def test_another_dimension_is_echoed_only_from_its_own_record(self):
        with tempfile.TemporaryDirectory() as root:
            legacy = Path(root) / "legacy.json"
            legacy.write_text(json.dumps({"status": "passed"}), encoding="utf-8")
            record = json.loads(run("--trx", str(self.write(root, trx(["Passed"]))), "--out", "-",
                                    "--dimensions", f"legacy-kernel={legacy}",
                                    "--dimensions", "research={}".format(Path(root) / "none.json")).stdout)
            echo = record["other_dimensions_read_only"]
            self.assertEqual("passed", echo["legacy-kernel"])
            self.assertEqual("not_run", echo["research"])



    # --- naming the failed case: the reason `--name-failures` exists is that the console shape was not enough.
    # At `56e6f38` the hosted `PC5.Core builds and tests cross-platform` job printed `Failed: 1, Passed: 163`
    # and no name, because the annotation pass reads prose and the runner's prose had changed. The result file
    # is the record; these three cases are what makes the reader of it verifiable without a .NET SDK.
    def test_a_failed_case_is_named_from_the_result_file_and_not_from_console_prose(self):
        with tempfile.TemporaryDirectory() as root:
            body = trx(["Passed"]).replace(
                "    <UnitTestResult testName=\"t0\" outcome=\"Passed\" duration=\"00:00:00.010\" />",
                "    <UnitTestResult testName=\"PC5.Core.Tests.Iso9660ElToritoTests.ATypeZeroDescriptorIsRefused\" "
                "outcome=\"Failed\" duration=\"00:00:00.010\">"
                "<Output><ErrorInfo><Message>Assert.Contains() Failure: Sub-string not found\n"
                "Not found: \"boot system\"</Message></ErrorInfo></Output></UnitTestResult>"
                "    <UnitTestResult testName=\"PC5.Core.Tests.Iso9660ElToritoTests.TheWalkWritesNothing\" "
                "outcome=\"Failed\" duration=\"00:00:00.010\">"
                "<Output><ErrorInfo><Message>Assert.Equal() Failure: Collections differ</Message></ErrorInfo></Output>"
                "</UnitTestResult>")
            out = run("--name-failures", str(self.write(root, body)), "--limit", "10")
            self.assertEqual(0, out.returncode, "naming a red may never add a second reason to be red")
            lines = out.stdout.strip().splitlines()
            self.assertEqual("::notice::failed cases in the result file: 2", lines[0])
            self.assertIn("ATypeZeroDescriptorIsRefused: Assert.Contains() Failure: Sub-string not found", lines[1])
            self.assertIn("TheWalkWritesNothing: Assert.Equal() Failure: Collections differ", lines[2])
            self.assertNotIn("Passed", out.stdout, "a passed case is not a failure and must not be printed as one")
            capped = run("--name-failures", str(self.write(root, body)), "--limit", "1").stdout
            self.assertIn("the 1 below are the first; the file holds the rest", capped,
                          "a cap that does not announce itself is how ten lines start to look like the whole truth")
            self.assertEqual(1, capped.strip().count("\n::notice::PC5.Core"), "the cap has to actually cap")

    def test_an_unreadable_result_file_is_reported_as_inability_to_read_and_not_as_a_green(self):
        with tempfile.TemporaryDirectory() as root:
            missing = run("--name-failures", str(Path(root) / "absent.trx"))
            self.assertEqual(0, missing.returncode)
            self.assertIn("::warning::no TRX at", missing.stdout)
            self.assertIn("produced no result file", missing.stdout)
            broken = run("--name-failures", str(self.write(root, "<TestRun><")))
            self.assertEqual(0, broken.returncode)
            self.assertIn("::warning::unreadable TRX", broken.stdout)
            for out in (missing, broken):
                self.assertNotIn("no Failed case", out.stdout,
                                 "not being able to look is not the same finding as looking and seeing nothing")

    def test_a_green_result_file_says_what_the_file_holds_and_no_more(self):
        """The naming step runs on `always()`, so its sentence has to survive a green job.

        It used to read `the result file holds no Failed case, so the red is not a test assertion`, which is a
        claim about the job's outcome printed on jobs that had no red — the `PC5.Core` job at `91fae4494`
        concluded `success` with that notice attached. `format_failures` can only see the file, so the wording is
        now conditional, and this case pins both halves of the condition plus the fact itself: the *distinction*
        the sentence exists to draw (a red build is not a red test) survives, and the assertion about an outcome
        the tool cannot observe does not. Same shape as the `not_run`-versus-zero-failures rule elsewhere in
        this file: absence of evidence is printed as absence, never as a verdict.
        """
        with tempfile.TemporaryDirectory() as root:
            out = run("--name-failures", str(self.write(root, trx(["Passed"] * 4))))
            self.assertEqual(0, out.returncode)
            self.assertIn("holds no Failed case", out.stdout)
            self.assertIn("if this job is red", out.stdout, "the conditional half is what keeps a red *build* "
                                                             "from being read as a red *test*")
            self.assertIn("if it is green", out.stdout, "and the other half is what stops the line asserting "
                                                         "a red that the job does not have")
            self.assertNotIn("so the red is not", out.stdout, "the bare assertion is back")

class LaunchRecordTests(unittest.TestCase):
    """`--launch` is the difference between "a compiler accepted PC5" and "PC5 ran".

    The rules below are the reason the block exists at all: a CI step can always produce a green
    tick, and only the shape of this record can stop it from being read as a launch test. Each
    refusal is tested against the exact shortcut that would make the step look successful —
    a timeout, an exit code with no word from the application, and a window no headless runner
    could have seen.
    """

    def write(self, root, text):
        path = Path(root) / "tests.trx"
        path.write_text(text, encoding="utf-8")
        return path

    def write_launch(self, root, payload):
        path = Path(root) / "launch.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def record_for(self, payload):
        # Every path used here lives inside the `with`, and the record is parsed inside it too: the
        # context manager deletes the directory on exit, and a tool run against a file that has
        # already vanished reports `not_run`, which would quietly pass the tests that mean "failed".
        with tempfile.TemporaryDirectory() as root:
            result = run("--trx", str(self.write(root, trx(["Passed"] * 3))), "--out", "-",
                         "--launch", str(self.write_launch(root, payload)))
            self.assertEqual(0, result.returncode, result.stderr)
            return json.loads(result.stdout)["launch"]

    def test_a_started_and_initialized_process_is_the_only_verified_state(self):
        launch = self.record_for({"exit_code": 0, "marker": "info: pc5.selfcheck.result ok",
                                  "timed_out": False, "window_shown": False, "bytes": 152064,
                                  "sha256": "A" * 64})
        self.assertEqual("verified", launch["state"])
        self.assertTrue(launch["initialized"])
        self.assertIn("pc5.selfcheck.result ok", launch["detail"])
        self.assertEqual(152064, launch["bytes"])
        self.assertEqual("A" * 64, launch["sha256"], "the full digest, not a prefix, is what a "
                                                     "reviewer compares against a copy elsewhere")

    def test_a_timeout_is_never_a_pass(self):
        # A runner that gave up and an application that answered look identical to a step that only
        # checks "the process came back". They must not produce the same record.
        launch = self.record_for({"exit_code": None, "timed_out": True, "marker": ""})
        self.assertEqual("failed", launch["state"])
        self.assertFalse(launch["initialized"])
        self.assertIn("timeout", launch["detail"])

    def record_with_a_log(self, payload, log_lines):
        """The launch payload plus a log file PC5 wrote, in one directory that still exists.

        Run `46238536254` reported `created=True pid=3952 timedOut=True`, no marker at `PC5_HOME`
        and no log at the fallback roots either, so the recorder now has to read the marker from
        wherever PC5 actually wrote it. The file and the record are produced and parsed inside the
        same `with`, because a directory deleted before the read turns "no marker" into "no file"
        and both of those tests would pass for the wrong reason.
        """
        with tempfile.TemporaryDirectory() as root:
            log = Path(root) / "pc5.log"
            if log_lines is not None:
                log.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            payload = dict(payload)
            payload["log_elsewhere"] = [str(log)]
            result = run("--trx", str(self.write(root, trx(["Passed"] * 3))), "--out", "-",
                         "--launch", str(self.write_launch(root, payload)))
            self.assertEqual(0, result.returncode, result.stderr)
            return json.loads(result.stdout)["launch"], str(log)

    def test_a_marker_in_the_logs_own_file_counts_even_when_the_step_pointed_elsewhere(self):
        # The whole reason `log_elsewhere` exists: `Pc5Paths.Root()` honours PC5_HOME only when the
        # child can see it, so "no log at PC5_HOME" cannot be allowed to mean "the application never
        # ran". A marker the application printed is its own word wherever it landed; the line, not
        # the directory, is what earns the claim.
        launch, log = self.record_with_a_log({"exit_code": None, "timed_out": True, "marker": ""},
                                            ["info: pc5.selfcheck.result ok"])
        self.assertTrue(launch["initialized"],
                        "PC5 said it composed itself; a step that listened in the wrong place cannot unsay it")
        self.assertEqual("failed", launch["state"],
                         "and the run still did not produce a clean exit, so the state stays failed")
        self.assertIn("pc5.selfcheck.result ok", launch["detail"])
        self.assertIn("clean exit", launch["detail"])
        self.assertEqual(log, launch["marker_log"], "the record says which file the word came from")

    def test_a_log_without_the_marker_recovers_nothing_and_says_so(self):
        # The adversarial half: the fallback must not become a place where optimism lives. A log that
        # exists, is readable and does not contain the line is a run in which PC5 got less far.
        launch, _log = self.record_with_a_log(
            {"exit_code": None, "timed_out": True, "marker": "", "cpu_at_deadline": "12 ms"},
            ["info: pc5.settings.load ok"])
        self.assertFalse(launch["initialized"])
        self.assertEqual("", launch["marker_log"])
        self.assertIn("roots PC5 falls back to", launch["detail"])
        self.assertIn("12 ms", launch["detail"], "the cpu sample rides along: a few ms is a block, minutes is a spin")

    def test_a_named_log_that_is_not_a_file_recovers_nothing(self):
        # The step can name a path that has gone by the time the record is filed (the workspace is
        # torn down between steps, and a runner cleans up). That is still "no word from PC5" and
        # never "PC5 crashed".
        launch, log = self.record_with_a_log({"exit_code": None, "timed_out": True, "marker": ""}, None)
        self.assertFalse(launch["initialized"])
        self.assertIn(log, launch["log_elsewhere"], "the path the step found is still reported")
        self.assertEqual("", launch["marker_log"])

    def test_exit_zero_without_the_applications_own_marker_is_a_failure(self):
        launch = self.record_for({"exit_code": 0, "timed_out": False, "marker": ""})
        self.assertEqual("failed", launch["state"])
        self.assertIn("without the marker", launch["detail"])

    def test_a_check_the_application_refused_reports_the_marker(self):
        launch = self.record_for({"exit_code": 4, "timed_out": False,
                                  "marker": "error: pc5.selfcheck.result failed: settings-valid"})
        self.assertEqual("failed", launch["state"])
        self.assertIn("settings-valid", launch["detail"])
        self.assertFalse(launch["initialized"])

    def test_a_crash_in_the_bootstrap_is_recorded_as_starting_without_initializing(self):
        launch = self.record_for({"exit_code": -1073741819, "timed_out": False, "marker": "",
                                  "process_created": True})
        self.assertEqual("failed", launch["state"])
        self.assertFalse(launch["initialized"])
        self.assertTrue(launch["process_created"] if "process_created" in launch else False,
                        "the process existing is still a fact worth keeping separate from the verdict")

    def test_a_record_missing_a_key_the_verdict_needs_is_reported_as_incomplete(self):
        # The step writes a fixed set of keys, and the recorder reads a fixed set. When they disagree the
        # verdict is being built out of absent fields, which reads exactly like fields that measured nothing.
        payload = {"exit_code": 0, "timed_out": False, "marker": "pc5.selfcheck.result ok"}
        launch = self.record_for(payload)
        self.assertIn("record audit incomplete", launch["detail"])
        for key in ("process_created", "log", "cpu_at_deadline"):
            self.assertIn(f"no {key} key", launch["detail"], f"{key} is absent from that payload")
        self.assertEqual("verified", launch["state"],
                         "the audit reports the hole; it does not launder a passing verdict into a failing one")

    def test_a_blank_measurement_is_called_out_and_a_blank_marker_is_not(self):
        # An empty `marker` is PC5 saying nothing, which is the finding. An empty `cpu_at_deadline` is the
        # step not having looked, which is a defect of the step. Only the second belongs in the audit.
        launch = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "", "bytes": 152064, "sha256": "A" * 64,
                                  "exe": "D:\\x\\PC5.exe"})
        self.assertIn("the step measured no cpu_at_deadline", launch["detail"])
        self.assertNotIn("no marker key", launch["detail"])
        self.assertFalse(launch["initialized"])

    def test_the_handover_seam_reaches_the_notice_with_the_sdk_words(self):
        # Whether the host ever handed over is the difference between "PC5 never got control" and "PC5 got
        # control and stopped early"; it has to be readable in the annotation, since nobody can open the file.
        launch = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "609.375 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "corehost_trace_bytes": 223313,
                                  "corehost_managed_count": 3, "corehost_winui_named": "no",
                                  "corehost_tpa_winui": "no",
                                  "corehost_managed_last": "Calling into managed entry point"})
        self.assertIn("host-trace lines mentioning 'managed': 3", launch["detail"])
        self.assertIn("a loose count", launch["detail"],
                      "the notice must say what the pattern cannot answer, not let the number imply it")
        self.assertIn("was in the list the host handed the runtime: no", launch["detail"])
        self.assertIn("Calling into managed entry point", launch["detail"])

    def test_the_runtime_log_exists_is_the_handover_answer_and_absence_is_not_a_pc5_verdict(self):
        # `coreclr_log_bytes: 0` is filed as the observation that nothing was written, and must never read as
        # "PC5 failed to initialize". The payload models a record from *before* the positive control calibrated
        # the probe — `control_log_instrument: unknown` — because once the control reports `void` the reading
        # itself is replaced, which `test_a_retired_instrument_says_it_was_retired` pins.
        absent = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "765.625 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "corehost_trace_bytes": 223313, "coreclr_log_bytes": 0,
                                  "coreclr_log_state": "absent", "child_modules_status": "ok",
                                  "control_log_instrument": "unknown",
                                  "coreclr_sdk_lines": "none", "coreclr_last": "no log"})
        self.assertIn("CoreCLR's own startup log: state=absent bytes=0", absent["detail"])
        self.assertIn("the runtime wrote nothing", absent["detail"],
                      "an unwritten log is filed as what was observed, not as a verdict on loading")
        self.assertFalse(absent["initialized"])
        present = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                   "process_created": True, "log": "build/logs/pc5-launch.log",
                                   "cpu_at_deadline": "765.625 ms", "log_elsewhere": [],
                                   "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                   "corehost_trace_bytes": 223313, "coreclr_log_bytes": 40960,
                                   "coreclr_log_state": "populated", "child_modules_status": "ok",
                                   "control_log_instrument": "honoured",
                                   "coreclr_sdk_lines": "yes",
                                   "coreclr_last": "Attempting load of Microsoft.WinUI.dll"})
        self.assertIn("bytes=40960", present["detail"],
                      "the size is filed as a measurement of the log, next to its state")
        self.assertIn("Attempting load of Microsoft.WinUI.dll", present["detail"])
        self.assertIn("the wait is after the handover", present["detail"])

    def test_absent_empty_and_populated_are_three_different_findings(self):
        # `0 bytes` used to stand for both "the file was never created" and "the file was created and left
        # empty". The step now files a state, and the notice has to carry it, because the two readings point
        # at different components.
        seen = []
        for state in ("absent", "empty", "unreadable"):
            launch = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                      "process_created": True, "log": "build/logs/pc5-launch.log",
                                      "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                      "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                      "coreclr_log_bytes": 0, "coreclr_log_state": state,
                                      "child_modules_status": "ok", "control_log_instrument": "honoured"})
            self.assertIn("state=" + state, launch["detail"])
            seen.append(launch["detail"])
        self.assertEqual(3, len(set(seen)), "the three states must not collapse into one sentence")

    def test_the_control_decides_what_an_empty_runtime_log_means(self):
        # The control is what turns "no log" from a finding about PC5 into a finding about the instrument.
        # Both readings must be printable, and neither may be inferred from the other.
        void = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                               "process_created": True, "log": "build/logs/pc5-launch.log",
                               "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                               "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                               "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                               "control_marker": "yes", "control_log_instrument": "void",
                               "child_modules_status": "ok"})
        self.assertIn("managed-entry marker yes", void["detail"])
        self.assertIn("DOTNET_LogFile on this runtime is void", void["detail"])
        unbuild = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                   "process_created": True, "log": "build/logs/pc5-launch.log",
                                   "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                   "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                   "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                                   "control_project_build": "failed exit=1", "control_exit": "not run",
                                   "control_marker": "not looked",
                                   "control_build_tail": "Program.cs(83,42): error CS0103: The name "
                                                          "'RuntimeInformation' does not exist",
                                   "child_modules_status": "ok", "control_log_instrument": "unknown"})
        self.assertIn("built=failed exit=1", unbuild["detail"],
                      "a control that never built must not read as a control that found nothing")
        self.assertIn("marker not looked", unbuild["detail"])
        # Run `46253068873` printed `built=failed exit=1 exit=not run`, which reads as two exit codes for one
        # event. They are the build's and the process's, and a reader who cannot tell them apart cannot tell a
        # broken fixture from a runtime that refuses to start.
        self.assertIn("run-exit=not run", unbuild["detail"])
        # The failure has to arrive with its own cause: `control_build_tail` is in the record either way, but a
        # reader of the annotation is the person who has to decide whether the fixture or the runner is broken.
        # Quoted with `!r`, whose choice of quote character is the string's business, so both halves are asserted
        # separately rather than assuming the rendering.
        self.assertIn("the build's own words:", unbuild["detail"])
        self.assertIn("Program.cs(83,42)", unbuild["detail"])
        honoured = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                    "process_created": True, "log": "build/logs/pc5-launch.log",
                                    "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                    "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                    "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                                    "control_marker": "yes", "control_log_instrument": "honoured",
                                    "child_modules_status": "ok"})
        self.assertIn("DOTNET_LogFile on this runtime is honoured", honoured["detail"])
        self.assertNotIn("is void", honoured["detail"])

    def test_a_collector_that_did_not_look_is_a_defect_and_not_an_empty_answer(self):
        # An empty module list and a collector that could not read are different findings; the audit is what
        # keeps them apart, so a blank `child_modules_status` has to be called a broken measurement.
        blank = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                "process_created": True, "log": "build/logs/pc5-launch.log",
                                "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                "child_modules_status": "", "control_log_instrument": "ok"})
        self.assertIn("record audit incomplete", blank["detail"])
        self.assertIn("no child_modules_status", blank["detail"])

    def test_the_route_answers_and_the_box_stays_a_box(self):
        # Two readings have to stay apart in one sentence: `dotnet PC5.dll` producing the self-check marker
        # would mean the application works and the apphost refuses it, while a titled window owned by PC5.exe
        # means a dialog, not the window M23's acceptance line asks a person to look at.
        route = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                 "child_main_window_title": "PC5.exe - This application could not be started",
                                 "host_window_status": "ok", "host_window_count": 1,
                                 "dotnet_route_status": "exited", "dotnet_route_exit": "1",
                                 "dotnet_route_marker": "yes", "dotnet_route_stdout": "info: pc5.selfcheck.result ok",
                                 "dotnet_route_stderr": "Framework 'Microsoft.WindowsDesktop.App' not found"})
        self.assertIn("status=exited exit=1 self-check marker=yes", route["detail"])
        self.assertIn("Framework 'Microsoft.WindowsDesktop.App' not found", route["detail"],
                      "the host's own words travel to the notice, not only to the file")
        self.assertIn("a box, not the application's window", route["detail"])
        self.assertFalse(route["window_shown"],
                         "a titled window owned by the process is not a window claim about the application")
        silent = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "child_modules_status": "ok", "dotnet_route_status": "no answer in 120 s"})
        self.assertIn("status=no answer in 120 s exit=not run", silent["detail"])
        self.assertNotIn("stderr: ", silent["detail"],
                         "a route that never answered has no output to quote, and none is invented")

    def test_an_open_window_list_reports_whether_it_was_read(self):
        # `count=0` from a collector that ran means no other process held a window: the absence is a finding.
        # The same numbers from a collector that could not look must not be flattened into that finding, and a
        # record written before the instrument existed gets no sentence at all rather than a fabricated one.
        seen = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                 "host_window_status": "ok", "host_window_count": 0,
                                 "host_windows_at_deadline": "", "child_main_window_title": ""})
        self.assertIn("what was on screen at that instant: status=ok count=0", seen["detail"])
        self.assertNotIn("windows=", seen["detail"].split("what was on screen")[1],
                         "an empty list is printed as empty, not as a claim that nothing was open")
        blind = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                  "host_window_status": "access failure: denied", "host_window_count": 0,
                                  "child_main_window_title": "unreadable: InvalidOperationException"})
        self.assertIn("status=access failure: denied", blind["detail"])
        self.assertIn("child-window='unreadable: InvalidOperationException'", blind["detail"],
                      "the collector's own inability is part of the sentence, not a footnote in the file")
        old = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                               "process_created": True, "log": "build/logs/pc5-launch.log",
                               "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                               "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                               "child_modules_status": "ok", "child_modules_coreclr": "yes"})
        self.assertNotIn("what was on screen", old["detail"])

    def test_a_retired_instrument_says_it_was_retired(self):
        # Run `46256975019` entered managed code with the logging variables set and produced no startup log, so
        # `DOTNET_LogFile` is a property of nobody on this runtime: an absent log stops being evidence. The
        # recorder must print the retirement beside the reading it supersedes, and only when the control said so.
        retired = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                   "process_created": True, "log": "build/logs/pc5-launch.log",
                                   "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                   "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                   "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                                   "control_marker": "yes", "control_log_instrument": "void",
                                   "child_modules_status": "ok"})
        self.assertIn("the control has shown this runtime ignores DOTNET_LogFile", retired["detail"])
        self.assertNotIn("means the runtime wrote nothing", retired["detail"],
                         "the superseded reading may not keep printing once calibration has refuted it")
        uncalibrated = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                        "process_created": True, "log": "build/logs/pc5-launch.log",
                                        "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                        "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                        "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                                        "control_marker": "not looked", "control_log_instrument": "unknown",
                                        "child_modules_status": "ok"})
        self.assertIn("means the runtime wrote nothing", uncalibrated["detail"],
                      "until the control speaks, the log's own reading is still the honest one")
        self.assertNotIn("ignores DOTNET_LogFile", uncalibrated["detail"])

    def test_a_mapped_dependency_is_not_an_opened_assembly(self):
        # The distinction the run needed: `WindowsAppRuntime=yes` is hostpolicy loading what deps.json names,
        # while a mapped `PC5.dll` is the runtime going to find the entry point. The field only exists when the
        # step looked for it, so a record from before it must render without it rather than as a `no`.
        opened = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                  "child_modules_entry_assembly": "yes",
                                  "child_modules_winui_mapped": "no",
                                  "child_modules_entry_names": "PC5.dll,PC5.Core.dll"})
        self.assertIn("what the child had opened: entry-assembly=yes winui=no", opened["detail"])
        self.assertIn("names=PC5.dll,PC5.Core.dll", opened["detail"])
        quiet = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "child_modules_status": "ok", "child_modules_coreclr": "yes"})
        self.assertIn("coreclr=yes", quiet["detail"])
        self.assertNotIn("what the child had opened", quiet["detail"],
                         "a record written before the field existed is not evidence that PC5.dll stayed shut")

    def test_an_instrument_that_fails_silently_is_itself_a_defect(self):
        # The other half of the same rule, aimed at the calibration instrument: a control whose build failed and
        # whose build output the step filed but left blank has reported a failure it cannot explain, and that is
        # a property of the step, not of PC5.
        blind = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "control_project_build": "failed exit=1", "control_build_tail": "",
                                 "control_marker": "not looked", "child_modules_status": "ok",
                                 "control_log_instrument": "unknown"})
        self.assertIn("record audit incomplete", blind["detail"])
        self.assertIn("no `control_build_tail`", blind["detail"])
        ok = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                              "process_created": True, "log": "build/logs/pc5-launch.log",
                              "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                              "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                              "control_project_build": "ok", "control_build_tail": "",
                              "control_marker": "yes", "child_modules_status": "ok",
                              "control_log_instrument": "void"})
        self.assertNotIn("control_build_tail", ok["detail"],
                         "a control that built needs no build output to explain itself")
        reported = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                    "process_created": True, "log": "build/logs/pc5-launch.log",
                                    "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                    "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                    "child_modules_status": "access failure: InvalidOperationException",
                                    "child_modules_coreclr": "no", "child_modules_hostfxr": "yes",
                                    "child_modules_hostpolicy": "yes", "child_modules_appsdk": "no",
                                    "child_modules_total": 0, "control_log_instrument": "honoured",
                                    "control_marker": "yes"})
        self.assertIn("status=access failure: InvalidOperationException", reported["detail"],
                      "the notice must say the collector failed, not that nothing was loaded")
        self.assertIn("coreclr=no hostfxr=yes", reported["detail"])
        self.assertNotIn("loaded=", reported["detail"], "no names, no names clause")
        named = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                 "child_modules_total": 42, "control_log_instrument": "honoured",
                                 "control_marker": "yes",
                                 "child_modules_key_names": "coreclr.dll,hostpolicy.dll,hostfxr.dll",
                                 "child_modules_appsdk_names": "Microsoft.WinUI.dll,Microsoft.WindowsAppRuntime.Bootstrap.dll"})
        self.assertIn("loaded=coreclr.dll,hostpolicy.dll,hostfxr.dll", named["detail"])
        self.assertIn("sdk=Microsoft.WinUI.dll", named["detail"])
        self.assertNotIn("record audit incomplete", reported["detail"])

    def test_the_loader_lines_about_the_sdk_survive_the_channel_cap(self):
        # The reader of a CI annotation cannot open the file, so the sentence has to carry the words
        # themselves: 800 characters of tail (not the 300 that truncated run `46242258185` mid-path) and the
        # SDK probe lines joined beneath it at 500. Those are budgets, not infinities: the channel truncates the
        # whole notice, and run `46263647769` is the run that proved the clause at the end is the one lost.
        launch = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "process_created": True, "log": "build/logs/pc5-launch.log",
                                  "cpu_at_deadline": "546.875 ms", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "corehost_trace_bytes": 223313,
                                  "child_modules_status": "ok", "child_modules_coreclr": "no",
                                  "control_log_instrument": "void", "control_marker": "yes",
                                  "corehost_trace_tail": "CoreCLR path = 'coreclr.dll'" + (" pad" * 400),
                                  "corehost_sdk_lines": ["Probe candidate assembly 'Microsoft.WinUI' ...",
                                                         "Proposed component [WindowsAppRuntime] not found"]})
        self.assertIn("223313 bytes", launch["detail"])
        self.assertIn("Microsoft.WinUI", launch["detail"])
        self.assertIn("WindowsAppRuntime", launch["detail"])
        self.assertIn(" pad pad", launch["detail"], "the tail is quoted at length, not truncated mid-sentence")
        self.assertNotIn("record audit incomplete", launch["detail"],
                         "a record that carries its keys is not called defective for PC5's silence")

    def test_the_host_trace_arrives_in_the_timeout_sentence(self):
        # The trace is the witness that does not need PC5 to cooperate, so it has to be readable in the
        # annotation and not only in a file the workflow cannot ship.
        launch = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                  "cpu_at_deadline": "62.5 ms", "corehost_trace_bytes": 8123,
                                  "corehost_trace_tail": "hostfxr_runtime_config_resolve === Finished ==="})
        self.assertIn("COREHOST_TRACE", launch["detail"])
        self.assertIn("8123 bytes", launch["detail"])
        self.assertIn("hostfxr_runtime_config_resolve", launch["detail"])

    def test_the_window_claim_is_refused_at_the_tool_boundary(self):
        with tempfile.TemporaryDirectory() as root:
            launch_file = self.write_launch(root, {"exit_code": 0, "timed_out": False,
                                                   "marker": "pc5.selfcheck.result ok",
                                                   "window_shown": True})
            result = run("--trx", str(self.write(root, trx(["Passed"]))), "--out", "-",
                         "--launch", str(launch_file))
            self.assertNotEqual(0, result.returncode)
            self.assertIn("interactive desktop", result.stderr + result.stdout)

    def test_a_missing_launch_file_is_not_run_and_a_missing_flag_is_not_measured(self):
        with tempfile.TemporaryDirectory() as root:
            absent = run("--trx", str(self.write(root, trx(["Passed"]))), "--out", "-",
                         "--launch", str(Path(root) / "nothing.json"))
            self.assertEqual("not_run", json.loads(absent.stdout)["launch"]["state"])
            noflag = run("--trx", str(self.write(root, trx(["Passed"]))), "--out", "-")
            self.assertEqual("not_measured", json.loads(noflag.stdout)["launch"]["state"])
            for record in (absent.stdout, noflag.stdout):
                launch = json.loads(record)["launch"]
                self.assertFalse(launch["initialized"],
                                 "an unmeasured launch must never default to initialized")

    def test_the_launch_block_never_raises_the_ceiling(self):
        launch = self.record_for({"exit_code": 0, "timed_out": False, "marker": "pc5.selfcheck.result ok"})
        self.assertEqual("verified", launch["state"])
        with tempfile.TemporaryDirectory() as root:
            record = run("--trx", str(self.write(root, trx(["Passed"] * 3))), "--out", "-",
                         "--milestone", "M23",
                         "--launch", str(self.write_launch(root, {"exit_code": 0, "timed_out": False,
                                                                   "marker": "pc5.selfcheck.result ok"})))
            joined = record.stdout
            self.assertIn("application-builds (E1)", joined)
            for forbidden in ("genuine PS5 operating system booted", "PS5 OS is running", "E5 evidence"):
                self.assertNotIn(forbidden, joined)
            self.assertIn("that any window appeared", json.loads(joined)["launch"]["not_proven"][0])


    def test_a_blind_stack_reader_is_reported_as_blind_not_as_an_idle_process(self):
        """Instrument F is only worth its runtime because it arrives with its own calibration.

        The startup log was read as evidence nine times before a control showed the runtime ignores the
        variable that writes it. So the tool's job here is not to report frames, it is to refuse to let a
        zero mean "no frames" when it means "no reader": three states, three sentences, and an older
        record with no stack keys at all gets no sentence rather than an invented one.
        """
        base = {"exit_code": None, "timed_out": True, "marker": "",
                "process_created": True, "log": "build/logs/pc5-launch.log",
                "cpu_at_deadline": "1 ms", "log_elsewhere": [],
                "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                "child_modules_status": "ok", "child_modules_coreclr": "yes"}
        absent = self.record_for(dict(base))
        self.assertNotIn("managed stacks", absent["detail"],
                         "a record written before this instrument existed is not a record where it failed")
        uninstalled = self.record_for(dict(base, stack_tool_status="install produced no executable",
                                            control_stack_frames="0", child_stack_frames="0",
                                            route_stack_frames="0"))
        self.assertIn("the reader was not available (install produced no executable)", uninstalled["detail"])
        self.assertNotIn("frame-lines=0", uninstalled["detail"],
                         "zeros from a tool that never installed must not be offered as measurements")
        blind = self.record_for(dict(base, stack_tool_status="installed", control_stack_status="reported",
                                     control_stack_frames="0", child_stack_status="reported",
                                     child_stack_frames="0", route_stack_frames="0"))
        self.assertIn("measure the reader and not the run", blind["detail"])
        seen = self.record_for(dict(base, stack_tool_status="installed",
                                    control_stack_status="reported", control_stack_frames="14",
                                    child_stack_status="reported", child_stack_frames="0",
                                    child_stack_top="", route_stack_status="not taken",
                                    route_stack_frames="not taken"))
        self.assertIn("control frame-lines=14", seen["detail"])
        self.assertIn("parked child status=reported frame-lines=0", seen["detail"])
        self.assertIn("parked route status=not taken", seen["detail"],
                      "a reading that never happened is filed as a state, never as a zero")
        self.assertNotIn("child top", seen["detail"], "an empty top line is not quoted as a blank finding")
        with_top = self.record_for(dict(base, stack_tool_status="installed", control_stack_frames="14",
                                        child_stack_status="reported", child_stack_frames="3",
                                        child_stack_top="System.Private.CoreLib!System.Threading.Monitor.Wait",
                                        route_stack_frames="2"))
        self.assertIn("Monitor.Wait", with_top["detail"])
        self.assertIn("child top:", with_top["detail"])

    def test_the_notice_fits_the_channel_that_carries_it(self):
        """The newest reading has to survive the cap, which is a claim about length, not about fields.

        Run `46263647769` filled the instrument so well that its own notice overran the annotation channel at
        4,092 characters and the last clause — the frame the parked route was in — arrived cut mid-word. The
        payload kept everything, so the record lost nothing; what was lost was the sentence a reader actually
        reads. This gate is the difference between a tool that files fields and a tool that delivers them: a
        worst-case record, every long field padded past any sane budget, still fits, still carries both stack
        tops, and still says out loud when it was cut instead of letting the channel do it silently.
        """
        worst = self.record_for({"exit_code": None, "timed_out": True, "marker": "",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "cpu_at_deadline": "671.875 ms", "log_elsewhere": [],
                                 "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                 "coreclr_log_bytes": 0, "coreclr_log_state": "absent",
                                 "coreclr_log_last": "no log" + (" pad" * 900),
                                 "corehost_trace_bytes": 223313,
                                 "corehost_trace_tail": "CoreCLR path = 'coreclr.dll'" + (" pad" * 900),
                                 "corehost_managed_lines": 8,
                                 "corehost_managed_last": "Property TRUSTED_PLATFORM_ASSEMBLIES = " + ("x" * 3000),
                                 "corehost_tpa_winui": "yes",
                                 "corehost_sdk_lines": ["Probe candidate " + str(n) for n in range(120)],
                                 "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                 "child_modules_key_names": "coreclr.dll," * 60,
                                 "child_modules_appsdk_names": "Microsoft.WindowsAppRuntime.Bootstrap.dll," * 60,
                                 "child_modules_entry_names": "PC5.dll",
                                 "child_main_window_title": "PC5.exe - This application could not be started",
                                 "host_window_status": "ok", "host_window_count": 9,
                                 "host_windows_at_deadline": "notepad = untitled " * 90,
                                 "dotnet_route_status": "no answer in 120 s",
                                 "dotnet_route_stderr": "Framework " + ("y" * 2000),
                                 "control_log_instrument": "void", "control_marker": "yes",
                                 "control_project_build": "ok",
                                 "stack_tool_status": "installed",
                                 "control_stack_status": "reported", "control_stack_frames": "5",
                                 "child_stack_status": "reported", "child_stack_frames": "3",
                                 "child_stack_top": ("Microsoft.WindowsAppRuntime.Bootstrap.Net!"
                                                     "Microsoft.Windows.ApplicationModel.DynamicDependency."
                                                     "Bootstrap.TryInitialize(uint32,string,PackageVersion,ref "
                                                     + ("z" * 900)),
                                 "route_stack_status": "reported", "route_stack_frames": "3",
                                 "route_stack_top": "Microsoft.WindowsAppRuntime.Bootstrap.Net!TryInitialize"
                                                    + ("q" * 900)})
        self.assertLessEqual(len(worst["detail"]), 4000,
                             "the annotation channel truncates, so a longer notice is a notice without its end")
        self.assertIn("managed stacks", worst["detail"][:600],
                      "the reading the run was asked for leads, because a trailing clause is a cuttable clause")
        self.assertIn("child top:", worst["detail"])
        self.assertIn("Bootstrap.TryInitialize", worst["detail"])
        self.assertIn("notice cut at 4000 characters", worst["detail"],
                      "a cut has to be stated, not discovered by a reader who expected the rest")

    def test_the_boxs_own_words_arrive_with_the_reader_that_read_them(self):
        """A dialog that could not be read and a dialog that says nothing are different findings.

        Instrument G exists because a caption is a name: `PC5.exe - This application could not be started` is
        the title, and the sentence a person would act on — with its error code — is in the controls beneath
        it. The tool's job is to keep the three states apart: text read, no text found, and no look taken.
        """
        base = {"exit_code": None, "timed_out": True, "marker": "",
                "process_created": True, "log": "build/logs/pc5-launch.log", "cpu_at_deadline": "1 ms",
                "log_elsewhere": [], "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                "child_modules_status": "ok", "child_modules_coreclr": "yes",
                "child_main_window_title": "PC5.exe - This application could not be started",
                "host_window_status": "ok", "host_window_count": 1}
        read = self.record_for(dict(base, dialog_body_status="ok", dialog_child_count=3,
                                    dialog_body_texts=("This application could not be started. "
                                                       "HRESULT 0x80070490 :: not found")))
        self.assertIn("the box's own words", read["detail"])
        self.assertIn("0x80070490", read["detail"], "the code travels to the notice, not only to the payload")
        self.assertIn("3 controls", read["detail"])
        empty = self.record_for(dict(base, dialog_body_status="ok", dialog_child_count=2, dialog_body_texts=""))
        self.assertIn("held no readable text", empty["detail"])
        self.assertIn("not a claim that the box was empty", empty["detail"])
        blind = self.record_for(dict(base, dialog_body_status="access failure: Add-Type is not supported"))
        self.assertIn("the reader could not look", blind["detail"])
        self.assertNotIn("held no readable text", blind["detail"],
                         "a reader that failed must not be reported as an empty dialog")
        absent = self.record_for(dict(base))
        self.assertNotIn("the box's own words", absent["detail"],
                         "a record from before this instrument gets no sentence, not a negative one")

    def test_an_install_prompt_is_named_as_the_stop_and_not_as_a_slow_start(self):
        # Fifteen runs of "hit its timeout" invited a fix to the timeout. The dialog's own text says what the
        # process is doing: asking a person whether to install the runtime. The tool has to print that, and keep
        # the derived boolean false for every other shape of answer — including a record with no dialog reading.
        base = {"exit_code": None, "timed_out": True, "marker": "",
                "process_created": True, "log": "build/logs/pc5-launch.log", "cpu_at_deadline": "1 ms",
                "log_elsewhere": [], "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                "child_modules_status": "ok", "child_modules_coreclr": "yes",
                "child_main_window_title": "PC5.exe - This application could not be started",
                "host_window_status": "ok", "host_window_count": 1}
        prompt = self.record_for(dict(base, dialog_body_status="ok", dialog_child_count=4,
                                       dialog_body_texts=("&Yes | &No | This application requires the Windows App "
                                                          "Runtime\\n    Version 1.6\\n    (MSIX package version "
                                                          ">= 6000.242.101.0)\\n\\nDo you want to install a "
                                                          "compatible Windows App Runtime now?")))
        self.assertIn("that is the stop", prompt["detail"])
        self.assertIn("not a startup that is taking a long time", prompt["detail"])
        self.assertTrue(prompt["install_prompt"])
        other = self.record_for(dict(base, dialog_body_status="ok", dialog_child_count=2,
                                     dialog_body_texts="Some other host message entirely"))
        self.assertNotIn("that is the stop", other["detail"])
        self.assertFalse(other["install_prompt"])
        quiet = self.record_for(dict(base, dialog_body_status="access failure: no compiler"))
        self.assertFalse(quiet["install_prompt"],
                         "a reader that could not look never reports a prompt")

    def test_a_run_that_answered_is_not_called_incomplete_for_a_park_only_field(self):
        # `cpu_at_deadline` is sampled at the deadline, and a child that exits in milliseconds has no deadline
        # sample to give. Run 46267691162 was therefore called `record audit incomplete` while the launch was
        # verified — a floor that fails the run it should certify. The refusal has to survive every *other* blank.
        answered = self.record_for({"exit_code": 0, "timed_out": False,
                                    "marker": "2026-11-29 INFO [selfcheck] pc5.selfcheck.result ok",
                                    "process_created": True, "log": "build/logs/pc5-launch.log",
                                    "cpu_at_deadline": "", "log_elsewhere": [],
                                    "bytes": 280576, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                    "child_modules_status": "ok", "child_modules_coreclr": "yes",
                                    "control_log_instrument": "void", "control_marker": "yes"})
        self.assertEqual("verified", answered["state"])
        self.assertNotIn("record audit incomplete", answered["detail"],
                         "the audit may not demand from an answered run what only a park can produce")
        self.assertIn("no dialog was open at the deadline", answered["detail"],
                      "the dialog reader reports an absence it is capable of seeing, not its own failure")
        silent = self.record_for({"exit_code": None, "timed_out": False, "marker": "", "process_created": False,
                                  "log": "build/logs/pc5-launch.log", "cpu_at_deadline": "", "log_elsewhere": [],
                                  "bytes": 280576, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "child_modules_status": "ok", "control_log_instrument": "ok"})
        self.assertNotIn("no dialog was open at the deadline", silent["detail"],
                         "a run with no exit code cannot be described as an answered one")
        still = self.record_for({"exit_code": 0, "timed_out": False,
                                 "marker": "2026-11-29 INFO [selfcheck] pc5.selfcheck.result ok",
                                 "process_created": True, "log": "build/logs/pc5-launch.log",
                                 "log_elsewhere": [], "bytes": 280576, "sha256": "A" * 64,
                                 "exe": "D:\\x\\PC5.exe",
                                 "child_modules_status": "", "control_log_instrument": "ok"})
        self.assertIn("record audit incomplete", still["detail"])
        self.assertIn("no child_modules_status", still["detail"],
                      "the exemption is for one field, not for an instrument that did not look")
        parked = self.record_for({"exit_code": None, "timed_out": True, "marker": "", "process_created": True,
                                  "log": "build/logs/pc5-launch.log", "cpu_at_deadline": "", "log_elsewhere": [],
                                  "bytes": 152064, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                                  "child_modules_status": "ok", "control_log_instrument": "ok"})
        self.assertIn("record audit incomplete", parked["detail"],
                      "a parked child could have been sampled, so its blank stays a defect")

    def test_a_verified_launch_never_moves_the_dimension_ceiling(self):
        # The launch record has its own level and the dimension has its ladder; the two must never be confused.
        # This test is the guard against the proudest sentence in the file winning, which is what a first
        # successful launch invites: run 46267691162 verified the launch and the ceiling stayed E1 on purpose.
        with tempfile.TemporaryDirectory() as root:
            payload = {"exit_code": 0, "timed_out": False,
                       "marker": "2026-11-29 INFO [selfcheck] pc5.selfcheck.result ok",
                       "process_created": True, "log": "build/logs/pc5-launch.log", "cpu_at_deadline": "62.5 ms",
                       "log_elsewhere": [], "bytes": 280576, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                       "child_modules_status": "ok", "control_log_instrument": "void"}
            result = run("--trx", str(self.write(root, trx(["Passed"] * 3))), "--out", "-", "--milestone", "M23",
                         "--launch", str(self.write_launch(root, payload)))
            self.assertEqual(0, result.returncode, result.stderr)
            record = json.loads(result.stdout)
        self.assertEqual("verified", record["launch"]["state"])
        self.assertIn("application-builds (E1)", record["limitations"][0])
        self.assertNotIn("launch-observed", json.dumps(record["limitations"]),
                         "no rung of the ceiling ladder is coined from a CI step")
        self.assertTrue(any("window" in line for line in record["launch"]["not_proven"]),
                        "a verified launch that stops disclaiming the window it never saw lies by omission")

    def test_the_filed_step_state_reaches_the_notice_that_survives(self):
        # One claim per field: the state is echoed, a defect in the step's own audit is echoed, and an answered
        # run's unattempted sweep is reported as the absence it is rather than as a broken reader.
        base = {"exit_code": 0, "timed_out": False,
                "marker": "2026-11-29 INFO [selfcheck] pc5.selfcheck.result ok",
                "process_created": True, "log": "build/logs/pc5-launch.log", "log_elsewhere": [],
                "bytes": 280576, "sha256": "A" * 64, "exe": "D:\\x\\PC5.exe",
                "child_modules_status": "ok", "control_log_instrument": "void"}
        filed = self.record_for(dict(base, dialog_body_status="not attempted",
                                      step_state="started=True exit=0 timedOut=False initialized=True",
                                      step_self_check="the record parses and carries the keys the recorder reads",
                                      step_tail_error=""))
        self.assertIn("the step's own state: started=True exit=0", filed["detail"])
        self.assertIn("no dialog was opened before the answer", filed["detail"],
                      "a sweep that was never asked to run is not a broken reader")
        self.assertNotIn("the step audited itself as", filed["detail"],
                         "a passing self-check is what `verified` already says; repeating it spends the channel")
        defective = self.record_for(dict(base, step_state="started=True exit=0",
                                          step_self_check="defective: the step's audit threw: null path"))
        self.assertIn("the step audited itself as: defective", defective["detail"])
        self.assertIn("null path", defective["detail"],
                      "a caught error has to be visible in the verdict notice, which is why it is filed at all")
        bare = self.record_for(base)
        self.assertNotIn("the step's own state", bare["detail"],
                         "a run that filed no state must not print an empty clause about one")

class BuildLogTests(unittest.TestCase):
    """The record quotes the compiler, because an annotation's address can be lost and a log line's cannot.

    `EXP-AD` is the reason for this class. Run `46207792409` produced nine `CS0227` failures and the
    reporter filed all nine against the workflow file, because MSBuild's console logger wraps a long
    diagnostic and the half carrying the address matched no pattern. The folding below recovers the
    compiler's own sentence from either side of the wrap, and — just as important — refuses to invent a
    defect when the log is merely absent.
    """

    def record(self, log_text=None, outcomes=("Passed",) * 2):
        with tempfile.TemporaryDirectory() as root:
            argv = ["--trx", str(write_trx(root, trx(list(outcomes)))), "--out", "-"]
            if log_text is not None:
                log = Path(root) / "build.log"
                log.write_text(log_text, encoding="utf-8")
                argv += ["--buildlog", str(log)]
            result = run(*argv)
            return json.loads(result.stdout), result

    def test_a_diagnostic_wrapped_after_the_colon_is_rejoined(self):
        record, _ = self.record("D:\\a\\PC5\\x.cs(14,36): error CS0227: Unsafe code may\n"
                                "only appear if compiling with /unsafe [P.csproj]\n")
        d = record["build_diagnostics"]
        self.assertEqual(1, len(d))
        self.assertEqual("CS0227", d[0]["id"])
        self.assertEqual("Unsafe code may only appear if compiling with /unsafe", d[0]["message"])
        self.assertEqual(14, d[0]["line"])
        self.assertIn("x.cs", d[0]["file"])

    def test_a_diagnostic_wrapped_before_the_colon_is_rejoined_the_other_way(self):
        record, _ = self.record("D:\\a\\PC5\\x.cs(7,2):\nerror CS0227: Unsafe code may only appear\n")
        d = record["build_diagnostics"]
        self.assertEqual(1, len(d), "the orphan address on the previous line belongs to this diagnostic")
        self.assertEqual(7, d[0]["line"])

    def test_the_internal_marks_never_reach_the_record(self):
        record, _ = self.record("D:\\a\\PC5\\x.cs(1,1): error CS1: a\nb c\n")
        joined = json.dumps(record["build_diagnostics"])
        for junk in ("\x00", "tail", "error\u0000"):
            self.assertNotIn(junk, joined, f"{junk!r} leaked out of the folding")

    def test_a_clean_log_is_not_an_error_and_an_absent_log_is_not_a_defect(self):
        clean, _ = self.record("Build succeeded.\n    0 Warning(s)\n    0 Error(s)\n")
        self.assertEqual([], clean["build_diagnostics"])
        self.assertTrue(clean["build_log_found"])
        self.assertEqual("passed", clean["status"])
        absent, _ = self.record(None)
        self.assertFalse(absent["build_log_found"],
                         "no flag given is reported as 'nothing read', not as 'nothing wrong'")

    def test_a_red_build_cannot_record_a_passed_dimension_on_green_tests(self):
        # The exact shape of run `46207792409`: the build printed errors, the suite was 54 of 54, and a
        # recorder reading only the TRX would have filed `passed`. The tally stays visible; the verdict moves.
        record, result = self.record("C:\\p\\a.cs(2,3): error CS0227: Unsafe code may only appear\n",
                                     outcomes=("Passed",) * 2)
        self.assertEqual("failed", record["status"])
        self.assertIn("2 of 2 tests passed", record["status_reason"], "the truth about the tests survives")
        self.assertIn("CS0227", record["status_reason"])
        self.assertEqual(1, result.returncode, "and the step is red, as the job was")

    def test_the_compiler_output_cannot_upgrade_a_red_test_tally(self):
        record, _ = self.record("Build succeeded.\n", outcomes=("Passed", "Failed"))
        self.assertEqual("failed", record["status"])
        self.assertIn("1 of 2 tests failed", record["status_reason"],
                      "a clean build log must not launder a red test tally into anything softer")


if __name__ == "__main__":
    unittest.main()
