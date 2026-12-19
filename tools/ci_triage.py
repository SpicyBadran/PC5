"""Per-file triage of the host test suite, for use from CI.

`python3 -m unittest discover` reports nothing when the interpreter *dies*: a
segmentation fault ends the run at the shell (`Process completed with exit code 139`),
the log stops mid-line, and there is no `FAIL:` block to quote because no test failed.
The pipeline hit exactly that on its third run, and the only way to name the offending
module is to run the files one at a time and report the first death.

This is a diagnostic, never a gate:

* it runs the same modules `discover` runs, in its own subprocess per file, and writes
  only the file named by `--json-out`;
* each non-zero outcome is announced as one workflow command per line, so a restricted
  caller can read the result without the run page (see `ci/README.md`, "Reading a failed
  run": logs and artifacts live on hosts a sandbox may not reach, annotations do not);
* it always exits 0, including when a file segfaults. The pipeline's verdict belongs to
  the real suite; a step that could fail the job would let the observer change what is
  observed, which is the trap this whole file exists to avoid.

Usage:

    python3 tools/ci_triage.py [--root tests] [--python python3] [--json-out FILE]
                          [--budget SECONDS] [--only SUBSTRINGS] [--safe-subset]
"""

import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safe_test_runner

#: A module gets its own interpreter, so a crash costs one file and not the run.  The
#: slowest legitimate file in this suite (the emulator-backed ones) is a few minutes.
TIMEOUT_SECONDS = 900
#: Start-to-finish budget for the triage itself, so it cannot outrun the job it serves.
TIME_BUDGET_SECONDS = 780
#: Annotate at most this many broken files: enough to see a pattern, few enough that the
#: annotation list stays readable.
MAX_ANNOUNCE = 40

EXIT_NAMES = {
    -4: "SIGILL",
    -6: "SIGABRT",
    -9: "SIGKILL (out of memory, or killed by the runner)",
    -11: "SIGSEGV",
    132: "SIGILL (128+4)",
    134: "SIGABRT (128+6)",
    137: "SIGKILL (128+9)",
    139: "SIGSEGV (128+11)",
    124: "timeout: the file ran past its deadline",
    127: "the interpreter could not be started at all",
}


def test_files(root, only="", safe_subset=False):
    """The modules `unittest discover -p 'test_*.py'` would load, in the same order.

    `only` is a comma-separated list of substrings and a *narrowing* filter: a module is
    kept when its file name contains any of them.  It exists because the firmware job and
    the host job do not have the same dependencies -- the job that boots OVMF installs no
    virtualenv, so every unicorn-based module fails there for want of an import the build
    job provides.  Walking every file in the firmware job (47 then, 57 now) reported "6 did not return 0",
    and six was the wrong story: those were the unicorn-gated modules, not defects -- the same
    dependency that makes a hosted `Ran` total larger than a sandbox one (docs/TEST_RESULTS.md).
    and a reviewer could not tell those six from a real defect.  `--only ovmf` keeps that
    job to the modules that could have gone wrong *there*.

    With ``safe_subset=True``, protected modules are removed before the walk and each
    remaining file is run through ``tools/safe_test_runner.py``, which also excludes the
    exact protected-path cases. A value that matches nothing selects nothing and says so
    in the note; it never falls back to the full set, because a wrong selection that reads
    like a complete one is worse than an obviously empty report.
    """
    try:
        names = os.listdir(root)
    except OSError:
        return []
    found = sorted(n for n in names if re.fullmatch(r"test_.*\.py", n))
    if safe_subset:
        found = [name for name in found if name not in safe_test_runner.EXCLUDED]
    picks = [p.strip() for p in (only or "").split(",") if p.strip()]
    if not picks:
        return found
    return [n for n in found if any(p in n for p in picks)]


def safe_not_run():
    """The protected modules and exact cases omitted from fail-time safe triage."""
    items = [{"test": "tests/" + name, "reason": reason}
             for name, reason in sorted(safe_test_runner.EXCLUDED.items())]
    for module, cases in sorted(safe_test_runner.EXCLUDED_CASES.items()):
        items.extend({"test": "tests/" + module + "::" + case, "reason": reason}
                     for case, reason in sorted(cases.items()))
    return items


def outcome_name(rc):
    if rc == 0:
        return "passed"
    if rc in EXIT_NAMES:
        return EXIT_NAMES[rc]
    if rc < 0:
        return "killed by signal %d" % -rc
    return "exit %d" % rc


def last_lines(text, count=3):
    return [l for l in text.splitlines() if l.strip()][-count:]


def run_file(python, cwd, module, timeout, safe_subset=False):
    """(returncode, output tail) for one test module, in a fresh interpreter."""
    if safe_subset:
        # Delegate filtering to the same policy runner as the primary gate. This
        # removes protected modules and exact protected-path cases before execution.
        filename = module.rsplit(".", 1)[-1] + ".py"
        command = [python, os.path.join(cwd, "tools", "safe_test_runner.py"),
                   "--modules", filename, "--quiet"]
        environment = os.environ.copy()
        environment["GIT_LFS_SKIP_SMUDGE"] = "1"
        environment["GIT_NO_LAZY_FETCH"] = "1"
    else:
        command = [python, "-m", "unittest", "-v", module]
        environment = os.environ.copy()
    try:
        done = subprocess.run(command, cwd=cwd, env=environment,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        return 124, partial
    except OSError as exc:
        return 127, "%s: %s" % (type(exc).__name__, exc)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


#: The flags this helper accepts, as a name so a test can check a workflow's arguments
#: against the parser instead of against a copy of it.  An unrecognised flag used to be
#: dropped with a stderr line -- which is invisible from the annotations endpoint, and is
#: how `--only ovmf` silently did nothing for one whole commit.
FLAGS = frozenset(("--root", "--json-out", "--python", "--budget", "--only",
                    "--safe-subset"))


def parse(argv):
    opts = {"root": "tests", "json_out": "", "python": sys.executable or "python3",
            "budget": TIME_BUDGET_SECONDS, "only": "", "safe_subset": False}
    i = 0
    while i < len(argv):
        key = argv[i]
        if key in ("-h", "--help"):
            print(__doc__)
            return None, opts
        if key == "--safe-subset":
            opts["safe_subset"] = True
            i += 1
            continue
        if key in FLAGS and i + 1 < len(argv):
            name = key[2:].replace("-", "_")
            value = argv[i + 1]
            if name == "budget":
                try:
                    value = float(value)
                except ValueError:
                    print("ci_triage: --budget wants a number, got %r; keeping the default"
                          % argv[i + 1], file=sys.stderr)
                    value = TIME_BUDGET_SECONDS
            opts[name] = value
            i += 2
            continue
        print("ci_triage: ignoring unknown argument %r" % key, file=sys.stderr)
        i += 1
    return True, opts


def main(argv=None):
    ok, opts = parse(list(sys.argv[1:] if argv is None else argv))
    if ok is None:
        return 0
    root = opts["root"]
    every = test_files(root)
    files = test_files(root, opts["only"], safe_subset=opts["safe_subset"])
    not_run = safe_not_run() if opts["safe_subset"] else []
    for item in not_run:
        print("::notice title=triage::NOT RUN — %s: %s" %
              (item["test"], item["reason"]))
    if not every:
        print("::warning title=triage::no test files under %s; nothing to say" % root)
        return 0
    started = time.time()
    results, announced, stopped_at = [], 0, ""
    for name in files:
        if time.time() - started > float(opts["budget"]):
            stopped_at = name
            break
        rc, text = run_file(opts["python"], os.path.dirname(os.path.abspath(root)) or ".",
                            "tests." + name[:-3], TIMEOUT_SECONDS,
                            safe_subset=opts["safe_subset"])
        results.append({"file": name, "returncode": rc, "outcome": outcome_name(rc),
                        "tail": last_lines(text),
                        "seconds": round(time.time() - started, 1)})
        if rc != 0 and announced < MAX_ANNOUNCE:
            print("::error title=%s::%s | %s"
                  % (name, outcome_name(rc), " / ".join(results[-1]["tail"])[-1200:]))
            announced += 1
    bad = [r for r in results if r["returncode"] != 0]
    note = ("ran %d of %d files in %.0fs; %d did not return 0; interpreter %s"
            % (len(results), len(files), time.time() - started, len(bad), opts["python"]))
    if opts["safe_subset"]:
        modules_not_run = len(safe_test_runner.EXCLUDED)
        cases_not_run = sum(len(cases) for cases in safe_test_runner.EXCLUDED_CASES.values())
        note += "; protected-input policy: %d modules and %d cases NOT RUN" % (
            modules_not_run, cases_not_run)
    if opts["only"]:
        # Say which selector was applied and how many files it saw, so an empty report is
        # never mistaken for an all-clear.
        note += "; --only %r matched %d of %d%s" % (
            opts["only"], len(files), len(every), "" if files else ", so nothing ran")
    if stopped_at:
        note += "; budget exhausted, not reached: " + stopped_at
    print("::notice title=triage::" + note)
    if opts["json_out"]:
        try:
            with open(opts["json_out"], "w", encoding="utf-8") as handle:
                json.dump({"note": note, "files_total": len(files), "only": opts["only"],
                           "safe_subset": opts["safe_subset"], "not_run": not_run,
                           "files_found": len(every), "files_run": len(results),
                           "nonzero": len(bad), "stopped_at": stopped_at,
                           "interpreter": opts["python"],
                           "results": bad}, handle, indent=1)
        except OSError as exc:
            print("::warning title=triage::could not write %s: %s"
                  % (opts["json_out"], exc))
    print(note)
    return 0


if __name__ == "__main__":
    # Belt and braces on the exit-code promise: a diagnostic that can fail the job it is
    # describing is not a diagnostic.  Any crash here is announced and swallowed; the
    # suite's own status is the pipeline's business, not this script's.
    try:
        _code = main()
    except BaseException:
        import traceback
        print("::warning title=triage::crashed while diagnosing: "
              + traceback.format_exc(limit=2).replace(chr(10), " | ")[:1200])
        _code = 0
    raise SystemExit(_code)
