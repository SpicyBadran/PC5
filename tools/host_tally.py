#!/usr/bin/env python3
"""Read a host-suite log and print *the suite's own verdict*, as a tally pair.

Why this file exists is a measurement, recorded in docs/TEST_RESULTS.md section 127.  The
`Host tool tests` step of `build.yml` used to report its tally with `tail -n 3 build/logs/host.log`,
which is not a reader of anything: it prints whatever happens to sit at the end of the log.  Run
against this repository's real suite in this sandbox, those three lines were

    sha256   6dc87bf3ac7649b799be35cdd8b3a0bdae66a0447c69c286e01df5c87c589859
    refusing to overwrite /dev/sda2: /dev/sda2 is a partition of the disk carrying '/'
    nothing was written

which is the closing output of the destructive-scope guard -- a test that *prints* after the
summary has already been flushed, because `unittest` writes its summary to stderr while a test's
own `print` goes to stdout and the two streams interleave by buffering, not by program order.  So
the workflow filed the guard's message as its "Host suite" notice, and the number it was supposed
to report was not among the lines.

Pairing is the whole job here.  `python3 -m unittest` ends with a `Ran N test(s)` line and the
status line *immediately after it* (`OK`, `OK (skipped=13)`, `FAILED (failures=2)`, or
`FAILED (failures=1, errors=3)`); a log can hold many `OK` lines and many `Ran N` lines from
earlier legs, and reading them independently is how a green `OK (skipped=13)` came to be quoted
beside a total that was never the same run.  This tool takes the last `Ran N` line and the first
status line after it, and it says so when there is no pair -- a missing tally is a fact about the
log, and an invented one is a lie about the suite.

Exit status is 0 whatever it finds, including when the log holds no summary at all: a reporter
that can fail is a reporter that will be wrapped in `|| true`, and then nothing it says can be
trusted to have run.  The suite's own status is re-raised by the step, not here.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

#: `Ran 1814 tests in 465.809s` -- and `Ran 1 test in 0.001s`, and `Ran 0 tests in 0.000s`.
RAN_RE = re.compile(r"^Ran (\d+) tests?(?: in ([\d.]+)s)?\s*$")
#: The status line `unittest` prints directly after a `Ran` line.
STATUS_RE = re.compile(r"^(OK|FAILED|ERROR|EXPECTED FAILURES|UNEXPECTED SUCCESSES)"
                       r"(?: \(([^)]*)\))?\s*$")
#: A class-level skip prints `Ran 0 tests in 0.000s` (section 121): a real line, and not a pass.
EMPTY_TOTAL_NOTE = ("`Ran 0 tests`: nothing was collected, so this tally is a statement about the "
                    "loader, not about a suite that passed")
NO_PAIR_NOTE = ("no `Ran N` summary line in this log: the suite died before printing one, or the "
                "log holds only part of the run")
NO_STATUS_NOTE = ("a `Ran N` line with no status line after it: the run was cut between the count "
                  "and the verdict, so the count is real and the verdict is not recorded")


def _status_after(lines: list[str], index: int):
    """The status line belonging to the `Ran` line at `index`, or None.

    `unittest` prints a blank line between the count and the verdict, so one blank is allowed and
    nothing else is: the first line after the count that is neither blank nor a status ends the
    pair. This is atomic on purpose. Taking the last `Ran` line and the last status line
    *independently* is what the workflow's `grep -E "^(Ran |OK|FAILED)"` did, and it can only be
    right when the log holds exactly one leg — a test that prints `OK` after the summary (several do)
    becomes the suite's verdict, and a two-leg log pairs one leg's count with the other's conclusion.
    """
    for follow in (index + 1, index + 2):
        if follow >= len(lines):
            return None
        text = lines[follow].strip()
        if not text:
            continue
        match = STATUS_RE.match(text)
        return (match, follow + 1) if match else None
    return None


def tally(lines: list[str]) -> dict:
    """The suite's own tally pair, read out of the log's lines.

    The last `Ran` line is the one that describes this run, and it is the only one consulted: a log
    can hold a completed leg and a truncated one, and quietly falling back to the leg that finished
    would publish a number that is not this run's. When the last count carries no verdict, that is
    reported as a gap instead of being repaired from elsewhere.
    """
    out = {"ran": None, "seconds": None, "status": None, "details": None,
           "notes": [], "ran_at": None, "status_at": None}
    for index in range(len(lines) - 1, -1, -1):
        match = RAN_RE.match(lines[index].strip())
        if not match:
            continue
        out["ran"] = int(match.group(1))
        out["seconds"] = match.group(2)
        out["ran_at"] = index + 1
        status = _status_after(lines, index)
        if status is not None:
            found, at = status
            out["status"], out["details"], out["status_at"] = found.group(1), found.group(2), at
            if out["ran"] == 0:
                out["notes"].append(EMPTY_TOTAL_NOTE)
        else:
            out["notes"].append(NO_STATUS_NOTE)
        return out
    out["notes"].append(NO_PAIR_NOTE)
    return out


def lines_of(out: dict) -> list[str]:
    """The lines to publish: the pair, then any caveat. Never an empty list."""
    if out["ran"] is None:
        return [out["notes"][0]] if out["notes"] else [NO_PAIR_NOTE]
    text = f"Ran {out['ran']} tests" + (f" in {out['seconds']}s" if out["seconds"] else "")
    if out["status"] is None:
        return [text] + out["notes"]
    status = out["status"] + (f" ({out['details']})" if out["details"] else "")
    return [f"{text} / {status}"] + out["notes"]


#: The join `lines_of` publishes with.  A reader of an annotation has to undo it, and the only
#: place that can be sure of the shape is the module that makes the shape.
PUBLISHED_JOIN = " / "


def published_pair(text: str) -> list[str]:
    """Undo `lines_of`: a published annotation back into the log lines it was built from.

    `RAN_RE` anchors at both ends, so the joined one-liner the workflow publishes --
    `Ran 1853 tests in 508.048s / OK (skipped=13)` -- is not a `Ran` line and not a status line; it is
    a third thing. `tools/progress_record.py` reads annotations rather than the log because the log is
    not reachable from a reader's shell, and reading the joined line with `startswith("OK")` lost the
    verdict: the filed record said `ran: 1853` and nothing else, and the published dashboard printed
    `1853 host tests ?` while the truth was in the same annotation. So the join is undone here, beside
    the code that makes it, and the pair is handed back to `tally`, which stays the only parser.

    Caveat notes are separate published lines, so they come back as separate entries and `tally`
    ignores them exactly as it ignores them in a log.
    """
    out: list[str] = []
    for line in (text or "").splitlines():
        for part in line.strip().split(PUBLISHED_JOIN):
            if part.strip():
                out.append(part.strip())
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", required=True, type=Path,
                        help="the log to read, usually build/logs/host.log")
    parser.add_argument("--summary", type=Path, default=None,
                        help="also append the same lines as markdown bullets to this file, which "
                             "is what `$GITHUB_STEP_SUMMARY` is; appended, because the workflow "
                             "writes the skip-reason census underneath them")
    parser.add_argument("--github", action="store_true",
                        help="prefix each line with `::notice`, or `::warning` when the pair is "
                             "missing, so the workflow can pipe this straight into its output")
    args = parser.parse_args(argv)

    try:
        raw = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as error:
        raw, missing = [], f"the log could not be read: {error.__class__.__name__}"
        out = {"notes": [missing], "ran": None, "status": None}
    else:
        out = tally(raw)

    incomplete = out["ran"] is None or out["status"] is None
    if args.summary is not None:
        # Appended, and never replaced: the block the workflow writes below these lines is the skip
        # census, and a reporter that truncates the file it was handed is a reporter that can
        # delete a job summary written by an earlier step.
        try:
            fresh = not args.summary.exists() or args.summary.stat().st_size == 0
            with args.summary.open("a", encoding="utf-8") as handle:
                # The heading is written when this block is the first thing in the file, and not
                # written when the workflow has already opened a section -- a reporter that repeats
                # a heading every time it is called turns a job summary into a stack of identical ones.
                if fresh:
                    handle.write("### Host suite\n\n")
                for line in lines_of(out):
                    handle.write(f"- {line}\n")
        except OSError as error:
            print(f"::warning title=Host suite::the summary file could not be written: "
                  f"{error.__class__.__name__}")
    for line in lines_of(out):
        if args.github:
            level = "warning" if incomplete else "notice"
            print(f"::{level} title=Host suite::{line}")
        else:
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
