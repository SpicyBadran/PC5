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
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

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
      code of 0 with no marker is the process exiting, not the composition succeeding.
    """
    # Every branch returns the same keys. That is the point of the fixed shape below: a reader that
    # has to guess whether `initialized` exists will eventually read its absence as consent.
    def skeleton(state: str, detail: str) -> dict:
        return {"state": state, "detail": detail, "exit_code": None, "timed_out": False,
                "process_created": False, "initialized": False, "window_shown": False,
                "arguments": [], "exe": "", "bytes": None, "sha256": "", "log": "", "marker": ""}

    if not spec:
        # No file named, so nothing was measured — which is a state, not an absence.
        return skeleton("not_measured",
                       "this record was filed without --launch, so no process was started by it")
    path = Path(spec)
    if not path.is_file():
        return skeleton("not_run", f"the launch step named {spec} and no such file exists, so the "
                                  "step that should have started PC5.exe never wrote a result")
    raw = json.loads(path.read_text(encoding="utf-8"))
    exit_code = raw.get("exit_code")
    marker = str(raw.get("marker", ""))
    timed_out = bool(raw.get("timed_out"))
    initialized = "ok" in marker and not timed_out
    if timed_out or exit_code is None:
        state = "failed"
        detail = ("the launch step hit its timeout, which is a runner giving up rather than an "
                  "application answering")
    elif exit_code == 0 and initialized:
        state = "verified"
        detail = f"exit 0 with the application's own marker: {marker}"
    elif exit_code == 0:
        state = "failed"
        detail = "exit 0 without the marker line, so the process left without reporting a verdict"
    else:
        state = "failed"
        detail = f"exit {exit_code}: {marker or 'no marker line in the log'}"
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
        "initialized": initialized,
        "window_shown": False,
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
    status, why = decide(tests, error, args.status)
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
            MAXIMUM_CLAIM,
            "a green app dimension says nothing about the legacy kernel/image, the research "
            "record, or release readiness; those are separate records by design",
        ],
        "milestones": sorted(set(args.milestone or [])),
        # Its own block, deliberately: `status` above stays the *test* verdict, because proving the
        # process starts and composes its services does not buy a ceiling above E1. What it buys is
        # the ability to say which half of "it runs" was measured. The key is always present, so a
        # consumer never has to infer a verdict from an absent field; "not_measured" reads as such.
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
    parser.add_argument("--launch", default="",
                        help="JSON written by the CI launch step (exit code, marker line, log path); "
                             "read-only, and refused if it claims a window was shown")
    args = parser.parse_args(argv)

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
