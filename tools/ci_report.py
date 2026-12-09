#!/usr/bin/env python3
"""Quote a failed CI gate's own text, where a restricted caller can read it.

GitHub Actions keeps raw job logs and uploaded artifacts on hosts outside this
repository's control (``results-receiver.actions.githubusercontent.com`` and a
blob store), and a sandboxed environment may be able to reach neither.  What *is*
reachable, with only a repository token, is the Checks API:

    GET /repos/{owner}/{repo}/check-runs/{job_id}/annotations

so a job that ends in failure runs this script, and this script re-reads the logs
the gates already wrote and repeats them as annotations and in the job summary.
It writes no log of its own and reads nothing a gate did not already produce.

Two properties are load-bearing, and ``tests/test_ci_report.py`` pins both:

* **It always exits 0.**  A step whose job is to describe a failure must not become
  a second failure; the first version of this step did exactly that, with a ``grep``
  that matched nothing under ``pipefail``, and the run then reported two red steps
  while the real verdict stayed unread.
* **It quotes the failure block, not the tally line.**  ``FAILED (failures=1)`` says
  a test broke; the block says which one and why.  A one-line annotation carried a
  test name across the wall and none of the reason.
"""

import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import host_tally  # noqa: E402  sibling: the one reader of a suite's tally pair

SUMMARY_LIMIT = 4000
ANNOTATION_LIMIT = 5000
MAX_BLOCKS_PER_LOG = 2

#: How a block's lines are joined inside a workflow command.  ``\r`` is the documented
#: line break for annotation bodies and keeps the traceback's shape -- and GitHub renders
#: only its *first* line in the annotation list, which is how a whole failure block got
#: reduced to the one line naming the test.  A space loses the shape and keeps the reason,
#: so the reason wins, and the exact text stays in the job's log either way.
SEPARATOR = " "

#: The unittest failure block: from its ``FAIL:``/``ERROR:`` heading to the next
#: separator or tally line.  ``re.M`` makes ``^`` a line start; ``re.S`` lets the
#: body cross lines.  Both are needed: without the first, no block is ever found,
#: and without the second, only its heading is.
BLOCK_RE = re.compile(
    r"^(?:FAIL|ERROR): .*?(?=^(?:Ran [0-9]+ tests|OK(?: |$)|FAILED |=====))",
    re.M | re.S)
#: The tally lines a suite ends with.  Reported alongside a block, and on its own
#: when a gate died before unittest could print anything (exit 2, a `KeyboardInterrupt`).
TALLY_RE = re.compile(r"^(?:Ran [0-9]+ tests in .*|FAILED .*|OK(?: \(.*\))?)$", re.M)
#: Lines a `make` failure leaves behind, which carry no unittest structure at all.
MARK_PREFIXES = ("make:", "ERROR:", "Traceback", "[FAIL]", "NOT TESTED", "::error::")

#: A Python traceback's *exception* line -- the terminating `SomeError: message`.  It is
#: neither indented (so it is not a frame) nor `FAIL:`/`ERROR:`-prefixed (so `BLOCK_RE`
#: misses it) nor in `MARK_PREFIXES` (so the marker scan dropped it too).  That is the
#: single line holding the cause, and it was the one line lost: the ovmf job's traceback
#: reached the annotation as `Traceback (most recent call last): make: ... Error 1`,
#: header and exit status with nothing in between.  Matched by shape -- a dotted
#: identifier, an optional `Exception`/`Error` suffix, an optional `: message` -- not by
#: a closed list of builtins, because a harness may raise its own type.
EXCEPTION_RE = re.compile(
    r"^(?:[A-Za-z_]\w*\.)?[A-Z]\w*"
    r"(?:Error|Exception|Interrupt|Exit|Timeout|NotFound|Found|Warning|Iteration|State)?"
    r"(?:: .*)?$")
#: Lines that open a chained traceback or sit between two; they belong to the report and
#: must not be mistaken for the exception line.
CHAIN_PREFIXES = ("During handling of the above exception",
                  "The above exception was the direct cause",
                  "Traceback (most recent call last)")
#: Lines `unittest` or `make` writes that *look* like `Word: text` but name no exception.
#: `ERROR: test_x (mod.Cls.test_x)` is a block heading, and quoting it as the exception of
#: the traceback under it would be a mislabelling of the log rather than a reading of it.
NON_EXCEPTION_PREFIXES = ("FAIL:", "ERROR:", "Ran ", "OK", "FAILED", "make:", "Traceback")

#: What the machine has.  A failure that cannot be reproduced locally is nearly
#: always an environment difference, and the log should answer that question without
#: a shell on the runner.
#: What each probe answers, in the report's own words. A probe that fails *because a
#: dependency is absent* is a fact about the machine, and the report is the only place a
#: reader will meet it -- so the requirement is named there, and the probe's raw failure
#: text is never pasted in. The `Traceback` CPython prints for an absent module reads
#: exactly like the reporter itself had crashed, which is the one thing this file must
#: never look like (debt D-8: the local suite's `unicorn` dependence used to surface as a
#: confusing reporter failure instead of a named missing dependency).
PROBE_REQUIREMENTS = {
    "python3 -c 'import unicorn; print(unicorn.__version__)'": (
        "the machine-model tests import it; `pip install -r requirements-harness.txt` "
        "installs `unicorn==2.1.4`"),
}

PROBES = (
    "python3 -VV",
    "make --version | head -n 1",
    "gcc --version | head -n 1",
    "ld --version | head -n 1",
    "git --version",
    "git rev-parse --is-shallow-repository",
    "ls /usr/share/OVMF | head -n 6",
    "uname -srm",
    "node --version",
    "python3 -c 'import unicorn; print(unicorn.__version__)'",
)


def gate_logs(root="."):
    """The log files a run may have produced, in a stable order."""
    names = sorted(glob.glob(os.path.join(root, "build", "logs", "*.log")))
    for extra in ("build/verify.log", "build-iso.log"):
        path = os.path.join(root, extra)
        if os.path.exists(path) and path not in names:
            names.append(path)
    return names


def suite_verdict(text):
    """Does *this log's own* suite report a failure? Answered by pairing, not by scanning.

    Both callers used to ask `any(line.startswith("FAILED") for line in tally)`, which is the reader
    `tools/host_tally.py` was written to replace (§127): a log is a transcript, and its `FAILED`/`OK` lines
    arrive from several places. A test that prints the literal `FAILED (failures=1)` at column 0 -- this
    repository has several, including ones about this reporter -- made a green gate look like a failed one,
    and a `FAILED` from an earlier leg made the leg that ran last look failed too. Both false positives put
    an `::error::` on the wrong log, which is worse than annotating nothing: the reviewer is sent to a gate
    that passed while the step that actually died stays unquoted.

    So the question is asked of the pair -- the last `Ran N tests` line and the status line adjacent to it --
    and a log that collected nothing (`Ran 0`) is not a failure either. `extract()` keeps returning the tally
    lines, because a *quoted* line is a quotation and needs no adjudication.
    """
    found = host_tally.tally(text.splitlines())
    return {
        "ran": found["ran"],
        "status": found["status"],
        "failed": found["status"] in ("FAILED", "ERROR"),
        "notes": list(found["notes"]),
    }


def extract(text):
    """(failure blocks, tally lines, marker lines) from one log's text."""
    blocks = BLOCK_RE.findall(text)
    tally = TALLY_RE.findall(text)
    marks = [l for l in text.splitlines() if l.startswith(MARK_PREFIXES)]
    return blocks, tally, marks


GUEST_CRITERION_RE = re.compile(r"^real-guest: \[(?P<state>UNMET|met +)\] (?P<name>[a-z0-9_]+): (?P<detail>.*)$")
GUEST_OUTCOME_RE = re.compile(r"^real-guest: (?P<outcome>E2 not earned;.*|every criterion met.*)$")
GUEST_NOT_TESTED_RE = re.compile(r"^real-guest: .*(?:does not exist|nothing to judge|NOT TESTED).*$")


def guest_verdict(text):
    """(unmet criteria, outcome sentence, nothing-to-judge lines) from a guest-evidence log.

    `tools/real_guest_evidence.py` prints one `real-guest: [UNMET] <criterion>: <evidence>` line per criterion
    it refused to believe, closes with `real-guest: E2 not earned; N of M criteria unmet, first: …`, and exits 3
    with a single "there is nothing to judge" line when no artifact was passed at all. The `real-guest` job
    mirrors that whole block into `build/logs/real-guest.log`, next to the serial text it mirrors there — so the
    refusal is in a log this reporter reads, in the job that failed, and used to be invisible to it.

    It was invisible for a specific reason worth naming: `BLOCK_RE` wants a unittest `FAIL:` block, `TALLY_RE`
    wants `Ran N tests`, and `[UNMET]` is not in `MARK_PREFIXES`. Run `141641674685` therefore annotated
    `No gate log held a verdict (real-guest.log=22302B)` — a reader was told the gate was silent while the
    reason sat in the same file, one `grep` away, which is the failure mode this tool exists to prevent.

    Only a *refusal* is returned. A met criterion is not a failure and a green job does not run this reporter,
    so reporting `every criterion met` as an `::error::` would be exactly the noise the existing rule forbids.
    """
    unmet, lines = [], text.splitlines()
    for line in lines:
        match = GUEST_CRITERION_RE.match(line)
        if match and match.group("state").strip() == "UNMET":
            unmet.append((match.group("name"), match.group("detail").strip()))
    outcome = ""
    for line in lines:
        match = GUEST_OUTCOME_RE.match(line)
        if match:
            outcome = match.group("outcome").strip()
    not_tested = [m.group(0).strip() for m in (GUEST_NOT_TESTED_RE.match(l) for l in lines) if m]
    return unmet, outcome, not_tested


def tracebacks(text):
    """Every `Traceback (most recent call last):` block, as (exception, raising frame).

    Frames are indented, the exception line is not, so the block ends at the first
    non-indented line after the header -- skipping the chain separators CPython prints
    between two linked tracebacks.  The returned pair is what a reviewer needs and what
    a raw log hides behind a wall: the *exception type and message*, plus the `File`,
    line and function the raise came from.  Nothing here re-raises or reinterprets: the
    block is quoted as written, and a malformed or header-only traceback yields an empty
    exception so the caller falls back to the marker scan rather than inventing one.
    """
    lines = text.splitlines()
    out = []
    i, n = 0, len(lines)
    while i < n:
        if not lines[i].lstrip().startswith(CHAIN_PREFIXES[-1]):
            i += 1
            continue
        # (File line, the statement printed under it), outermost first.  The site quoted
        # is the *deepest frame in the project's own files*: the outermost is usually just
        # `sys.exit(main())`, and the innermost is usually CPython raising on a library's
        # behalf -- neither is where the bug is.
        frames, j = [], i + 1
        exception = ""
        while j < n:
            line = lines[j]
            if not line.strip():
                j += 1
                continue
            if line[:1] in (" ", "\t"):
                stripped = line.strip()
                if stripped.startswith('File "'):
                    frames.append([stripped, ""])
                elif frames and not frames[-1][1]:
                    frames[-1][1] = stripped      # the raising statement itself
                j += 1
                continue
            if line.startswith(CHAIN_PREFIXES):
                # a chained traceback: keep scanning -- the *last* exception is the live one
                j += 1
                continue
            candidate = line.strip()
            # Only call it an exception if it *looks* like one.  A log truncated by a
            # signal ends the traceback at the first `make:` line, and reporting that
            # `make: *** [...] Error 1` as the exception would be an invention.
            looks_like_one = (EXCEPTION_RE.match(candidate)
                              and not candidate.startswith(NON_EXCEPTION_PREFIXES))
            exception = candidate if looks_like_one else ""
            if not exception:
                exception = "(no exception line: log ends after the traceback)"
            j += 1
            break
        site = ""
        if frames:
            here = os.getcwd() + os.sep
            mine = [f for f in frames if f[0].startswith('File "%s' % here)]
            chosen = mine[-1] if mine else frames[0]
            skipped = len(frames) - 1 - frames.index(chosen)
            site = chosen[0] + (": " + chosen[1] if chosen[1] else "")
            if skipped:
                site += " [+%d frame(s) below]" % skipped
        if exception or site:
            out.append((exception, site))
        i = j if j > i else i + 1
    return out


def unquoted_tracebacks(text, blocks=()):
    """The tracebacks in `text` whose exception line no failure block already carries.

    A `FAIL:` block quotes the traceback it printed, exception line included, so repeating
    it would be duplication dressed up as evidence.  What earns an annotation of its own is
    a crash *outside* unittest -- a harness that died with a traceback and no test block --
    which is exactly the shape the firmware job's log had: a `Traceback` header at one end,
    a `make:` exit status at the other, and the cause in neither.
    """
    joined = "\n".join(blocks)
    return [(exc, frame) for exc, frame in tracebacks(text) if exc and exc not in joined]


def traceback_annotation(path, text, found=None):
    """One `::error::` line naming the exception, its site, and the exit status.

    Ordered so the *reason* leads: `SomeError: message` is more load-bearing than the
    `File ... line N` beneath it, which is more load-bearing than the `make: ... Error 1`
    that only says the gate exited non-zero.
    """
    if found is None:
        found = tracebacks(text)
    if not found:
        return ""
    exception, frame = found[-1]
    tail = [l for l in text.splitlines() if l.startswith("make:")]
    bits = [exception or "(traceback with no exception line)",
            "raised at " + frame if frame else "(no frame)",
            tail[-1] if tail else "(no `make:` status line)"]
    return ("::error title=%s::%s" % (os.path.basename(path), " | ".join(bits)[:ANNOTATION_LIMIT]))



def annotations_for(path, text):
    """`::error::` workflow commands quoting this log's failure blocks.

    A workflow command is one line, so a block's newlines are folded with `SEPARATOR`.
    The measured reason is `SEPARATOR = " "` rather than the ``\\r`` the docs suggest for
    annotation bodies: GitHub lists only the first line of a message containing real line
    breaks, so a folded-with-``\\r`` block arrived here as nothing but `FAIL: test_name`,
    and the assertion underneath it was unreachable from any endpoint.
    """
    blocks, tally, marks = extract(text)
    unmet, outcome, not_tested = guest_verdict(text)
    # A `FAILED (...)` verdict *is* a verdict: a gate whose own output ended there, with
    # no block and no marker line, still earns an annotation.  A bare `OK` does not, and
    # neither does a `FAILED` line that this leg's `Ran` line never claimed (see `suite_verdict`).
    failed = suite_verdict(text)["failed"]
    tb = traceback_annotation(path, text, unquoted_tracebacks(text, blocks))
    # A traceback means the harness itself crashed rather than returning a verdict.  Its
    # exception line is the cause, so it leads -- and it is emitted *in addition to* the
    # block and marker output below, never instead of it, so nothing already reported is
    # concealed by the new line.
    if not blocks and not marks and not failed and (unmet or not_tested):
        # The EXP-BG case: no unittest block, because the thing that refused is the evidence
        # tool and not the test runner.  Quote its refusals in its own words — the criterion
        # names and the sentence it gave for each — rather than falling through to the
        # "no gate log held a verdict" note, which is what this reporter says when a log
        # genuinely is empty and is a lie about a log that is full.
        bits = [tb] if tb else []
        for name, detail in unmet[:MAX_BLOCKS_PER_LOG]:
            bits.append("::error title=%s::real-guest criterion `%s` unmet: %s"
                        % (os.path.basename(path), name, detail[:ANNOTATION_LIMIT]))
        if not unmet and not_tested:
            bits.append("::error title=%s::%s"
                        % (os.path.basename(path), not_tested[0][:ANNOTATION_LIMIT]))
        if outcome:
            bits.append("::error title=%s::%s" % (os.path.basename(path), outcome[:ANNOTATION_LIMIT]))
        return bits
    if not blocks and not marks and not failed:
        # A green gate's tally is not a failure.  This step runs after a *failed job*, and
        # the failing thing is usually a step that writes no log at all, so silence here is
        # the signal; the fallback in `main` says so in words.  Reporting `Ran N tests / OK`
        # as an `::error::` would point a reviewer at whichever gate happened to be loudest.
        # A crash annotation is not that silence: it is the only verdict such a log
        # holds, and `report_for` still returns "" for a gate that passed.
        return [tb] if tb else []
    if not blocks:
        blocks = [l for l in tally if l.startswith("FAILED")]
    out = [tb] if tb else []
    for chunk in (blocks[:MAX_BLOCKS_PER_LOG] or ["\n".join(marks)[-1500:]]):
        body = chunk.strip("\n")
        if not body:
            continue
        flat = SEPARATOR.join(l.strip() for l in body.splitlines() if l.strip())
        out.append("::error title=%s::%s"
                   % (os.path.basename(path), flat[:ANNOTATION_LIMIT]))
    return out


def report_for(path, text):
    """The markdown block this log contributes to the job summary."""
    blocks, tally, marks = extract(text)
    # The same rule as `annotations_for`, from the same function: only a verdict that something went
    # wrong is a "failed gate".  A green gate's tally appearing in a failure report is noise that
    # reads like evidence, which is the one thing this step must not produce.
    failed = suite_verdict(text)["failed"]
    found = unquoted_tracebacks(text, blocks)
    unmet, outcome, not_tested = guest_verdict(text)
    if (unmet or not_tested) and not blocks and not marks and not failed:
        # Its own section, because it is not a gate that ran tests: the block is the decider's
        # criterion list, which a reader has to be able to tell from a unittest failure block.
        body = "\n".join([f"[UNMET] {name}: {detail}" for name, detail in unmet] or not_tested)
        if outcome:
            body += "\n" + outcome
        return "### refused to believe: %s\n```\n%s\n```\n%s" % (path, body[:SUMMARY_LIMIT], outcome)
    if not (blocks or marks or failed or found):
        return ""
    body = "\n".join(blocks)[:SUMMARY_LIMIT] or "\n".join(marks)[-2000:] or "(no failure block)"
    if found:
        # Spell the crash out in the summary too: the annotation is one folded line, and
        # this is where the raising frame can keep its own line.
        head = "\n".join("  %s%s" % (exc or "(no exception line)",
                                     " [raised at %s]" % frame if frame else "")
                         for exc, frame in found)
        body = "Traceback(s):\n%s\n\n%s" % (head, body)
    return "### failed gate: %s\n```\n%s\n```\n%s" % (path, body, "\n".join(tally[-6:]))


def triage_text():
    """The per-file triage's JSON, if the job ran one *before* this step.

    On today's wiring it has not: `tools/ci_triage.py` is the step *after* this one, so
    `build/logs/triage.json` does not exist yet and this returns "".  That is not a gap in
    the evidence -- the triage prints its own `::notice`/`::error` workflow commands, which
    GitHub turns into annotations directly, which is how a restricted caller reads its
    verdict.  This glob is the alternative path: if the two steps are ever swapped so the
    triage runs first, its structured JSON is quoted into the summary here rather than
    living only in an artifact nobody can download.  Kept because the ordering is the kind
    of thing a later edit changes, and the docstring says which way is which.
    """
    out = []
    for path in sorted(glob.glob("build/logs/*.json")):
        try:
            with open(path, "rb") as handle:
                raw = handle.read().decode("utf-8", "replace")
        except OSError:
            continue
        if "results" not in raw and "nonzero" not in raw:
            continue
        picks = [l.strip() for l in raw.splitlines()
                 if re.search(r'"(?:outcome|nonzero|note|stopped_at|file|returncode)"', l)]
        out.append("### " + path + "\n```\n" + "\n".join(picks[:40])[:3000] + "\n```")
    return "\n".join(out)


def environment_lines():
    lines = []
    for cmd in PROBES:
        stream = os.popen("{ " + cmd + " ; } 2>&1 | head -n 3")
        try:
            text = stream.read().strip()
        except OSError:
            text = ""
        finally:
            stream.close()
        flat = text.replace("\n", " | ")[:200] if text else ""
        if "Traceback" in flat:
            # The probe died in the interpreter, which says nothing the reader can act on
            # beyond "not available here"; quote the exception's last line instead of the
            # whole block, and never the word that makes this report look like a crash.
            tail = [row for row in flat.split(" | ") if row.strip()]
            flat = "not available (" + (tail[-1][:80] if tail else "the probe produced no verdict") + ")"
        required = PROBE_REQUIREMENTS.get(cmd)
        if not flat or flat == "MISSING":
            flat = "MISSING" + (f" -- {required}" if required else "")
        elif required and flat.startswith("not available"):
            flat += f"; {required}"
        lines.append("- `%s`: %s" % (cmd, flat))
    return lines


def main(argv=None):
    """Print annotations, append the summary, and always return 0."""
    logs = gate_logs()
    parts = []
    for path in logs:
        try:
            with open(path, "rb") as handle:
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            continue
        for line in annotations_for(path, text):
            print(line)
        block = report_for(path, text)
        if block:
            parts.append(block)
    if not parts:
        # Say what was looked at and how big it was: an absent log and a log truncated
        # mid-write by a signal look identical from the annotation list, and "exit 139"
        # only makes sense next to "host.log exists and is 41 bytes".  The interpreter
        # travels with it for the same reason -- a failure that exists only on the runner
        # is nearly always a version difference, and the summary should not have to wait
        # for someone to think to ask.
        seen = []
        for path in gate_logs():
            try:
                seen.append("%s=%dB" % (os.path.basename(path), os.path.getsize(path)))
            except OSError:
                seen.append("%s=unreadable" % os.path.basename(path))
        note = ("No gate log held a verdict (%s). The failure came from a step that writes "
                "no log, died before flushing one, or ran before the first recorded gate. "
                "Interpreter: %s %s."
                % (", ".join(seen) if seen else "none found",
                   sys.implementation.name, " ".join(sys.version.split()[:1])))
        parts.append("### failed job\n\n" + note)
        print("::error title=no gate log::" + note[:ANNOTATION_LIMIT])
    triage = triage_text()
    if triage:
        parts.append(triage)
        for line in triage.splitlines():
            if "outcome" in line or "SIGSEGV" in line.upper():
                print("::notice title=per-file triage::" + line.strip()[:1500])
    parts.append("### runner environment\n" + "\n".join(environment_lines()))
    out = "\n".join(parts)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("\n" + out + "\n")
        except OSError:
            pass
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
