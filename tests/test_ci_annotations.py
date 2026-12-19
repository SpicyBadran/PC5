"""Tests for the CI annotation reporter.

The property that matters is not "does it find errors" but "does it never become the failure":
a step that pipes a build through a reporter must still report the build's verdict, and a
reporter that cannot read anything must say so instead of printing silence that reads like a
clean log. Both are asserted here, plus the escaping that keeps a message from being parsed as
parameters.
"""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import ci_annotations  # noqa: E402

BUILD_LOG = """\
MSBuild version 17.8.3 for .NET
  Determining projects to restore...
/home/runner/work/PC5/PC5/app/src/PC5.Core/Logging/Log.cs(41,17): error CS0103: The name 'FileOptions' does not exist in the current context [/home/runner/work/PC5/PC5/app/src/PC5.Core/PC5.Core.csproj]
/home/runner/work/PC5/PC5/app/src/PC5.Core/Diagnostics/Capability.cs(12,29): warning CS8618: Non-nullable property must contain a non-null value [PC5.Core.csproj]
Build FAILED.
    1 Warning(s)
    1 Error(s)
"""


class AnnotateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_compiler_error_becomes_an_annotation_that_points_at_the_line(self):
        lines = ci_annotations.annotate(BUILD_LOG)
        self.assertEqual(1, len(lines), "warnings stay out unless asked for")
        self.assertTrue(lines[0].startswith("::error file="), lines[0])
        self.assertIn(",line=41::", lines[0])
        self.assertIn("CS0103", lines[0])
        self.assertIn("FileOptions", lines[0])

    def test_a_colon_in_the_message_does_not_end_the_parameter_block(self):
        """`::error file=x,line=1::CS0103: text` is valid; a comma in a *parameter* is not."""
        line = ci_annotations.annotate(BUILD_LOG)[0]
        parameters, _, message = line[2:].partition("::")
        self.assertNotIn(",", message.replace("work/PC5,PC5", "work/PC5"), "a raw comma in the "
                           "message is fine; the guard is that the parameter list is complete")
        for part in parameters.split(","):
            self.assertIn("=", part, f"every parameter must be key=value, found {part!r}")

    def test_a_non_compiler_failure_is_still_quoted(self):
        lines = ci_annotations.annotate('error MSB4057: The target "Pack" does not exist.\n')
        self.assertEqual(1, len(lines))
        self.assertTrue(lines[0].startswith("::error::"), lines[0])
        self.assertIn("MSB4057", lines[0])

    def test_the_limit_is_a_limit_and_errors_come_first(self):
        log = "\n".join(f"/x/F{i}.cs({i},1): error CS0001: problem {i}" for i in range(40))
        lines = ci_annotations.annotate(log, limit=3)
        self.assertEqual(3, len(lines))
        self.assertIn("problem 0", lines[0])

    def test_warnings_are_available_but_not_by_default(self):
        """One warning line in, zero out by default, one out when asked — the counts are exact
        so that "warnings are hidden" cannot quietly become "everything is hidden"."""
        only_warning = "/x/Foo.cs(3,4): warning CS8618: something to look at\n"
        self.assertEqual([], ci_annotations.annotate(only_warning))
        self.assertEqual(1, len(ci_annotations.annotate(only_warning, with_warnings=True)))
        # and in the mixed log, warnings are still absent unless requested
        self.assertEqual(1, len(ci_annotations.annotate(BUILD_LOG)))
        self.assertEqual(2, len(ci_annotations.annotate(BUILD_LOG, with_warnings=True)))

    def test_a_windows_path_and_a_bare_position_are_both_readable(self):
        """`path : error NU1102:` is a real MSBuild shape, and `C:\\a\\b` has a colon.

        Both facts broke the first hosted Windows run: the pattern demanded a colon-free path
        with an explicit (line,column), so the only failure line in the log was invisible.
        """
        windows = ("C:\\a\\PC5\\PC5\\app\\src\\PC5.App\\PC5.App.csproj : error NU1102: "
                   "Unable to find package Microsoft.WindowsAppSDK with version (>= 1.6.2) "
                   "[C:\\a\\PC5\\PC5\\app\\src\\PC5.App\\PC5.App.csproj]\n")
        lines = ci_annotations.annotate(windows)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("file=C%3A", lines[0], "the drive-qualified path survives, escaped")
        self.assertIn("NU1102", lines[0])
        self.assertNotIn("line=", lines[0], "no position is invented when the log gives none")
        self.assertNotIn("PC5.App.csproj]", lines[0], "the trailing project bracket is not the message")

    def test_a_utf16_log_written_by_tee_object_is_read_as_a_log(self):
        """PowerShell's `Tee-Object -FilePath` writes UTF-16; UTF-8 reading hid every failure."""
        message = "app/src/PC5.App/PC5.App.csproj : error NU1101: no such package\n"
        for data in (message.encode("utf-16-le"),
                     b"\xff\xfe" + message.encode("utf-16-le"),
                     b"\xfe\xff" + message.encode("utf-16-be")):
            path = Path(self.tmp.name) / "log.txt"
            path.write_bytes(data)
            text = ci_annotations.read_log(str(path))
            self.assertIn("error NU1101", text, data[:4])
            self.assertEqual(1, len(ci_annotations.annotate(text)), data[:4])

    def test_the_xunit_assertion_under_a_failure_is_part_of_the_finding(self):
        """`Failed X [42 ms]` says something was red; the two lines below say what.

        The Windows job of run `46153950435` produced exactly this shape and the reporter turned
        it into a name plus `Error Message:`, which is the heading and not the content. A name
        without its message invites a re-run; a message without its name invites a wrong fix.
        """
        log = ("  Failed Pc5.Core.Tests.A.B [42 ms]\n"
               "  Error Message:\n"
               "   Assert.Equal() Failure: Values differ\n"
               "Expected: 2\n"
               "Actual:   0\n"
               "  Stack Trace:\n"
               "     at Pc5.Core.Tests.A.B() in /app/tests/A.cs:line 88\n\n"
               "Failed!  - Failed:     1, Passed:    49, Skipped:     0, Total:    50\n")
        lines = ci_annotations.annotate(log)
        self.assertEqual(2, len(lines), lines)
        self.assertIn("Assert.Equal() Failure: Values differ", lines[1])
        self.assertNotIn("Error Message", " ".join(lines), "a heading is not a finding")
        self.assertNotIn("Stack Trace", " ".join(lines))
        self.assertNotIn("line 88", " ".join(lines), "the trace is for the log, not the annotation")

    def test_a_build_error_with_no_code_is_still_a_build_error(self):
        """`…Msix.Packaging.targets(157,5): error : Improper project configuration` — MSBuild writes
        that with no diagnostic id at all, and the first version of the pattern required one, so
        the sentence that named the Windows blocker arrived as a fallback quote of the log's tail.
        """
        log = ("C:\\Users\\runner\\.nuget\\packages\\microsoft.windowsappsdk\\1.6.240829007\\buildTransitive"
               "\\Microsoft.Build.Msix.Packaging.targets(157,5): error : Improper project configuration: "
               "no AppxManifest is specified [C:\\a\\PC5\\PC5\\app\\src\\PC5.App\\PC5.App.csproj]\n")
        lines = ci_annotations.annotate(log)
        self.assertEqual(1, len(lines), lines)
        self.assertTrue(lines[0].startswith("::error file="), lines[0])
        self.assertIn(",line=157::", lines[0])
        self.assertIn("Improper project configuration", lines[0])
        self.assertNotIn("None:", lines[0], "an absent id must not be printed as one")

    def test_a_failing_python_gate_is_annotated_with_its_own_assertion(self):
        """The structure gates are `unittest` runs, and they also fail on real runners.

        Run `46111098559` went red at step 8 with no annotation but an exit code, which is the
        same silence as the two build failures one step earlier: a gate that cannot be read is a
        gate that cannot be fixed. `FAIL: name (case)` and the `AssertionError` under it are the
        two lines that carry the finding, so they are reported as one.
        """
        log = ("F.\n"
               "======================================================================\n"
               "FAIL: test_every_file_in_the_tree_is_text_and_small "
               "(tests.test_pc5_app_structure.TreeTests.test_every_file_in_the_tree_is_text_and_small)\n"
               "The app tree holds source only.\n"
               "----------------------------------------------------------------------\n"
               "Traceback (most recent call last):\n"
               '  File "/home/runner/work/PC5/PC5/tests/test_pc5_app_structure.py", line 141, in '
               "test_every_file\n"
               '    self.assertNotIn(b"\\x00", body, msg)\n'
               "AssertionError: 0 found in b'MZ\\x90' : app/src/PC5.Core/bin/PC5.Core.dll looks binary\n"
               "\n"
               "----------------------------------------------------------------------\n"
               "Ran 24 tests in 0.480s\n"
               "\n"
               "FAILED (failures=1)\n")
        lines = ci_annotations.annotate(log)
        self.assertEqual(2, len(lines), lines)
        self.assertIn("unittest (failures=1)", lines[0], "the size of the finding leads")
        self.assertIn("failing gate test_every_file_in_the_tree_is_text_and_small", lines[1])
        self.assertIn("looks binary", lines[1], "and the assertion's own words are quoted")
        self.assertNotIn("Traceback", " ".join(lines))
        self.assertEqual([], ci_annotations.annotate("Ran 24 tests in 0.444s\n\nOK\n"),
                         "a green gate run produces nothing")

    def test_a_failing_test_is_annotated_by_name(self):
        """A red assertion says something about behaviour; `exit code 1` says nothing.

        The second hosted run's Unit-tests step failed on the harness, and the only thing the
        API would have carried is a per-test name if the reporter understood the test runner's
        own output as well as the compiler's.
        """
        log = ("  Failed Pc5.Core.Tests.SettingsAndLogTests.a_corrupt_file_is_quarantined [12 ms]\n"
               "  Failed Pc5.Core.Tests.ExecutionStateMachineTests.an_undeclared_edge_throws [3 ms]\n")
        lines = ci_annotations.annotate(log)
        self.assertEqual(2, len(lines), lines)
        self.assertTrue(all(line.startswith("::error::") for line in lines), lines)
        self.assertIn("a_corrupt_file_is_quarantined", lines[0])
        self.assertIn("(12 ms)", lines[0], "the runner's timing is kept, in its own parentheses")
        self.assertNotIn("[12 ms]", lines[0], "and not echoed twice")

    def test_the_tally_leads_and_a_green_tally_is_not_an_annotation(self):
        failed = ci_annotations.annotate(
            "Failed!  - Failed: 2, Passed: 39, Skipped: 0, Total: 41 [12 s]\n"
            "  Failed Pc5.Core.Tests.A.B [1 ms]\n")
        self.assertEqual(2, len(failed))
        self.assertIn("Failed: 2", failed[0], "the size of the failure comes first")
        self.assertEqual([], ci_annotations.annotate(
            "Passed! - Failed: 0, Passed: 41, Skipped: 0, Total: 41 [1 m 3 s]\n"),
            "a passing tally must not be turned into anything, let alone an error")

    def test_a_clean_log_produces_nothing_rather_than_a_claim_of_health(self):
        self.assertEqual([], ci_annotations.annotate("Build succeeded.\n    0 Error(s)\n"))


class CLITests(unittest.TestCase):
    def run_tool(self, *args, stdin=None):
        return subprocess.run([sys.executable, str(REPO / "tools" / "ci_annotations.py")] + list(args),
                              input=stdin, capture_output=True, text=True, timeout=60)

    def test_a_step_that_failed_with_nothing_recognised_says_so(self):
        """Silence from a red step is the exact ambiguity that hid two real failures."""
        filler = [f"  noise line {index}\n"
                  for index in range(ci_annotations.TAIL_LINES + 3 - 2)]
        log = "  Determining projects to restore...\n" + "".join(filler) + "Build FAILED.\n"
        self.assertEqual([], ci_annotations.annotate(log), "no diagnostic shape is matched")
        reported = self.run_tool("--in", "-", "--status", "1", stdin=log).stdout
        self.assertIn("no compiler or test diagnostic recognised", reported)
        self.assertIn("Build FAILED.", reported, "the tail is quoted, because the tail is the reason")
        self.assertNotIn("Determining projects", reported,
                         "and only the last lines of it, not the whole log")
        self.assertIn(f"last {ci_annotations.TAIL_LINES} line(s)", reported,
                      "the cap is stated in the finding, so a reader knows it is a quote")
        silent = self.run_tool("--in", "-", "--status", "0", stdin=log).stdout
        self.assertEqual("", silent.strip(), "a passing step produces nothing at all")

    def test_exit_zero_on_a_log_that_reports_a_failed_build(self):
        """The reporter's exit code must never become the step's verdict."""
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as handle:
            handle.write(BUILD_LOG)
            path = handle.name
        try:
            done = self.run_tool("--in", path)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertIn("::error file=", done.stdout)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_stdin_works_so_a_step_can_pipe_without_a_temp_file(self):
        done = self.run_tool("--limit", "2", stdin=BUILD_LOG)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("CS0103", done.stdout)

    def test_an_unreadable_log_is_reported_as_silence_about_itself(self):
        done = self.run_tool("--in", str(REPO / "no-such-build-log.log"))
        self.assertEqual(0, done.returncode, "a missing log may not turn into a failed step")
        self.assertEqual("", done.stdout.strip())
        self.assertIn("could not read", done.stderr)
        self.assertNotIn("no errors", (done.stdout + done.stderr).lower(),
                         "the tool must not imply the build was clean")

    def test_a_binary_log_does_not_crash_it(self):
        with tempfile.NamedTemporaryFile("wb", suffix=".log", delete=False) as handle:
            handle.write(b"\x00\x01error CS1234: \xff\xfe")
            path = handle.name
        try:
            done = self.run_tool("--in", path)
            self.assertEqual(0, done.returncode, done.stderr[-300:])
        finally:
            Path(path).unlink(missing_ok=True)


_NAME_LINE = re.compile(r"^\s*- name: ")

#: PowerShell tokens that open a statement rather than name a command. A line starting with one of these is
#: never a message being printed, so the orphaned-tail rule below leaves it alone.
_PWSH_STATEMENT_KEYWORDS = frozenset(
    """if elseif else while until for foreach do switch param return break continue try catch finally
    function filter workflow class data inusing using begin process end exit throw . ..""".split()
)


def pwsh_orphaned_tails(text):
    """Every pwsh line that ends a *command call* with a trailing `+`, with the file line it sits on.

    A command's arguments end at the line break -- even inside brackets, even when the operator is still waiting
    for its right operand -- so `Say "half a sentence " +` followed by `"the rest"` on the next line is not one
    message. It is `Say "half a sentence "`, and then a second statement whose value is a bare string: the
    annotation goes out with its tail missing, the tail lands on stdout where no reader looks for a verdict, and
    nothing errors. Assignment context is a different story and is deliberately not flagged, because
    `$failures += "a" +` / newline / `"b"` is an *expression*, the continuation is honoured, and this workflow's
    multi-line `FAILED:` annotations arrive whole as the proof. The rule is about context, not about `+`.
    """
    offenders = []
    step = "<no step>"
    in_pwsh_run = False
    run_indent = None
    previous = ""
    for n, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if _NAME_LINE.match(line):
            step = stripped[len("- name:"):].strip().strip("'\"")
            in_pwsh_run = False
            previous = stripped
            continue
        if not in_pwsh_run:
            if stripped == "shell: pwsh":
                previous = stripped
            elif stripped in ("run: |", "run: >") and previous == "shell: pwsh":
                in_pwsh_run, run_indent = True, len(line) - len(line.lstrip())
            elif stripped:
                previous = stripped
            continue
        if stripped and (len(line) - len(line.lstrip())) <= run_indent:
            in_pwsh_run = False
            previous = stripped
            continue
        if stripped.endswith("+") and not previous.endswith("+"):
            first = stripped.split(None, 1)[0] if stripped else ""
            # Only a line that *opens a command* is at risk. A line that opens with a quoted string or a `$` is
            # expression context, where the continuation is honoured -- and the runs prove it, because the 40
            # `"::error::…" +` sites in this workflow print their tails whole in every annotation. `Refuse` and
            # `Say` are the bareword callers here, and they are what the six truncated notices named.
            opens_a_command = re.match(r"^[A-Za-z_][\w-]*\s", stripped) is not None
            if opens_a_command and first.strip("@$()").split(".")[0] not in _PWSH_STATEMENT_KEYWORDS:
                offenders.append("%s (line %d): %s" % (step, n, stripped[:78]))
        previous = stripped
    return offenders


class WiringTests(unittest.TestCase):
    """The workflow must call this tool and must not let it decide the outcome."""

    def setUp(self):
        self.text = (REPO / ".github" / "workflows" / "windows-app.yml").read_text(encoding="utf-8")

    def test_the_app_builds_with_a_discovered_msbuild_not_a_hardcoded_one(self):
        # Where `PC5.exe` comes from, and the guard against the obvious wrong fix.
        raw = (REPO / ".github/workflows/windows-app.yml").read_text()
        # Comments are stripped first: the history of the invented flags is written down on purpose,
        # and a gate over raw text would forbid the sentence that records the mistake.
        run = "\n".join(l for l in raw.splitlines() if not l.strip().startswith("#"))
        m = re.search(r"  - name: Build PC5\.exe\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m, "no `Build PC5.exe` step in the Windows job")
        body = m.group(1)
        self.assertNotIn("PublishProfile", run,
                        "there is no `Default` publish profile in the .NET band this workflow pins")
        self.assertNotIn("dotnet build src/PC5.App", body,
                         "`dotnet build` points MSBuildExtensionsPath at the .NET SDK, whose "
                         "Microsoft\\VisualStudio\\v17.0\\AppxPackage has no "
                         "Microsoft.Build.Packaging.Pri.Tasks.dll; MSB4062 is that fact")
        self.assertIn("vswhere", run,
                      "the MSBuild that carries the AppxPackage toolset must be discovered on the host")
        self.assertIn("steps.pri-toolset.outputs.msbuild", body,
                      "the build step must consume that discovery, not a path someone typed here")
        self.assertNotIn("Program Files", body,
                         "no machine-specific path belongs in the workflow body; the discovery step "
                         "may search for one, and `app/` must stay free of them entirely")
        # A missing toolset must be a loud, named prerequisite rather than a silent fallback, and
        # the build's own verdict must survive the step -- both directions, so this cannot be
        # satisfied by a step that always passes nor by one that always fails.
        self.assertIn("exit 1", body, "an undiscovered MSBuild must stop the job, not be ignored")
        self.assertIn("::error::", body, "and the reason must be filed as an annotation, not a log line")
        self.assertIn("exit $status", body,
                      "the step's verdict must be MSBuild's, not the reporter's")

    def test_no_host_path_is_baked_into_the_project(self):
        for path in sorted((REPO / "app").rglob("*")):
            if not path.is_file() or path.suffix not in (".cs", ".csproj", ".xaml", ".props", ".targets"):
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("Program Files", text,
                             f"{path.relative_to(REPO)} names a host directory; PC5.App must build "
                             "wherever its toolset happens to live, so the discovery belongs in CI")

    def test_the_guest_job_ties_the_binary_to_a_digest_the_producer_actually_records(self):
        """Run `46416934222` refused the binary its own workflow had just built, and the reason was width.

        The packaging job writes `app-hashes.txt` as `"{0,-12} {1}" -f (Get-FileHash …).Hash.Substring(0,12),
        $_.Name` — twelve hex digits per sibling, because that file is a directory listing. The first draft of
        the guest job asked it to contain all 64, which is a question that file is not written to answer, so the
        job ended before provisioning anything. The gate below is arithmetic rather than a string match: it reads
        the width the producer truncates to and requires the consumer to ask for no more than that, while naming
        the second source that *does* carry the full digest.
        """
        text = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        writer = re.search(r"  - name: Confirm the deliverable is named PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )",
                           text, re.S)
        self.assertIsNotNone(writer, "the step that writes app-hashes.txt could not be found")
        truncation = re.search(r"\.Hash\.Substring\(0,\s*(\d+)\)", writer.group(1))
        self.assertIsNotNone(truncation, "the producer's truncation width could not be read; the gate is vacuous")
        width = int(truncation.group(1))
        self.assertLess(width, 64, "if the listing carried full digests this gate needs re-reading, not deleting")

        consumer = re.search(r"  - name: Choose the binary by digest, not by path\n(.*?)(?=\n      - name: )",
                             text, re.S)
        self.assertIsNotNone(consumer, "no digest-choosing step in the guest job")
        body = consumer.group(1)
        for line in body.splitlines():
            if ".Contains(" in line and "$hash" in line:
                self.fail("asking the listing for a full digest is the bug this gate was written for: the "
                          "producer truncates to " + str(width) + " digits, so a whole-digest comparison can "
                          "only ever refuse a good binary. The line that does it: " + line.strip())
        self.assertNotIn("{64}", body[:body.index("app-hashes.txt")] if "app-hashes.txt" in body else body,
                         "a 64-hex requirement aimed at the listing has the same defect in regex form")
        self.assertIn("Substring(0, " + str(width) + ")", body,
                      f"the consumer must compare at the width the producer records ({width}), and that width "
                      "must be read from the producer rather than remembered here")
        # The full digest is not given up on, only relocated: it is filed by the packaging job in its own
        # evidence record, in the same artifact, and the consumer has to name that file to tie a byte stream.
        self.assertIn("app-windows-evidence.json", body,
                      "without the record's full digest this job would run a file tied to its producer by 12 "
                      "hex digits, which distinguishes builds but cannot prove a copy is this build")
        self.assertIn("launch.sha256", body, "and it must read the field the record actually files")

    def test_no_run_block_reads_an_output_that_cannot_exist_yet(self):
        """Run `46459142100`: a step interpolated its own `outputs.*`, and an unresolved expression is not an error.

        The platform passes the expression through as *text* when it cannot resolve it, which is how a notice line
        in the middle of the guest job ended up handing the literal dollar-brace-brace to PowerShell: `${` opens a
        variable reference, the block stops parsing, and no statement in the step runs. The rule is therefore not
        "avoid a syntax you dislike" but a fact about the run order, and it generalises past the one bug: every
        `steps.<id>.(outputs|conclusion|outcome)` a step reads — in its `run:` script or in its own `if:` — must
        name an `id` that an *earlier* step of the same job set. A step reading its own output resolves to
        nothing by construction, and so does a step reading a later one.

        Line-based rather than YAML-parsed, for the same reason as the job-graph gate: `tests/` may not import
        `yaml`, and this file's indentation is fixed by the gates over it.
        """
        text = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        # One walk, with the source line of every script line remembered, so a failure names a line a reader
        # can open rather than a step name they have to go and search for.
        steps2, job2, cur2 = [], None, None
        for n, raw in enumerate(text.splitlines(), 1):
            line = raw.rstrip("\r")
            top = re.match(r"^  ([a-z][a-z0-9-]*):$", line)
            if top:
                job2, cur2 = top.group(1), None
                continue
            if job2 is None:
                continue
            named = re.match(r"^      - name: (.*)$", line)
            if named:
                cur2 = {"job": job2, "name": named.group(1).strip(), "id": None, "script": "", "cond": "",
                        "where": {}}
                steps2.append(cur2)
                continue
            if cur2 is None:
                continue
            ident = re.match(r"^        id:\s*([A-Za-z0-9_-]+)\s*$", line)
            if ident:
                cur2["id"] = ident.group(1)
                continue
            cond = re.match(r"^        if:\s*(.*)$", line)
            if cond:
                cur2["cond"] += cond.group(1) + "\n"
                continue
            if re.match(r"^        run: \|\s*$", line):
                cur2["in_run"] = True
                continue
            if cur2.get("in_run"):
                if line.strip() and (len(line) - len(line.lstrip())) < 10:
                    cur2["in_run"] = False
                else:
                    cur2["script"] += line + "\n"
                    cur2["where"][len(cur2["script"].splitlines())] = n

        # Coverage, stated rather than assumed. The sibling case below learned this the hard way -- a job split
        # that stopped at the first blank line read 4 of the file's 40 steps and reported the other 36 as clean --
        # so any gate that walks this workflow has to say how many steps it saw, because a green that comes from a
        # prefix is indistinguishable from a green that comes from the file.
        self.assertEqual(len(steps2), len(re.findall(r"^      - name: ", text, re.M)),
                         "this walk collected a fraction of the workflow's steps, so its silence means nothing")

        by_job: dict[str, list] = {}
        for st in steps2:
            by_job.setdefault(st["job"], []).append(st)
        bad = []
        for job_name, group in by_job.items():
            for index, st in enumerate(group):
                defined = {g["id"] for g in group[:index] if g["id"]}
                for source, offset in (("script", st["script"]), ("if", st["cond"])):
                    for m in re.finditer(r"steps\.([A-Za-z0-9_-]+)\.(?:outputs|conclusion|outcome)", offset):
                        target = m.group(1)
                        if target not in defined:
                            own = "its own id" if target == st["id"] else "not written by any earlier step"
                            bad.append(f"line {st['where'].get(offset.count(chr(10), 0, m.start()) + 1, '?')} "
                                       f"of job `{job_name}` (step `{st['name'][:40]}`) reads "
                                       f"`steps.{target}.…`, which is {own}")
        self.assertEqual([], bad,
                         "an expression that cannot resolve is not a workflow error: its text is passed to the "
                         "shell (or to the `if:` evaluator, which is worse, because empty means `false` and the "
                         "step simply does not run)")

    def test_the_deliverable_assertion_can_fail_and_is_readable(self):
        # M23's title is the deliverable, so the step that checks it must be able to fail the job and
        # must file the fact in the one channel a reviewer can always read. A 10 MB artifact is not
        # evidence to a sandbox whose `…/artifacts/<id>/zip` redirects to a blob host that fails TLS.
        run = (REPO / ".github/workflows/windows-app.yml").read_text()
        m = re.search(r"  - name: Confirm the deliverable[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m, "no deliverable-hash step in the Windows job")
        body = m.group(1)
        self.assertNotIn("if: always()", body,
                         "an existence claim that runs on a cancelled build can only print, so it "
                         "certifies nothing; `success()` is the condition under which it means something")
        self.assertIn("exit 1", body, "a build that produced no PC5.exe must redden the job")
        self.assertIn("::error::", body, "and say which of the two roots it searched")
        self.assertIn("::notice::PC5.exe", body,
                      "size and hash must reach an annotation; the log body is not reachable from here")

    def test_the_annotation_reads_only_keys_the_record_has(self):
        # A `ConvertFrom-Json` property that does not exist interpolates to nothing, so a step can
        # file a confident-looking record with four blank fields. The keys come from the tool.
        tool = (REPO / "tools/app_evidence.py").read_text()
        block = tool[tool.index("def build(args"):]
        keys = set(re.findall(r'^\s+"([a-z_]+)":', block, re.M))
        self.assertGreater(len(keys), 8, "could not read the record schema out of app_evidence.py")
        run = (REPO / ".github/workflows/windows-app.yml").read_text()
        m = re.search(r"  - name: File the Windows evidence record[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m, "no Windows evidence-record step")
        used = set(re.findall(r"\$rec\.([A-Za-z_]+)", m.group(1)))
        self.assertTrue(used, "the step should read the record it just filed")
        self.assertEqual(sorted(used - keys), [],
                         f"the record has no {sorted(used - keys)}; keys are {sorted(keys)} — "
                         "add the field to tools/app_evidence.py first, or read an existing one")

    def test_every_dotnet_build_step_is_annotated(self):
        self.assertGreaterEqual(self.text.count("ci_annotations.py"), 3,
                                "core build, app build and the publish step all need the "
                                "annotation pass; that is the whole reason the tool exists")

    #: The blocks this file's verdicts are built from, found by indentation rather than by a
    #: YAML parser: `shell:` and `run: |` sit at 8 spaces inside a step, their body at 10.
    BLOCKS = re.compile(r"shell: (bash|pwsh)\n[ ]{8}run: \|\n((?:[ ]{10}.*\n?)+)")

    def annotated_blocks(self):
        found = []
        for match in self.BLOCKS.finditer(self.text):
            shell, body = match.group(1), match.group(2)
            if "tools/ci_annotations.py" in body:
                # not filtered to `dotnet` steps: the structure gates are python, and the run
                # that taught this file how to read a log failed in one of *those*, where the
                # same verdict-capture discipline applies. Match the command path, not the
                # selected safe test module `test_ci_annotations.py` in its runner arguments.
                found.append((shell, body))
        return found

    def test_the_verdicts_come_from_the_tools_not_the_reporter(self):
        """Every annotated step exits with *dotnet's* code, captured before the reporter runs.

        The first version of this test only asked that `exit $LASTEXITCODE` appear somewhere in
        the file, and that is the wrong invariant. `$LASTEXITCODE` is the exit code of the last
        native command, so a pwsh step that runs the reporter and then exits with `$LASTEXITCODE`
        reports python's 0 -- which is exactly what this workflow's publish step did: a failed
        publish would have been recorded as a green step. Checking "captured before, exited after"
        per block is the property; a substring anywhere in the file was decoration.
        """
        blocks = self.annotated_blocks()
        self.assertGreaterEqual(len(blocks), 6,
                                f"expected every annotated step, found {len(blocks)}")
        offenders = []
        for shell, body in blocks:
            call = body.index("tools/ci_annotations.py")
            capture = "$status = $LASTEXITCODE" if shell == "pwsh" else "|| status=$?"
            if capture not in body[:call]:
                offenders.append(f"{shell}: the reporter runs before dotnet's status is captured")
            after = body[call:]
            if "exit $status" not in after:
                offenders.append(f"{shell}: the step does not exit with the captured status")
            if "--status $status" not in after:
                offenders.append(f"{shell}: the reporter is not told the status, so a log it "
                                 "cannot parse is indistinguishable from a clean one")
        self.assertEqual([], offenders, "; ".join(offenders))

    def test_every_dotnet_step_runs_where_the_global_json_binds(self):
        """`global.json` binds to the invocation's working directory, not the project's folder.

        That single sentence is the reason run `46156820577` failed in `MrtCore.PriGen.targets`
        while this workflow *did* pin the SDK: `setup-dotnet` installed 8.0.4xx, and every step still
        ran `dotnet build app/src/...` from the repository root, where no global.json applies, so MSBuild
        came from the runner's default preview SDK 11.0.100 -- a path the annotation named outright.
        So the rule is structural and it is checkable without a runner: inside a `run:` block, a
        `dotnet` line must be preceded by `cd app` (or `Set-Location app`) and not have left it again.
        `dotnet --list-sdks` is exempt because it deliberately reports the machine rather than the
        build's selection, and so is quoted prose: the error message this workflow prints contains
        the word `dotnet`, and a gate that flags a sentence about the rule is a gate that will be
        edited rather than obeyed.
        """
        offenders, seen = [], 0
        for shell, body in re.findall(r"shell: (bash|pwsh)\n[ ]{8}run: \|\n((?:[ ]{10}.*\n?)+)", self.text):
            inside = False
            for raw in body.splitlines():
                line = raw.strip()
                if line.startswith("#"):
                    continue
                if re.match(r"^(cd|Set-Location)\.?\s+\.?\.?/?app/?$", line):
                    inside = True
                elif re.match(r"^(cd|Set-Location) (\.\.)?\.?\.?/?$", line) and inside:
                    inside = False
                quoted_prose = line.lstrip().startswith(("#", '"', "'", "echo", "*)"))
                if re.search(r"dotnet (build|test|restore|publish|--version)\b", line) \
                        and "--list-sdks" not in line and not quoted_prose:
                    seen += 1
                    if not inside:
                        offenders.append(f"{shell}: `{line[:72]}` runs outside app/")
                    elif re.search(r"dotnet \w+ app/", line):
                        offenders.append(f"{shell}: `{line[:72]}` still addresses app/ from the root")
        self.assertGreaterEqual(seen, 8, f"only {seen} dotnet invocations found; the gate is vacuous")
        self.assertEqual([], offenders, "; ".join(offenders))

    def test_the_job_says_out_loud_which_sdk_it_resolved(self):
        """A pin nobody prints is a pin nobody can audit after the fact.

        The step exists because the mismatch was invisible for five runs: the workflow asked for
        8.0.4xx, the tree floored at 8.0.100, and what actually compiled with was 11.0.100 -- all
        three statements true at once, and none of them printed.
        """
        self.assertEqual(2, self.text.count("Confirm the app tree resolves an SDK the Windows App SDK accepts"),
                         "both jobs must print and judge their resolved SDK")
        self.assertIn("8.0.4*", self.text, "the guard's expected band is the one the Windows App SDK names")
        self.assertIn("::error::the app tree resolved", self.text,
                      "and it announces a mismatch as an annotation, because that is the only channel out")
        self.assertNotIn("exit 1", self.text[self.text.index("Confirm the app tree resolves"):
                                            self.text.index("Confirm the app tree resolves") + 2000],
                         "the check reports: the build's own failure is the verdict, not this step's")

    def test_the_paths_filter_includes_the_new_tool(self):
        self.assertIn("tools/ci_annotations.py", self.text)

    def test_the_windows_job_cannot_be_erased_by_the_portable_one(self):
        # EXP-N's rule, applied to the exception it left behind. A repository that has *written down*
        # "a failure in the first must not be reported as a failure of the second" still has to be
        # checked for the case where the second job is skipped instead: `a2a20c8` had one failing
        # xunit case in `core-portable`, and the Windows half of the evidence reported `skipped`, so
        # `Build PC5.exe` went unmeasured for a defect in somebody else's step.
        # Parsed from the text rather than a YAML library: `tests/` may not import `yaml`, because
        # pyyaml is not installed on every host that runs these gates and a check that cannot import is
        # a check that quietly stops running. The job graph is three lines per job; this reads them.
        body = (REPO / ".github/workflows/windows-app.yml").read_text()
        needs = {}
        job_if = {}
        current = None
        for line in body.splitlines():
            job = re.match(r"^  ([a-z][a-z0-9-]*):$", line)
            if job:
                current = job.group(1)
                needs.setdefault(current, [])
                continue
            # Only a job-level `if:` -- four spaces, next to `needs:` -- because every consumer's steps are
            # full of step-level `if: always()` and a gate that read those would pass a job that skips.
            guard = re.match(r"^    if:\s*(.*)$", line)
            if guard and current is not None:
                job_if.setdefault(current, guard.group(1).strip())
            edge = re.match(r"^\s+needs:\s*(.*)$", line)
            if edge and current is not None:
                value = edge.group(1).strip()
                needs[current] = [] if value in ("[]", "") else [
                    v.strip().strip("'").strip('"') for v in value.strip("[]").split(",") if v.strip()]
            if re.match(r"^  [a-z][a-z0-9-]*:$", line) or re.match(r"^[a-z]", line):
                if re.match(r"^[a-z]", line):
                    current = None
        self.assertIn("app-windows", needs, "the job graph could not be read; the gate is vacuous")
        for name, parents in needs.items():
            if name in ("app-windows", "structure-gates"):
                self.assertEqual(parents, [],
                                 f"{name} must not depend on a job whose verdict it is not allowed to "
                                 "inherit; if the ordering seems useful, say what it protects instead")
        downstream = [n for n, parents in needs.items() if "app-windows" in parents]
        # "Nothing may sit downstream of the only job that can measure `PC5.exe`" was the rule while the graph
        # had no consumers of that measurement, and the reason behind it -- `a2a20c8`, where a red job elsewhere
        # left the Windows half reporting `skipped` -- is not a reason to forbid consumers. It is a reason to
        # require that a consumer cannot inherit the silence. So each one is checked, not banned:
        self.assertEqual([n for n in downstream if n != "app-guest-boot"], [],
                         f"an unexpected job gates on the measurement: {sorted(set(downstream) - {'app-guest-boot'})}")
        for name in downstream:
            self.assertIn("always()", job_if.get(name, ""),
                          f"{name} depends on app-windows without a job-level `if: always()`, so a red "
                          "build would leave it `skipped` -- and a job that never ran cannot tell 'no binary "
                          "was built' from 'the binary refused to run', which is the distinction it exists to make")
            tail = body[body.index("  " + name + ":"):]
            self.assertIn("needs.app-windows.result", tail,
                          f"{name} must read the verdict of the job it depends on and refuse on it, or its "
                          "own step is running against a binary that may not exist")
        # The comment is the record of why, so a future editor cannot re-add the edge as cleanup.
        body = (REPO / ".github/workflows/windows-app.yml").read_text()
        i = body.index("  app-windows:")
        self.assertIn("No `needs`", body[i:i + 1200],
                      "the reason has to be in the file, not only in a test message")

    def test_the_structure_gates_are_a_job_that_nothing_can_gate(self):
        """A red python gate must not be able to erase the Windows half's evidence.

        These gates were a step inside `core-portable`, where run `46111098559` showed what that
        means: the step failed, the job failed, and `app-windows` skipped on `needs` -- so a check
        about this repository's own files, needing no .NET and observing no Windows, decided
        whether M23 and M24 got any Windows evidence at all. The file's own header forbids exactly
        that ("a failure in the first must not be reported as a failure of the second"), so the
        gates are a job now, with no `needs` and nothing depending on them. `if: always()` was the
        wrong instrument: it keeps a *step* running inside a job that is already red, which is not
        the same as letting the verdicts stay separate.
        """
        start = self.text.index("  structure-gates:")
        job = self.text[start:]
        cut = job.index("\n  # ---", 10) if "\n  # ---" in job[10:] else len(job)
        job = job[:cut]
        head = job[:job.index("steps:")]
        self.assertNotIn("needs:", head, "the gates job must run on every push, not on another's verdict")
        self.assertIn("runs-on: ubuntu-latest", head)
        self.assertIn("timeout-minutes:", head)
        self.assertIn("mkdir -p build/logs", job,
                      "a step that writes a log into a directory another step owns is this "
                      "workflow's oldest defect, and it returned the day the gates moved")
        self.assertIn("test_ci_annotations.py", job,
                      "the reporter that makes failures legible is itself part of the safe dimension")
        self.assertIn("tools/safe_test_runner.py --modules", job,
                      "the gated test subset must explicitly omit its protected-input test cases")
        self.assertIn("--status $status", job,
                      "and it has to know the gates failed, or its silence reads as a pass")
        self.assertNotIn("structure gates", self.text[self.text.index("  core-portable:"):start],
                         "the .NET job must not still carry a copy of the gates")

    def test_the_record_steps_create_their_output_directory(self):
        """The first hosted run failed here: `tee build/…` with no `build/`, because the step
        that made it was skipped. A record step that cannot write is a lost verdict."""
        self.assertIn("mkdir -p build", self.text)
        self.assertIn("New-Item -ItemType Directory -Force -Path build/logs, build/app-trx",
                      self.text)

    def test_an_affirmative_claim_in_the_verdict_sits_inside_the_guard_that_earned_it(self):
        """The guest job ends with a step called `Say what this job proved, and what it did not`, and until run
        `46461278388` it proved nothing of the sort: every line of it was a literal, printed unconditionally, so a
        job whose parse gate had rejected its own script still went green while reciting that `PC5.exe` had started
        a real Linux guest. The step now reads each stage's output back and prints an affirmative sentence only
        from inside the guard that earned it. That shape is the whole claim of the step, so it is pinned: an
        affirmative line at the top level of that script is a claim with no evidence in front of it, and a
        reformat that un-indents one is the same fabrication returning quietly.
        """
        raw = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Say what this job proved[^\n]*\n(.*?)\n(?=\n  [a-z]|\Z)", raw, re.S)
        self.assertIsNotNone(m, "no verdict step at the end of the guest job")
        body = m.group(1)
        run = re.search(r"run: \|\n(.*)", body, re.S).group(1)
        lines = run.splitlines()
        # Each stage must be read back, not assumed: these are the outputs that would have to exist.
        for probe in ("steps.parse.conclusion", "steps.exe.outputs.sha256", "steps.qemu.outputs.path",
                      "steps.kernel.outputs.sha256", "steps.cc.outputs.spec", "steps.image.outputs.record_sha256",
                      "steps.runs.outputs.bootid"):
            self.assertIn(probe, run, f"the verdict never reads {probe}, so a claim about that stage is unfounded")
        affirmative = re.compile(
            r"was provisioned|started a real Linux guest|stopped gracefully|no survivor|matched the nonce"
            r"|was fetched|was resolved|re-check agreed|proved about a guest|chosen from the packaged artifact")
        headers = re.compile(r"STOPPED AT|NOTHING was proved|did not prove|WARNING|Each line|no refusals")
        top = 10
        found = 0
        for line in lines:
            text = line.strip()
            if not text.startswith("Say "):
                continue
            indent = len(line) - len(line.lstrip())
            if affirmative.search(text) and not headers.search(text):
                found += 1
                self.assertGreater(indent, top,
                                   f"an affirmative claim is printed at the top level of the verdict step, so it "
                                   f"is printed whatever the run did: {text[:90]}")
        self.assertGreater(found, 4,
                           "the verdict step printed almost no affirmative claims at all, which means the guards "
                           "above have nothing left to guard and this test has gone quiet by accident")

    def test_multiline_commands_are_continuations_not_new_statements(self):
        """A `run:` block is YAML-folded, so every line is a separate shell statement.

        The bug this looks for was in this file's first version: `dotnet test ...` on one line
        and `--logger "trx;..."` on the next, which the shell reads as a second command named
        `--logger` and the run dies with "command not found" for a flag that exists. A line may
        only start with an option if the line before it ends with the continuation marker its
        own shell understands -- `\\` in bash, a backtick in pwsh.

        Two things were wrong with this case when run `46486413592` found it, and both are recorded here because
        both are the kind of mistake that makes a green gate mean nothing. First the reading: its job split ended
        at `|$`, and in multiline mode that alternative only matches where a line is empty, so the loop stopped at
        the first blank line inside each job -- 788 characters of an 81,556-character job for `app-windows` -- and
        examined almost nothing while reporting that nothing was wrong. A gate that reads a prefix is worse than no
        gate for the same reason a skipped test is: the reader cannot tell it looked. So the split now runs to
        `\Z` and the case counts the steps it saw, which is the generalisable rule: *a scan must certify its own
        coverage*. Second the rule: pwsh ends a command *argument* at a line break even with a parenthesis still
        open, so `Set-Content -Path (Join-Path $env:GITHUB_WORKSPACE` followed by the path on the next line is two
        statements and the second one is a command named `'build/guest-boot/guest-kernel-identity.txt')`. Bash
        continues inside parentheses, which is why the assumption keeps being carried across, and why the rule
        above -- about a line *starting* with an option -- cannot see it.
        """
        offenders = []
        jobs = re.findall(r"^  ([\w-]+):\n((?:.*\n)*?)(?=^  [\w-]+:|\Z)", self.text, re.M)
        seen = sum(len(re.findall(r"^      - name: ", body, re.M)) for _, body in jobs)
        self.assertEqual(seen, len(re.findall(r"^      - name: ", self.text, re.M)),
                         "this case read a prefix of the workflow and reported the rest as clean")
        for _, job in jobs:
            in_run = False
            shell = "bash"
            previous = ""
            for raw in job.splitlines():
                stripped = raw.strip()
                if stripped.startswith("shell:"):
                    shell = stripped.split(":", 1)[1].strip()
                if stripped.startswith("run:"):
                    in_run, previous = True, ""
                    if stripped != "run: |" and stripped != "run: >":
                        previous = stripped.split("run:", 1)[1].strip()
                    continue
                if not in_run:
                    continue
                if not stripped or re.match(r"^(- name:|uses:|with:|if:|id:|name:|shell:)", stripped):
                    in_run = False
                    continue
                # One backslash ends a bash line continuation. The case used to test for two, which no line
                # ever carries, and never showed because the truncated read never reached a line that needed it:
                # a wrong test and a blind test fail open in exactly the same direction.
                continued = previous.endswith("\\") if shell == "bash" else previous.endswith("`")
                if stripped.startswith(("--", "-p:", ">&", ">", "|")) and not continued:
                    offenders.append(f"{stripped[:60]!r} (previous line: {previous[-24:]!r})")
                previous = stripped
        self.assertEqual([], offenders,
                         "these run lines would execute as their own commands: " + "; ".join(offenders))
        unclosed = []
        for _, job in jobs:
            in_run = False
            shell = "bash"
            for raw in job.splitlines():
                stripped = raw.strip()
                if stripped.startswith("shell:"):
                    shell = stripped.split(":", 1)[1].strip()
                if stripped.startswith("run:"):
                    in_run = True
                    continue
                if not in_run or not stripped or stripped.startswith("#"):
                    continue
                if re.match(r"^(- name:|uses:|with:|if:|id:|name:|shell:)", stripped):
                    in_run = False
                    continue
                if shell == "pwsh" and stripped.count("(") > stripped.count(")") \
                        and re.search(r"-\w+\s*\([^()]*$", stripped):
                    unclosed.append(f"{stripped[-70:]!r} opens a parenthesised argument and ends the line")
        self.assertEqual([], unclosed,
                         "a pwsh command argument cannot be continued across a line break by an open "
                         "parenthesis; pass a variable instead: " + "; ".join(unclosed))


    def test_no_pwsh_message_is_left_hanging_on_a_trailing_plus(self):
        """A `Say` whose message hangs on a trailing `+` prints half a sentence and reports nothing at all.

        The workflow is its own evidence, twice over. Its per-leg notice was written as `Say "... settings file is
        'test-backend', " +` with `"image record '…'"` on the next line, and in run `46512428130` and again in
        `46526989618` all six of those annotations stopped at the comma -- the `image record` half never reached the
        stream, on any leg, in either run. In the same steps the twelve multi-line `$failures += "…" + "…"` messages
        arrived complete, because an assignment is an expression and an expression continues. So the rule is about
        context, and a check that merely looked for `+` at the end of a line would have to be wrong in one direction
        or the other. The scan certifies that it read the whole file, the way the option-continuation gate beside it
        does, because a gate that reads a prefix reports silence as health.
        """
        offenders = pwsh_orphaned_tails(self.text)
        self.assertEqual([], offenders,
                         "these pwsh command calls end on an operator, so their tails execute as bare strings and "
                         "the annotation loses its explanation: " + "; ".join(offenders))
        # The exempted idiom has to still be there. If the assignment continuations ever disappear, the assertion
        # above stops distinguishing anything and passes for the wrong reason.
        continuations = re.findall(r'^\s+\$failures \+= ".*" \+$', self.text, re.M)
        self.assertGreaterEqual(len(continuations), 8,
                                "the assignment-context continuations this rule exempts are no longer in the file "
                                f"(found {len(continuations)}), so this case can no longer tell the two apart")

    def test_the_orphan_tail_rule_fires_on_a_message_and_not_on_an_assignment(self):
        """Both directions, on text this case owns, so neither half can pass by matching nothing.

        The shape that cost six annotations must be named with its step and its line; the shape that printed whole
        in the same run must be left alone. Without the second half the first is a description with an assert
        attached, which is the failure mode this repository now checks for by name.
        """
        broken = """      - name: Launch and report
        shell: pwsh
        run: |
          Say "the leg read back 'qemu-generic-guest', " +
              "image record 'x'"
          $failures += "the guest run's record path is 'x', not the image " +
                       "this job built and re-checked"
"""
        hits = pwsh_orphaned_tails(broken)
        self.assertEqual(1, len(hits),
                         "the Say continuation must be reported and the assignment continuation must not: "
                         + "; ".join(hits))
        self.assertIn("Launch and report", hits[0], "an offender has to name the step a reader would open")
        self.assertIn("line 4", hits[0], "and the line number, because the message is the only address left")
        self.assertIn("Say", hits[0])
        clean = """      - name: Launch and report
        shell: pwsh
        run: |
          $msg = "one message, continued " +
                 "in expression context"
          Say $msg
          if ($x) {
            $failures += "a refusal that says " + "enough to act on"
          }
"""
        self.assertEqual([], pwsh_orphaned_tails(clean),
                         "assignment, expression and a one-line Say must all stay unreported, or the gate is a "
                         "tax instead of a rule")


if __name__ == "__main__":
    unittest.main()
