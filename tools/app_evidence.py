#!/usr/bin/env python3
"""Turn one `dotnet test` run into PC5's app-dimension evidence record.

The transformation's rule is that a subsystem's health is *derived*, never asserted: the
legacy pipeline already files `docs/evidence/ci/<run>.json` from the Actions API, and this
is the equivalent for the Windows application. It reads the TRX the test host wrote and
prints a record. It has no argument that can say "passed" on its own, and it refuses a
`passed` verdict over zero executed tests, which is what a green no-op looks like.

    python3 tools/app_evidence.py --trx build/app-tests.trx --out docs/evidence/app/1.json \
        --subsystem app --commit "$GITHUB_SHA" --run "$GITHUB_RUN_ID"

Statuses are exactly the vocabulary the roadmap is allowed to show: passed, failed, blocked,
not_run, unknown. `not_run` never becomes `failed`, and `unknown` never becomes `passed`.

`--name-failures` has a ceiling worth stating where the flag is defined, because it is the ceiling of
this whole file's second half: it reads the run's *annotations*, and a green run writes none. Its output is
therefore either a list of failure titles or the sentence that there were none to name — which is a statement
about the annotation stream, not a proof about the code. The same limit is written into the workflow that calls
it and, for the sibling that parses a hosted `RealGuestCheck` line, into `tools/real_guest_evidence.py` beside
its own shape note: a tool that reports no failures on a run that produced no annotations is reporting what it
was given, and a check of that shape belongs beside the assertion that pins the format it parses.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

#: The escaping rules for `::` workflow commands belong to the annotation tool, and importing them is the
#: alternative to a second copy that can drift: `quote` decides what a message may contain, and two
#: deciders is how an annotation ends up printing a parameter block early.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_annotations  # noqa: E402 -- same-directory sibling; one writer for the escape rules

SCHEMA = "pc5.app-evidence/1"
OUTCOMES = ("Passed", "Failed", "NotExecuted", "Timeout", "Aborted", "Inconclusive",
            "Pre-init failure", "Post-init failure")
STATUSES = ("passed", "failed", "blocked", "not_run", "unknown")

#: The most a CI job that only builds and unit-tests a portable library may be read as.
#: Genuine guest execution is not reachable from here, and this constant is the proof
#: that the tool cannot be talked into claiming it.
MAXIMUM_CLAIM = "application-builds (E1); no guest of any kind ran here"


TRX_NS = "{http://microsoft.com/schemas/VisualStudio/TeamTest/2010}"


def parse_trx(path: Path) -> tuple[dict, str | None]:
    """`({"executed","passed","failed","skipped"}, error)`, either half allowed to be empty."""
    if not path.exists():
        return {"executed": 0, "passed": 0, "failed": 0, "skipped": 0}, (
            f"no TRX at {path}: the test step produced no result file")
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        return {"executed": 0, "passed": 0, "failed": 0, "skipped": 0}, f"unreadable TRX: {exc}"

    counts = {"Passed": 0, "Failed": 0, "NotExecuted": 0, "other": 0}
    for result in root.iter(f"{TRX_NS}UnitTestResult"):
        outcome = (result.get("outcome") or "").strip()
        if outcome in counts:
            counts[outcome] += 1
        else:
            counts["other"] += 1

    tests = {
        "executed": sum(counts.values()),
        "passed": counts["Passed"],
        "failed": counts["Failed"],
        "skipped": counts["NotExecuted"] + counts["other"],
    }
    return tests, None


def failed_tests(path: Path) -> tuple[list, str | None]:
    """`([(fully qualified case name, first message line)], error)` for the TRX at `path`.

    The console prose is not the source here. `tools/ci_annotations.py` already tries to read a failing
    case's name out of `dotnet test`'s output, and the hosted run at `56e6f38` is the evidence that the
    attempt is shape-dependent: the tally line matched, the per-case line did not, and the Checks tab
    therefore said `Failed: 1, Passed: 163` with no name attached — while the raw log, which does hold the
    name, is served from a blob host this sandbox cannot reach. The result file has no such problem: it is
    XML with the case name in an attribute, so one read of it survives every change a runner makes to its
    console layout. Absent and unparseable files are reported as an inability to read, never as an empty
    list, because "no failures" and "no data" are different findings and this repository has already paid
    for conflating them.
    """
    if not path.exists():
        return [], f"no TRX at {path}: the test step produced no result file"
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        return [], f"unreadable TRX: {exc}"
    out = []
    for result in root.iter(f"{TRX_NS}UnitTestResult"):
        if (result.get("outcome") or "").strip() != "Failed":
            continue
        name = (result.get("testName") or "(unnamed case)").strip()
        message = ""
        for info in result.iter(f"{TRX_NS}Message"):
            message = (info.text or "").strip()
            break
        first = message.splitlines()[0].strip() if message else "no message recorded"
        out.append((name, first))
    return out, None


def format_failures(entries: list, error: str | None, limit: int = 10) -> list:
    """The workflow-command lines for `failed_tests`, capped, and always printable as a notice.

    Capped because the annotation channel is ten-ish lines wide per step and this step is not the place to
    rediscover that; the count is printed first so a reader can see whether the cap bit. Never an `::error::`:
    a naming step that could fail a job would be a second, unrelated reason for the job to be red.
    """
    if error:
        return [f"::warning::{ci_annotations.quote(error)}"]
    if not entries:
        # Conditional on purpose. The step runs on `always()`, so this line prints on green runs as well as
        # red ones, and the previous wording asserted "the red is not a test assertion" to a job that had no
        # red at all -- a claim about an outcome the tool cannot see, in the one channel a reader trusts to
        # be a fact. What the tool *can* see is the file: it holds no Failed case. What the file means depends
        # on the job, so the sentence hands that half back to the reader.
        return ["::notice::the result file holds no Failed case; if this job is red then the cause is not a "
                "test assertion (a build or a runner failure is), and if it is green this line means nothing "
                "was asserted by the tests"]
    lines = [f"::notice::failed cases in the result file: {len(entries)}"
             + (f" (the {limit} below are the first; the file holds the rest)" if len(entries) > limit else "")]
    lines += [f"::notice::{ci_annotations.quote(name)}: {ci_annotations.quote(text)}" for name, text in entries[:limit]]
    return lines


def decide(tests: dict, error: str | None, forced: str | None) -> tuple[str, str]:
    """The verdict, with the sentence that explains it. Never inferred from optimism."""
    if forced:
        if forced not in STATUSES:
            raise SystemExit(f"--status must be one of {', '.join(STATUSES)}; found {forced!r}")
        if forced == "passed" and tests["executed"] == 0:
            raise SystemExit("refusing to record 'passed' with zero executed tests; a green no-op is not evidence")
        return forced, f"status supplied by the caller ({forced}) and cross-checked against the result file"
    if error:
        return "not_run", error
    if tests["failed"] > 0:
        return "failed", f"{tests['failed']} of {tests['executed']} tests failed"
    if tests["executed"] == 0:
        return "unknown", "the result file held no test results at all"
    if tests["passed"] == 0:
        return "unknown", f"{tests['executed']} tests ran and none passed; nothing was established"
    return "passed", f"{tests['passed']} of {tests['executed']} tests passed ({tests['skipped']} skipped)"



#: A compiler diagnostic, in the two shapes a Windows build log actually shows.
DIAG_ERROR = re.compile(r"error\s+(?P<id>[A-Za-z]+\d+)\s*:\s*(?P<message>.*?)\s*(?:\[(?P<project>[^\]]*)\])?\s*$",
                        re.S)
DIAG_FILE = re.compile(r"(?P<file>[A-Za-z]:\\[^:\r\n]*?\.(?:cs|csproj|xaml|props|targets))\s*\(?(?P<line>\d+)?[,:]?", re.I)


#: A compiler diagnostic line, and the two internal marks that let a wrapped one be reassembled.
#: The marks cannot collide with log text, and both are stripped before anything is quoted.
DIAG_ERROR = re.compile(r"error\s+(?P<id>[A-Za-z]+\d+)\s*:\s*(?P<message>.*?)\s*"
                        r"(?:\[(?P<project>[^\]]*)\])?\s*$", re.S)
DIAG_FILE = re.compile(r"(?P<file>[A-Za-z]:\\[^:\r\n]*?\.(?:cs|csproj|xaml|props|targets))"
                       r"\s*\(?(?P<line>\d+)?[,:]?", re.I)
ERROR_MARK = "\x00error\x00"
TAIL_MARK = "\x00tail\x00"
#: The keys `read_launch` builds its verdict from, and therefore the keys a complete record must carry.
#: Kept as one list so the audit cannot drift away from the reader — `LaunchEvidenceTests` asserts every
#: name here is read by this function and written by the workflow step.
NOTICE_LIMIT = 4000

AUDITED_KEYS = ("exit_code", "timed_out", "marker", "process_created", "log",
                "log_elsewhere", "cpu_at_deadline")

#: Fields the step measures about the binary and about itself, which must never arrive blank: a blank
#: here is a broken measurement rather than an unfavourable one (run `46238536254` printed `bytes=` and
#: nothing else, and the notice read as a fact about the build).
MEASUREMENT_KEYS = ("cpu_at_deadline", "bytes", "sha256", "exe", "log", "child_modules_status",
                    "control_log_instrument")

MARKER_LINE = "pc5.selfcheck.result"       # the line PC5 prints when it has composed itself


def read_buildlog(spec: str, limit: int = 4) -> tuple[list, bool]:
    """The compiler's own error lines, unwrapped, from the build log the step tee'd.

    Returns `(diagnostics, log_found)`, and the pair matters: on a green build with no readable log the
    list is empty and `log_found` is false, which is a fact about the step; a synthetic "error" row
    there would turn a passing dimension into a failing one, and a silently empty list would hide the
    difference between "the compiler was silent" and "nobody read the compiler".

    Why the reassembly exists at all: MSBuild's console logger wraps a long diagnostic to the console
    width, and the wrap can fall *before* the colon (leaving the address alone on one line) or *after*
    it (leaving the message to continue on the next). Either way the two halves are useless apart —
    run `46207792409` filed nine `CS0227` errors against the workflow file precisely because the
    half that carried the address matched no diagnostic pattern. Physical lines are therefore folded
    into logical ones before any matching happens, by identity of the previous line rather than by
    re-guessing where the cut fell.

    Nothing is invented: `file` and `line` are filled only when the log named them.
    """
    if not spec:
        return [], False
    path = Path(spec)
    if not path.is_file():
        return [], False

    joined: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        if DIAG_ERROR.search(line):
            if joined and joined[-1].startswith(TAIL_MARK):
                # The wrap fell before the colon: prepend the orphan address, in the compiler's order.
                joined[-1] = joined[-1][len(TAIL_MARK):].rstrip() + " " + ERROR_MARK + line
            else:
                joined.append(ERROR_MARK + line)
            continue
        if joined and joined[-1].startswith(ERROR_MARK):
            joined[-1] = joined[-1] + " " + line      # continuation of a diagnostic mid-sentence
            continue
        if DIAG_FILE.search(line):
            joined.append(TAIL_MARK + line)            # an address, so far ownerless
        else:
            joined.append(line)

    out = []
    for entry in joined:
        body = entry.replace(TAIL_MARK, "").replace(ERROR_MARK, " ")
        m = DIAG_ERROR.search(body)
        if not m:
            continue
        where = DIAG_FILE.search(body)
        out.append({"id": m.group("id"),
                    "message": " ".join(m.group("message").split())[:400],
                    "file": (where.group("file") if where else ""),
                    "line": (int(where.group("line")) if where and where.group("line") else None)})
        if len(out) >= limit:
            break
    return out, True


def _marker_from_elsewhere(paths):
    """Read the marker from a log PC5 wrote somewhere the step did not point it at.

    `Pc5Paths.Root()` honours `PC5_HOME` only when the child can see it, so "no log at PC5_HOME"
    has two readings: the application never reached its first line, or the step's environment never
    reached the child. They are opposite findings, and the way to tell them apart is to look in the
    directories the application would have used by itself. A marker found there is still the
    application's own word, so this is not a loosening of what counts as evidence - it is a
    correction of where the step was listening. Nothing is inferred: the line must be the one PC5
    prints, in a file that exists.
    """
    found = []
    for spec in paths:
        try:
            path = Path(str(spec))
            if not path.is_file():
                continue
            hits = [line.strip() for line in
                    path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if MARKER_LINE in line]
            if hits:
                found.append((hits[-1], str(path)))
        except OSError:
            continue          # unreadable counts as absent; the step already said it looked
    return found


def read_launch(spec: str) -> dict | None:
    """Validate the headless-launch result a CI step measured, or refuse it.

    The step that produces this file runs the built `PC5.exe --diagnostics`, so it is the only
    evidence in the repository that distinguishes "the process started" from "the application
    initialized". That distinction is the whole content of the block, and the checks below exist
    because a record with the wrong shape in it would be worse than no record: it would read like
    a launch test.

    Three refusals, each naming a way a green step can hide a red fact:

    * a timeout or a missing exit code is not a pass — the runner gave up, or the binary died
      before the runtime could report anything;
    * `window_shown` may never be true from a headless runner, so a file that says so is a bug or
      an overclaim, and the honest answer lives in `docs/engineering/WINDOWS_VALIDATION.md`;
    * `initialized` is only true when the application's own marker line is in the log. An exit
      code of 0 with no marker is the process exiting, not the composition succeeding. The marker may
      be read from a log the step did not point `PC5_HOME` at - see `_marker_from_elsewhere` - but
      never from anything other than the line the application prints itself.
    """
    # Every branch returns the same keys. That is the point of the fixed shape below: a reader that
    # has to guess whether `initialized` exists will eventually read its absence as consent.
    def skeleton(state: str, detail: str) -> dict:
        return {"state": state, "detail": detail, "exit_code": None, "timed_out": False,
                "process_created": False, "initialized": False, "window_shown": False,
                "install_prompt": False,
                "arguments": [], "exe": "", "bytes": None, "sha256": "", "log": "", "marker": "",
                "marker_log": "", "log_elsewhere": [], "cpu_at_deadline": "",
                "record_audit": "no record, so nothing to audit"}

    if not spec:
        # No file named, so nothing was measured — which is a state, not an absence.
        return skeleton("not_measured",
                       "this record was filed without --launch, so no process was started by it")
    path = Path(spec)
    if not path.is_file():
        return skeleton("not_run", f"the launch step named {spec} and no such file exists, so the "
                                  "step that should have started PC5.exe never wrote a result")
    raw = json.loads(path.read_text(encoding="utf-8"))
    # The step can annotate as much as it likes and the annotation channel can still lose it: run
    # `46240557562` executed a `Say` between two that arrived, and the two in the middle never showed up
    # in the annotation list at all. So the audit of *this file's* completeness lives here, in Python,
    # where it can be tested on this host and where the notice carrying it is the one that has survived
    # every run so far.
    missing = [key for key in AUDITED_KEYS if key not in raw]
    # Emptiness is a defect only for the fields the *step* measures. An empty `marker` is PC5's
    # silence, which is a finding; an empty `cpu_at_deadline` is the step failing to look, which is not.
    blank = [key for key in MEASUREMENT_KEYS if raw.get(key) in ("", None, [])]
    # ...except the CPU sample, which only a parked child can give: `cpu_at_deadline` is read at the deadline,
    # and a run where PC5 answers in 74 ms has no deadline to sample. Demanding it there would call the first
    # verified launch of this application an incomplete record — which is exactly what run `46267691162` did,
    # and the reason a missing measurement is only a defect when the instrument could have made it.
    if blank and not raw.get("timed_out") and raw.get("exit_code") is not None:
        blank = [key for key in blank if key != "cpu_at_deadline"]
    # An instrument that failed has to say how. Run `46253068873` reported `built=failed exit=1` while the
    # build's own words sat filed in `control_build_tail` and unread, so "the fixture is broken" and "the
    # runner refused `dotnet`" looked identical — and only one of them can be fixed from a checkout.
    ctrl_build = str(raw.get("control_project_build", ""))
    blind = ""
    if ctrl_build and not ctrl_build.startswith("ok") and raw.get("control_build_tail") in ("", None):
        blind = ("the control's build reported a failure with no `control_build_tail`, "
                 "so the cause of an instrument's own failure is not on file")
    audit = "the record carries every key the verdict is built from"
    if missing or blank or blind:
        audit = ("incomplete: " + "; ".join(
            ([f"no {key} key" for key in missing] + [f"the step measured no {key}" for key in blank]
             + ([blind] if blind else []))))
    exit_code = raw.get("exit_code")
    marker = str(raw.get("marker", ""))
    timed_out = bool(raw.get("timed_out"))
    elsewhere = [str(p) for p in (raw.get("log_elsewhere") or [])]
    marker_log = ""
    if not marker and elsewhere:
        recovered = _marker_from_elsewhere(elsewhere)
        if recovered:
            marker, marker_log = recovered[0]
    cpu = str(raw.get("cpu_at_deadline", ""))
    # `initialized` is the application's own word and nothing else, so a timeout cannot cancel it.
    # A GUI process that printed its verdict and then had no reason to exit did initialize; the fact
    # this run failed to produce is an exit. Collapsing the two would file "PC5 never started" over a
    # run in which PC5 started, composed itself and reported, which is the opposite finding.
    initialized = "ok" in marker
    if timed_out or exit_code is None:
        state = "failed"
        if initialized:
            detail = ("the launch step hit its timeout after the application had already reported "
                      "initialization: " + marker
                      + (" (read from " + marker_log + ", not from the path PC5_HOME named)"
                         if marker_log else "")
                      + "; process creation and initialization are measured here, and the fact this "
                        "run did not produce is a clean exit")
        else:
            trace_bytes = raw.get("corehost_trace_bytes")
            trace_tail = str(raw.get("corehost_trace_tail", ""))
            sdk_lines = [str(x) for x in (raw.get("corehost_sdk_lines") or [])]
            managed_count = raw.get("corehost_managed_count")
            winui = str(raw.get("corehost_winui_named", ""))
            managed_last = str(raw.get("corehost_managed_last", ""))
            ctrl_marker = str(raw.get("control_marker", ""))
            log_instrument = str(raw.get("control_log_instrument", ""))
            mod_status = str(raw.get("child_modules_status", ""))
            mod_coreclr = str(raw.get("child_modules_coreclr", ""))
            mod_hostfxr = str(raw.get("child_modules_hostfxr", ""))
            mod_hostpolicy = str(raw.get("child_modules_hostpolicy", ""))
            mod_appsdk = str(raw.get("child_modules_appsdk", ""))
            mod_total = raw.get("child_modules_total")
            ctrl_parent_coreclr = str(raw.get("control_parent_coreclr", ""))
            ctrl_build = str(raw.get("control_project_build", ""))
            ctrl_exit = str(raw.get("control_exit", ""))
            ctrl_build_tail = str(raw.get("control_build_tail", ""))
            mod_key_names = str(raw.get("child_modules_key_names", ""))
            mod_appsdk_names = str(raw.get("child_modules_appsdk_names", ""))
            mod_entry_names = str(raw.get("child_modules_entry_names", ""))
            mod_entry = str(raw.get("child_modules_entry_assembly", ""))
            mod_winui = str(raw.get("child_modules_winui_mapped", ""))
            win_status = str(raw.get("host_window_status", ""))
            win_count = raw.get("host_window_count")
            win_list = str(raw.get("host_windows_at_deadline", ""))
            child_win = str(raw.get("child_main_window_title", ""))
            route_status = str(raw.get("dotnet_route_status", ""))
            route_exit = str(raw.get("dotnet_route_exit", ""))
            route_marker = str(raw.get("dotnet_route_marker", ""))
            route_out = str(raw.get("dotnet_route_stdout", ""))
            route_err = str(raw.get("dotnet_route_stderr", ""))
            clr_state = str(raw.get("coreclr_log_state", ""))
            clr_bytes = raw.get("coreclr_log_bytes")
            clr_log_lines = str(raw.get("coreclr_sdk_lines", "unknown"))
            clr_last = str(raw.get("coreclr_last", ""))
            detail = ("the launch step hit its timeout, which is a runner giving up rather than an "
                      "application answering"
                      + ("; child cpu at the deadline: " + cpu if cpu else "")
                      + ("; no marker in the log at PC5_HOME or in the roots PC5 falls back to"
                         if elsewhere else "")
                      + (f"; the .NET host wrote {trace_bytes} bytes of COREHOST_TRACE"
                         f" and its tail is {trace_tail[:800]!r}" if trace_bytes else "")
                      + (f"; the loader's own words about the SDK: {' ;; '.join(sdk_lines)[:500]!r}"
                         if sdk_lines else "")
                      + (f"; host-trace lines mentioning 'managed': {managed_count} (a loose count — "
                         "it matches the host's assembly-list dump, so it cannot say whether managed code ran), "
                         f"and `Microsoft.WinUI.dll` was in the list the host handed the runtime: "
                         f"{str(raw.get('corehost_tpa_winui', 'unknown'))}, last match: {managed_last[:80]!r}"
                         if managed_count is not None else "")
                      + (f"; CoreCLR's own startup log: state={clr_state or 'unknown'} bytes={clr_bytes}, "
                         f"SDK/load-error lines: {clr_log_lines}, last: {clr_last[:120]!r}"
                         # Run `46256975019` ran the positive control and it entered managed code with no startup
                         # log, which makes this variable a property of a retail coreclr rather than a witness
                         # about anything. Printing the old reading now would assert what the calibration refuted,
                         # so the sentence changes when the control says `void` — and only then.
                         + (" — and the control has shown this runtime ignores DOTNET_LogFile, so an absent log "
                            "here is a property of the instrument and no evidence about the runtime"
                            if log_instrument == "void" and not clr_bytes else
                            (" — the runtime wrote, so the wait is after the handover" if clr_bytes else
                             " — which on the reading of this instrument means the runtime wrote nothing"))
                         if clr_bytes is not None else "")
                      + ("; the positive control: built=" + (ctrl_build or "unknown")
                         # `built=failed exit=1` and `exit=not run` in one sentence read as two exit codes for
                         # one event; they are the build's and the process's, and the label says which.
                         + " run-exit=" + (ctrl_exit or "unknown")
                         + (f"; the build's own words: {ctrl_build_tail[:300]!r}"
                            if ctrl_build_tail and not ctrl_build.startswith("ok") else "")
                         + ", managed-entry marker " + (ctrl_marker or "not recorded")
                         + ", so DOTNET_LogFile on this runtime is " + (log_instrument or "unclassified")
                         if ctrl_marker or log_instrument or ctrl_build else "")
                      + ("; the module snapshot taken from outside the child at its deadline: "
                         f"coreclr={mod_coreclr or 'unknown'} hostfxr={mod_hostfxr or 'unknown'} "
                         f"hostpolicy={mod_hostpolicy or 'unknown'} WindowsAppRuntime={mod_appsdk or 'unknown'} "
                         f"total={mod_total if mod_total is not None else 'unknown'} status={mod_status or 'unknown'}"
                         + (f", loaded={mod_key_names[:150]}" if mod_key_names else "")
                         + (f", sdk={mod_appsdk_names[:150]}" if mod_appsdk_names else "")
                         # What a *load* cannot say, the opened-names list can: mapped by hostpolicy's deps
                         # probing before managed code runs, versus opened because the runtime went looking for
                         # an entry point. Absent on records written before the field existed, and rendered as
                         # absent rather than as a `no`, which would be inventing an observation.
                         + (f"; what the child had opened: entry-assembly={mod_entry or 'unknown'} "
                            f"winui={mod_winui or 'unknown'}"
                            + (f" names={mod_entry_names[:150]}" if mod_entry_names else "")
                            if mod_entry or mod_winui or mod_entry_names else "")
                         # A parked process with nothing on stdout and no exit code has one explanation left that
                         # needs no cooperation to test: something else in the session is holding a window it is
                         # waiting on. `not attempted` and `access failure` are printed as themselves, because an
                         # empty window list from a collector that could not read is not "no dialog was up".
                         + (f"; what was on screen at that instant: status={win_status or 'not attempted'} "
                            f"count={win_count if win_count is not None else 'unknown'}"
                            # A titled window owned by PC5.exe is not the application's window, and the record
                            # has to say so in the same breath: `window_shown` stays whatever PC5 reported.
                            + (f" child-window={child_win[:120]!r} (a box, not the application's window)"
                               if child_win else "")
                            + (f" windows={win_list[:200]!r}" if win_list else "")
                            if win_status or win_count is not None else "")
                         + (f"; the same assembly through `dotnet` instead of the apphost: "
                            f"status={route_status} exit={route_exit or 'not run'} "
                            f"self-check marker={route_marker or 'not looked'}"
                            + (f", stderr: {route_err[:900]!r}" if route_err.strip() else "")
                            + (f", stdout: {route_out[:300]!r}" if route_out.strip() else "")
                            if route_status else "")
                         if mod_status or mod_coreclr else ""))
    elif exit_code == 0 and initialized:
        state = "verified"
        detail = f"exit 0 with the application's own marker: {marker}"
    elif exit_code == 0:
        state = "failed"
        detail = "exit 0 without the marker line, so the process left without reporting a verdict"
    else:
        state = "failed"
        detail = f"exit {exit_code}: {marker or 'no marker line in the log'}"
    # Instrument F, and its calibration, in the tool's words rather than a reader's inference. A stack reader
    # that cannot see the control's known frames cannot see anything, so its zeros describe the tool; the shape
    # of this block is the one instrument B never had, and it is why an absent reading is still filed as a state.
    stack_tool = str(raw.get("stack_tool_status", ""))
    stack_clause = ""
    if stack_tool:
        ctrl_frames = str(raw.get("control_stack_frames", ""))
        ctrl_status = str(raw.get("control_stack_status", ""))
        child_status = str(raw.get("child_stack_status", ""))
        child_frames = str(raw.get("child_stack_frames", ""))
        child_top = str(raw.get("child_stack_top", ""))
        route_frames = str(raw.get("route_stack_frames", ""))
        route_status = str(raw.get("route_stack_status", ""))
        route_top = str(raw.get("route_stack_top", ""))
        if stack_tool != "installed":
            stack_clause = (f"; managed stacks: the reader was not available ({stack_tool}), so every frame count "
                       "below is a property of the instrument and not of the processes")
        elif ctrl_frames in ("", "0"):
            stack_clause = (f"; managed stacks: the reader ran but saw {ctrl_frames or 'nothing'} in the control, "
                       "a process known to hold managed frames, so the child and route counts here measure the "
                       "reader and not the run "
                       f"(control status={ctrl_status or 'not taken'})")
        else:
            stack_clause = (f"; managed stacks: control frame-lines={ctrl_frames}, parked child "
                       f"status={child_status or 'not taken'} frame-lines={child_frames}, parked route "
                       f"status={route_status or 'not taken'} frame-lines={route_frames}"
                       + (f"; child top: {child_top[:420]!r}" if child_top.strip() else "")
                       + (f"; route top: {route_top[:420]!r}" if route_top.strip() else ""))
    # The box's body, with the same privilege as the frames: both are answers to the question this branch is
    # currently asking, and a clause that can be cut must not be last. An unreadable dialog is filed as a reader
    # that failed, never as a dialog with nothing in it.
    body_status = str(raw.get("dialog_body_status", "") or "").strip()
    if body_status == "None":
        # A JSON null landing in a string slot is an unread field, which is the same state as an absent one.
        body_status = ""
    body_texts = str(raw.get("dialog_body_texts", ""))
    body_clause = ""
    if body_status == "not attempted" and exit_code == 0 and not timed_out:
        # The sweep that reads a box belongs to the deadline, and a child that answers leaves no deadline: the
        # reader was never asked. Run 46271956955 filed exactly that, and the notice called it `the reader could
        # not look (not attempted)` — a verdict on the instrument for the run's own success.
        body_clause = ("; the box's own words: no dialog was opened before the answer, because the child "
                       "exited instead of parking")
    elif not body_status and exit_code == 0 and not timed_out:
        # Nothing was read because there was nothing to read, and the exit is what proves it: a process that
        # answers in milliseconds never raises a refusal box. Run `46267691162` printed this case as a broken
        # reader (`the reader could not look (None)`), blaming the instrument for the run's success; an absence
        # is a finding only when the record says it is one, and only when the instrument could have seen it.
        body_clause = ("; the box's own words: no dialog was open at the deadline, because the child "
                       "answered instead of parking")
    elif body_status:
        if body_status != "ok":
            body_clause = f"; the box's own words: the reader could not look ({body_status[:160]})"
        elif body_texts.strip():
            body_clause = (f"; the box's own words: {body_texts[:900]!r} "
                           f"(from {raw.get('dialog_child_count', 'unknown')} controls under that window)")
            if "do you want to install" in body_texts.lower():
                # The run is not slow and the app is not dead: the process is parked on a question that no
                # headless session can answer. Say that, because "timed out" invites a fix to the timeout.
                body_clause += ("; and that is the stop — an interactive install prompt with no console to "
                                "answer it, not a startup that is taking a long time")
        else:
            body_clause = (f"; the box's own words: the dialog held no readable text in "
                           f"{raw.get('dialog_child_count', 'unknown')} controls, which is a finding about the "
                           "controls and not a claim that the box was empty")
    if stack_clause or body_clause:
        detail = (stack_clause + body_clause).lstrip("; ") + "; " + detail
    if len(detail) > NOTICE_LIMIT:
        # Truncating silently is what the channel was already doing to us. Say the word count out loud and
        # point at the payload, so a reader knows a clause is missing instead of reading its absence as consent.
        detail = (detail[:NOTICE_LIMIT - 130].rsplit("; ", 1)[0]
                  + f"; notice cut at {NOTICE_LIMIT} characters for the annotation channel, so the clauses after "
                    "this one are in the payload and not here")
    # Named apart from the verdict variable below: shadowing `state` here would replace the launch verdict with a
    # step-state string, and the notice would then read as a run that produced no verdict at all. This is the
    # second time this file has been bitten by a reused name, and the comment is the cheap insurance.
    step_state_text = str(raw.get("step_state", "") or "").strip()
    if step_state_text:
        # The step's own account of how far its tail got, read out of the record rather than out of a notice the
        # job's 30-annotation channel may drop.
        detail = detail + f"; the step's own state: {step_state_text[:400]}"
    step_check_text = str(raw.get("step_self_check", "") or "").strip()
    if step_check_text and not step_check_text.startswith("the record parses"):
        # Only the defect half is echoed: the passing sentence is what `verified` already says, and the channel is
        # not a place to repeat oneself.
        detail = detail + f"; the step audited itself as: {step_check_text[:400]}"
    step_tail_text = str(raw.get("step_tail_error", "") or "").strip()
    if step_tail_text:
        detail = detail + f"; the step's tail threw {step_tail_text[:400]}"
    if "incomplete" in audit:
        # Appended to the sentence the recorder prints, because a field nobody reads is a field nobody
        # acts on, and run `46240557562` showed the step's own notices can be lost: this one arrives.
        detail = detail + "; record audit " + audit
    if bool(raw.get("window_shown")):
        raise SystemExit(
            "refusing a launch record that claims a window was shown: a CI runner has no "
            "interactive desktop, and a claim about the window needs a human observation "
            "recorded in docs/engineering/WINDOWS_VALIDATION.md, not a green step"
        )
    out = {
        "state": state,
        "detail": detail,
        # Kept apart from the verdict on purpose: `process_created` is what the OS reported and
        # `initialized` is what the application reported. A crash inside the WinUI bootstrap is
        # exactly the case where the first is true and the second is false, and collapsing them
        # would let a step say "launch failed" when the finding is "launch succeeded, init died".
        "process_created": bool(raw.get("process_created",
                                        raw.get("process_id") or exit_code is not None)),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "arguments": raw.get("arguments", []),
        "exe": raw.get("exe", ""),
        "bytes": raw.get("bytes"),
        "sha256": raw.get("sha256", ""),
        "log": raw.get("log", ""),
        "marker": marker,
        "marker_log": marker_log,
        "log_elsewhere": elsewhere,
        "cpu_at_deadline": cpu,
        "record_audit": audit,
        "initialized": initialized,
        "window_shown": False,
        # True only when the dialog's own text asks to install something: a derived claim, never a guess, and
        # it stays false on a record that predates instrument G.
        "install_prompt": bool(body_status) and "do you want to install" in str(raw.get("dialog_body_texts", "")).lower(),
        "not_proven": [
            "that any window appeared, was focusable, or could be closed by a user",
            "that a guest of any kind ran: the self-check calls read-only members only",
            "that the runtime is present on a machine without the Windows App SDK installed",
        ],
    }
    return out


def build(args: argparse.Namespace) -> dict:
    tests, error = parse_trx(Path(args.trx)) if args.trx else (
        {"executed": 0, "passed": 0, "failed": 0, "skipped": 0}, "no --trx was given")
    diagnostics, log_found = read_buildlog(args.buildlog)
    status, why = decide(tests, error, args.status)
    errors = [d for d in diagnostics if re.match(r"^[A-Za-z]+\d+$", d["id"] or "")]
    if errors and status == "passed":
        # The rule this line exists to enforce: a subsystem record may not be `passed` when the build
        # it describes printed errors. Run `46207792409` is the case — `Build PC5.exe` was red with nine
        # `CS0227`, while `Test the core on Windows` stayed green at 54 of 54 in the same job, so a
        # recorder reading only the TRX filed a passing dimension over a failed build. The tests are
        # still reported truthfully, in `status_reason`; the verdict moves, because "the app dimension
        # passed" is a claim about the application and not only about its unit tests.
        status = "failed"
        why = (f"the build printed {len(errors)} error diagnostic(s), first "
               f"{errors[0]['id']} in {errors[0]['file'] or 'no file named'}; "
               f"the test result stands separately: {why}")
    record = {
        "schema": SCHEMA,
        "subsystem": args.subsystem,
        "status": status,
        "status_reason": why,
        "repository": os.environ.get("GITHUB_REPOSITORY", "SpicyBadran/PC5"),
        "commit": args.commit or os.environ.get("GITHUB_SHA", ""),
        "workflow": args.workflow or os.environ.get("GITHUB_WORKFLOW", ""),
        "run": args.run or os.environ.get("GITHUB_RUN_ID", ""),
        "attempt": args.attempt or os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runner": args.runner or os.environ.get("RUNNER_OS", "unknown"),
        "tests": tests,
        "artifacts": sorted(a for a in args.artifact or []),
        "limitations": [
            # The dimension's ceiling is a rung on the project's evidence ladder, not a property of this step's
            # verdict: a verified headless launch earns a sentence in the launch record, never a new rung here.
            MAXIMUM_CLAIM,
            "a green app dimension says nothing about the legacy kernel/image, the research "
            "record, or release readiness; those are separate records by design",
        ],
        "milestones": sorted(set(args.milestone or [])),
        # Its own block, deliberately: `status` above stays the *test* verdict, because proving the
        # process starts and composes its services does not buy a ceiling above E1. What it buys is
        # the ability to say which half of "it runs" was measured. The key is always present, so a
        # consumer never has to infer a verdict from an absent field; "not_measured" reads as such.
        # Verbatim compiler output, so a build verdict always carries the sentence behind it. A
        # `::error::` annotation can be re-anchored onto the wrong file by the runner; a quoted log
        # line inside the record cannot, because the file and the line number travel in the text.
        # `build_log_found` distinguishes "green build, log unreadable" from "green build, no errors",
        # so the absence above can be seen without being mistaken for a defect or a pass.
        "build_log_found": log_found,
        "build_diagnostics": diagnostics,
        "launch": read_launch(args.launch),
        "recorded_by": "tools/app_evidence.py",
    }
    if args.dimensions:
        # The other three columns, echoed only as far as their own records say. Absent stays
        # absent: the app job may not fill in another subsystem's status.
        record["other_dimensions_read_only"] = {
            name: (json.loads(Path(spec).read_text(encoding="utf-8"))["status"]
                   if spec and Path(spec).exists() else "not_run")
            for name, spec in (pair.split("=", 1) for pair in args.dimensions)
        }
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trx", default="", help="path to the dotnet test .trx result file")
    parser.add_argument("--out", default="-", help="where to write the record; '-' is stdout")
    parser.add_argument("--subsystem", default="app", help="which dimension this record speaks for")
    parser.add_argument("--status", default="", help=f"override, one of {', '.join(STATUSES)}; still checked")
    parser.add_argument("--commit", default="")
    parser.add_argument("--run", default="")
    parser.add_argument("--attempt", default="")
    parser.add_argument("--workflow", default="")
    parser.add_argument("--runner", default="")
    parser.add_argument("--artifact", action="append", default=[], help="repeatable artifact reference")
    parser.add_argument("--milestone", action="append", default=[], help="repeatable milestone id")
    parser.add_argument("--dimensions", action="append", default=[],
                        help="read-only echoes like legacy-kernel=path.json; absent files read not_run")
    parser.add_argument("--buildlog", default="",
                        help="the tee'd MSBuild log; its error lines are quoted verbatim into the record")
    parser.add_argument("--name-failures", dest="name_failures", default="",
                        help="read the TRX at this path and print each Failed case's name as a notice; "
                             "never changes a verdict (exits 0 even when the file cannot be read)")
    parser.add_argument("--limit", type=int, default=10, help="how many failed cases --name-failures prints")
    parser.add_argument("--launch", default="",
                        help="JSON written by the CI launch step (exit code, marker line, log path); "
                             "read-only, and refused if it claims a window was shown")
    args = parser.parse_args(argv)

    if args.name_failures:
        # A separate mode, not a field of the record: the record's verdict must stay exactly what the tests
        # earned, and this exists only to put names where an annotation channel lost them. Exit code is 0 in
        # every branch, including the unreadable ones, because a step that reports a red cannot add a second.
        entries, error = failed_tests(Path(args.name_failures))
        for line in format_failures(entries, error, limit=args.limit):
            print(line)
        return 0

    record = build(args)
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        destination = Path(args.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        print(f"{record['subsystem']}: {record['status']} ({record['status_reason']}) -> {destination}")
    return 0 if record["status"] != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
