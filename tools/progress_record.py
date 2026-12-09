#!/usr/bin/env python3
"""The commands PC5's progress maintenance runs, in one place so they can be tested.

`.github/workflows/progress.yml` is deliberately thin: it checks out the commit that a
completed verification ran on, calls these subcommands, and pushes whatever they produce.
Everything with a decision in it lives here, because a decision in YAML cannot be
imported, unit-tested, or re-run on a laptop -- and this repository's rule for the
dashboard is that a claim must be checkable by whoever reads it.

Subcommands
    target    refuse a commit this workflow may not publish from: the refresh is a write
              to `main`, so its input has to be a commit *on* `main` whose *own*
              verification succeeded — a branch name is not provenance, and neither is a
              green run on somebody else's tree
    guard     refuse to act on the automation's own commit, which is what stops a
              dashboard update from triggering another dashboard update forever
    record    write `docs/evidence/ci/<run-id>.json` from a run's job list
    decide    classify what the merge changed and whether an update is owed
    commit    stage, commit and push, but only when `decide` said so and a diff exists

Offline use and testing both go through `--jobs-json` / `--paths-file`, which is how the
demonstration in `tests/test_completion.py` can drive a whole merge cycle without
touching GitHub: the fixtures are synthetic, the code path is the real one.  The live
`--run-id` path is covered too, by tests that assert the `gh api` argv it builds -- an
endpoint is one argument and never a path with options glued into it -- because a read
that only exists in CI is exactly the kind of code a fixture-driven test cannot see.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import completion  # noqa: E402  sibling: the model and the policy, imported not restated
import host_tally  # noqa: E402  sibling: the one tally parser, imported not restated

#: Which ref the published dashboard may be regenerated from, and where the comparison
#: against it comes from in a CI checkout.
MAIN_REF = "refs/heads/main"
ORIGIN_MAIN = "refs/remotes/origin/main"

CI_DIR = "docs/evidence/ci"
CI_SCHEMA = "pc5.ci/1"
PREFIX = "docs: refresh the progress dashboard"

#: Git's own words for "someone else pushed first", across the versions this runner has.  A rejection is
#: recoverable by rebasing; every other push failure -- credentials, a protection rule, a remote that is not
#: a repository -- is not, and retrying one of those only hides which of the two happened (§130).
REJECTION = re.compile(r"(non-fast-forward|rejected|fetch first|stale info|behind its remote)", re.I)


#: A refusal that a rebase cannot turn into a permission. GitHub marks its push policies with a `GHnnn`
#: code, says `protected branch`, and prefixes its own transport errors with `remote error:` -- and all of
#: them arrive inside the same `! [rejected]` line that a genuine race arrives in, because `rejected` is
#: git's word for *any* refused ref update. Without this the tool spends its one retry rebasing over a
#: policy that has nothing to do with ordering, and reports "was rejected 2 time(s)" where the remote had
#: already said the true reason. Permission-shaped failures (a bare `denied`, a hook with no code) are not
#: listed: they keep the bounded path, which is less specific but loses nothing.
REFUSED_BY_POLICY = re.compile(r"GH\d{3}|protected branch|remote error:|must be done through a pull "
                               r"request", re.I)


class ActionError(RuntimeError):
    """A refused action.  Refusing is a normal, successful outcome for this tool."""


def _run(argv: list[str], cwd: Path | None = None) -> str:
    completed = subprocess.run(argv, cwd=cwd or ROOT, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise ActionError(f"{' '.join(argv)}: exit {completed.returncode}: "
                          f"{(completed.stderr or completed.stdout).strip()[:300]}")
    return completed.stdout


#: Every live read goes through `gh api` with the repository template that GitHub expands
#: (`{owner}`/`{repo}`, filled from `GH_REPO` in CI and from the git remote locally).
API = "repos/{owner}/{repo}"


def api_endpoint(path: str) -> str:
    """One endpoint for `gh api`, validated.  An option never belongs inside a path.

    `subprocess.run` is called without a shell, which is the whole point -- there is no
    word-splitting and no globbing, so nothing here can be injected.  The cost of that is
    that `"…/jobs --paginate --jq '.jobs'"` is not a command line with two options: it is a
    single *path* containing spaces, which the API answers with 404.  That is exactly how the
    first real `workflow_run` of `progress.yml` failed on 2026-11-27 -- the run object came
    back, the jobs read did not, and the step exited 2 -- and it is invisible to a test that
    drives `record` with `--jobs-json`, because the offline path never builds an endpoint.
    """
    if " " in path or "\t" in path:
        raise ActionError(
            f"endpoint {path!r} carries whitespace: `gh api` runs without a shell, so a flag "
            "glued to the path is requested *as* the path")
    return f"{API}{path}"


def gh_api(path: str) -> str:
    """`gh api` for one endpoint, arguments as separate argv entries."""
    return _run(["gh", "api", api_endpoint(path)])


#: A run's jobs in one page.  100 is the API's maximum; this repository's runs have 2-3.
JOBS_PAGE = 100


def jobs_from_payload(payload: dict, run_id: object) -> list[dict]:
    """The jobs array of a run, refusing a truncated page.

    `total_count` is in the response, so "some of the jobs" is detectable rather than
    invisible.  A record built from part of a run would understate it -- the one failure this
    file exists to prevent -- so a short page is an error, not a smaller file.
    """
    jobs = payload.get("jobs") or []
    total = payload.get("total_count")
    if isinstance(total, int) and total > len(jobs):
        raise ActionError(
            f"run {run_id}: the jobs read returned {len(jobs)} of {total} jobs; refusing to "
            "file evidence that describes part of a run")
    return jobs


# ---------------------------------------------------------------- target
def _git(argv: list[str], root: Path | None = None) -> tuple[int, str]:
    completed = subprocess.run(["git", *argv], cwd=root or ROOT, capture_output=True,
                               text=True, check=False)
    return completed.returncode, (completed.stdout or completed.stderr).strip()


def target_verdict(event: str, sha: str, ref_name: str = "", run_event: str = "",
                   run_repo: str = "", repository: str = "", conclusion: str = "success",
                   main_ref: str = ORIGIN_MAIN, root: Path | None = None) -> dict:
    """May this refresh be published from `sha`?  Returns a verdict; never raises.

    The workflow runs with `contents: write` and pushes to `main`, so the input it accepts
    is the whole security boundary.  Four checks, each refusing for its own reason, because
    "the trigger did not match" tells a maintainer nothing while four sentences tell them
    which field moved:

      1. **`sha` is shaped like a commit.**  Every value below arrives from an event payload
         through `env:`, so none of it is trusted text; a 40-hex-digit check is the cheapest
         way to keep a malformed field from reaching `git` at all.
      2. **the triggering run was a `push`** — not a `pull_request`.  A pull-request run's
         `head_branch` is the contributor's own branch name, so a fork with a branch called
         `main` satisfies a name match while pointing at code nobody merged.
      3. **the run belongs to this repository** — `head_repository.full_name` must equal the
         repository the dashboard is written to, which is the same test in a fork's terms
         rather than in a name's.
      4. **the commit is an ancestor of `main`** — the only one of the four that is a fact
         about the tree rather than about an event.  `git merge-base --is-ancestor` answers it
         against the ref the job just fetched; an unavailable ref is a refusal, never a pass,
         because a comparison that could not run proves nothing.

    A `workflow_dispatch` is allowed only when it ran *on* `main`: a dispatch can be started
    from any ref that carries this file, and the ref's own name is then the only claim about
    where the tree came from.
    """
    checks: list[str] = []

    def refusing(problem: str) -> dict:
        return {"proceed": False, "reason": problem, "checks": checks, "sha": sha,
                "event": event}

    def passed(what: str) -> None:
        checks.append(what)

    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        return refusing(f"`{sha!r}` is not a 40-character commit id, so it is not a sha")
    passed("sha-shape")
    if event == "workflow_dispatch":
        if ref_name != "main":
            return refusing(f"a manual refresh was dispatched on {ref_name!r}, not on main, "
                            f"so its tree is not the published one")
        passed("dispatch-on-main")
        return {"proceed": True, "reason": f"{sha[:12]} dispatched on main", "checks": checks,
                "sha": sha, "event": event}
    if event != "workflow_run":
        return refusing(f"the refresh was started by {event!r}, which has no verified "
                        f"verification behind it")
    if conclusion != "success":
        return refusing(f"the triggering run concluded {conclusion!r}; only a success is "
                        f"verified state")
    passed("conclusion")
    if run_event != "push":
        return refusing(f"the triggering run was a {run_event!r}, not a push to a branch; a "
                        f"pull-request head can be called main without being merged")
    passed("push-event")
    if repository and run_repo != repository:
        return refusing(f"the triggering run belongs to {run_repo!r}, not {repository!r}")
    passed("same-repository")
    code, out = _git(["rev-parse", "--verify", "-q", f"{sha}^{{commit}}"], root)
    if code != 0:
        return refusing(f"git cannot resolve {sha[:12]} in this checkout, so the commit this "
                        f"refresh would publish from is not the one that was verified")
    passed("object-present")
    code, _ = _git(["rev-parse", "--verify", "-q", main_ref], root)
    if code != 0:
        return refusing(f"{main_ref} is not available to compare against; refusing rather "
                        f"than assuming the commit is on main")
    code, _ = _git(["merge-base", "--is-ancestor", sha, main_ref], root)
    if code != 0:
        return refusing(f"{sha[:12]} is not an ancestor of {main_ref}: its gates are not "
                        f"main's, and a dashboard commit cannot be published from it")
    passed("ancestor-of-main")
    return {"proceed": True, "reason": f"{sha[:12]} is on main ({', '.join(checks)})",
            "checks": checks, "sha": sha, "event": event}


# ---------------------------------------------------------------- guard
def guard(subject: str, author: str = "") -> dict:
    """Would acting here create the commit that acts here again?

    GitHub already refuses to start `push`-triggered workflows for a commit made with
    the run's own `GITHUB_TOKEN`, so the primary loop break is structural.  This is the
    second lock, and the one that is also correct when a human runs the same commands:
    a progress commit is never a reason to make another progress commit.
    """
    text = (subject or "").strip()
    if text.startswith(PREFIX):
        return {"proceed": False,
                "reason": f"HEAD is itself a progress commit ({text[:48]}…); nothing to refresh"}
    if author in {"github-actions[bot]", "github-actions"}:
        return {"proceed": False, "reason": f"HEAD was authored by {author}"}
    return {"proceed": True, "reason": "HEAD is an ordinary commit"}


# ---------------------------------------------------------------- record
def tally_from_annotations(annotations: list[dict]) -> dict:
    """The suite's own tally, read out of a job's annotations by the one parser that exists.

    Two channels carry the same pair: the workflow publishes `Ran 1853 tests in 508.048s / OK
    (skipped=13)` as one annotation line (`host_tally.lines_of`), and a log keeps them as two lines
    (`host_tally.tally`). Reading annotations with a private guess at that shape is what let a filed
    record say `ran: 1853` and nothing else -- `tools/completion.py` then printed
    `1853 host tests ?` into the published dashboard while the verdict sat in the same annotation. So
    the annotations are un-joined by the module that joins them and handed to `tally`, and the answer
    carries the verbatim text and the job it came from, so a reader can put the record beside the API.

    A `Ran` line with no verdict beside it is recorded as a gap, never as `OK`: an absent verdict is a
    fact about the run, not a hole to fill in.
    """
    lines: list[str] = []
    owner: list[int] = []
    texts = []
    for number, annotation in enumerate(annotations or []):
        text = str(annotation.get("body") or annotation.get("message") or "").strip()
        texts.append(text)
        for line in host_tally.published_pair(text):
            lines.append(line)
            owner.append(number)
    found = host_tally.tally(lines)
    if found["ran"] is None:
        return {}
    out: dict = {"ran": found["ran"]}
    if found["seconds"]:
        out["seconds"] = float(found["seconds"])
    if found["status"]:
        out["result"] = found["status"]
        details = found.get("details") or ""
        skipped = re.search(r"skipped=(\d+)", details)
        if skipped:
            out["skipped"] = int(skipped.group(1))
        if found["status"] != "OK":
            # `FAILED (failures=2)` is not a pass, and a record that quotes only the count invites a
            # reader to assume the rest of the line said `OK`.
            out["details"] = details
    else:
        out["gap"] = "; ".join(found["notes"]) or "no verdict line beside the count"
    involved = sorted({owner[index - 1] for index in (found["ran_at"], found["status_at"])
                       if index and 0 < index <= len(owner)})
    out["annotation"] = " / ".join(texts[index] for index in involved if texts[index])
    leading = annotations[involved[0]] if involved else {}
    if leading.get("annotation_level"):
        out["annotation_level"] = str(leading["annotation_level"])
    if leading.get("path"):
        line = leading.get("start_line")
        out["annotation_path"] = f"{leading['path']}:{line}" if line is not None else str(leading["path"])
    return out


def build_record(run: dict, jobs: list[dict]) -> dict:
    """One hosted run, described faithfully: conclusion, tallies, and what was skipped.

    A skipped job is recorded as skipped, and the reason is kept.  This file is the only
    way hosted CI reaches the README, so it must not be a place where a `skipped` can
    become a pass or a `cancelled` can become a silence.
    """
    jobs_out = []
    host_tests: dict = {}  # the last job that carried a tally wins, as it did before; `job` names it
    for job in jobs:
        entry = {
            "name": job.get("name"),
            "conclusion": job.get("conclusion"),
            "started_at": job.get("started_at"),
            "completed_at": job.get("completed_at"),
        }
        steps = job.get("steps") or []
        if steps:
            entry["steps_success"] = sum(1 for s in steps if s.get("conclusion") == "success")
            entry["steps_skipped"] = sum(1 for s in steps if s.get("conclusion") == "skipped")
            # `failure` and `cancelled` are different findings and the record used to add them together, which on
            # 2026-12-02 described two `windows app` guest jobs as having one failing step when nothing failed: the
            # runner killed each at its 40-minute job ceiling mid-provisioning (`The job has exceeded the maximum
            # execution time of 40m0s`), so the step was cancelled and every later step merely skipped. A reader
            # told "1 step failed" goes looking for a broken test. So the two counts are kept apart, and neither is
            # allowed to absorb the other (docs/TEST_RESULTS.md §138).
            entry["steps_failed"] = sum(1 for s in steps if s.get("conclusion") == "failure")
            entry["steps_cancelled"] = sum(
                1 for s in steps if s.get("conclusion") in ("cancelled", "timed_out"))
        jobs_out.append(entry)
        tally = tally_from_annotations(job.get("annotations") or [])
        if tally:
            tally["job"] = job.get("name")  # which leg spoke; a job with no tally says nothing here
            host_tests = tally
    record = {
        "schema": CI_SCHEMA,
        "run_id": run.get("id"),
        "workflow": Path(str(run.get("path") or "build.yml")).name,
        "event": run.get("event"),
        "branch": run.get("head_branch"),
        "head_sha": run.get("head_sha"),
        "conclusion": run.get("status") if run.get("status") != "completed" else run.get("conclusion"),
        "attempt": run.get("run_attempt", 1),
        "started_at": run.get("run_started_at"),
        # `updated_at` is the API's last write to a run, whichever field it touched: for a completed run it *is*
        # the completion, and for a run still in flight it is the moment someone last looked. Filed under
        # `completed_at` either way, it lets a reader subtract `started_at` and publish a duration for a run that
        # has no end -- which a live record did on 2026-12-02, twenty minutes before its own filing job pushed
        # the branch (docs/TEST_RESULTS.md §136). So the completion is recorded only when there is one, and the
        # stamp keeps a name that says what it is.
        "completed_at": run.get("updated_at") if run.get("status") == "completed" else None,
        "last_seen_at": run.get("updated_at"),
        "jobs": jobs_out,
        "recorded_at": datetime.now(timezone.utc).date().isoformat(),
        "recorded_by": "tools/progress_record.py",
        "source": (f"gh api repos/{{owner}}/{{repo}}/actions/runs/{run.get('id')}"
                   f"/jobs?per_page={JOBS_PAGE}, then /check-runs/<job id>/annotations"),
    }
    if host_tests:
        record["host_tests"] = host_tests
    return record


def write_record(record: dict, root: Path | None = None) -> Path:
    target = (root or ROOT) / CI_DIR / f"{record['run_id']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") == payload:
        return target
    target.write_text(payload, encoding="utf-8")
    return target


# ---------------------------------------------------------------- decide
def changed_paths(diff_stdout: str) -> list[str]:
    return [line.strip() for line in diff_stdout.splitlines() if line.strip()]


def decide(conclusion: str, paths: list[str], changed: bool) -> dict:
    """The one policy the workflow follows, delegated to `completion.decide`."""
    return completion.decide(conclusion, completion.triage(paths), changed)


# ---------------------------------------------------------------- commit
def commit_identity(work: Path, name: str = "", email: str = "") -> tuple[str, str]:
    """The author this commit will carry, or a refusal.  Never an invention.

    `actions/checkout` configures a credential and nothing else -- it does not set
    `user.name`/`user.email` -- and a runner begins with no global git identity, so a
    `git commit` from a workflow step dies with exit 128, `Author identity unknown`.  That is
    how the first run ever to reach this step failed (`main` 70803cb, run 46060393638, one
    annotation: `Process completed with exit code 2.`), three steps after the parse error and
    the endpoint error ahead of it had been fixed.

    The caller supplies the identity rather than the tool inventing one: in CI that is the
    Actions bot, because its token is what performs the write, and the name is also what
    `guard()` recognises as the automation's own commit.  A human running the same command
    keeps their configured identity, which is the only truthful default.
    """
    if bool(name) != bool(email):
        raise ActionError("--author-name and --author-email are a pair: one was given alone")
    if name:
        return name.strip(), email.strip()
    found = {}
    for field in ("user.name", "user.email"):
        code, out = _git(["config", "--get", field], root=work)
        found[field] = out.strip() if code == 0 else ""
    missing = [field for field, value in found.items() if not value]
    if missing:
        raise ActionError(
            f"{', '.join(missing)} unset in {work}: there is no identity to commit as.  Pass "
            "--author-name and --author-email, or configure git -- a tool that invented an "
            "author would be attributing this commit to somebody who did not make it")
    return found["user.name"], found["user.email"]


def _ahead(work: Path, branch: str) -> bool:
    """Does `HEAD` hold any commit that `origin/branch` does not?"""
    out = subprocess.run(["git", "rev-list", "--count", f"origin/{branch}..HEAD"], cwd=work,
                         capture_output=True, text=True, check=False).stdout.strip()
    return out != "0"


def _is_repo_with_parent(work: Path) -> bool:
    """Does `HEAD` have a parent at all? A first commit has none, and "moved past us" cannot apply."""
    return subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD^"], cwd=work,
                          capture_output=True, text=True, check=False).returncode == 0


def _blob(work: Path, ref: str, path: str) -> str:
    """The id of the blob `ref` carries at `path`, or "" when the ref has no such path."""
    code, out = _git(["rev-parse", "--verify", "-q", f"{ref}:{path}"], root=work)
    return out.strip() if code == 0 else ""


def remote_branch_state(work: Path, branch: str) -> str:
    """`"present"`, `"absent"`, or `"unreadable"` for `refs/heads/<branch>` on `origin`.

    Why three answers and not one: a filing job must never *create* the ref it files onto -- a mistyped
    `--branch` that silently produced `refs/heads/main` from a bot's token would be a new branch published
    under an automation's name, which is the one outcome this job must not reach even once. But `git
    ls-remote --exit-code` fails for two different reasons: the ref is missing, and the remote cannot be
    read at all. Treating the second as the first would replace an unreachable remote's own message ("does
    not appear to be a git repository") with a confident statement that the branch does not exist, which is
    a new wrong fact invented to avoid an old one. So an unreadable remote is reported as unreadable and the
    push is attempted, and only a *readable* remote that lacks the ref is refused.
    """
    done = subprocess.run(["git", "ls-remote", "--heads", "origin"], cwd=work,
                          capture_output=True, text=True, check=False)
    if done.returncode != 0:
        return "unreadable"
    return "present" if f"refs/heads/{branch}" in done.stdout else "absent"


def tip_carries_filing(work: Path, branch: str, intended: dict[str, str]) -> list[str]:
    """Which of `intended` the tip of `origin/<branch>` does NOT carry, path by path.

    This is the *proof* behind `already_upstream`, deliberately separated from the signal. The signal is
    git's: a rebase that leaves `rev-list --count origin/B..HEAD` at zero had nothing left to put on the
    branch. That signal has more than one cause, and only this comparison distinguishes them -- it reads
    the blob each intended path has at the tip and asks whether it is the blob this commit made.

    Is it redundant under the one production caller? For `commit_update` yes, and the argument is worth
    stating rather than hinting at: `git rebase` drops a commit only when applying it to the new base
    leaves no diff, so if the whole commit was dropped then every path it changed already holds exactly
    those bytes at the tip -- which is what this function would go on to confirm. Two things make it stay
    anyway. (1) It is the only check that reads the *repository* instead of trusting a control-flow
    outcome, and `push_head` is called by hand (`commit --apply`) as well as by the job, where a caller's
    path list is not produced by the same staging step as the commit -- the guard beside it (`unchanged by
    HEAD`) catches a stale list, this one catches a list that is right about the commit and wrong about the
    branch. (2) A near-miss patch -- same lines, different whitespace -- is NOT dropped by git's 3-way
    merge (measured on git 2.39: `patch-id` equality is not what decides, the merge is), so the state a
    reader most fears, "the tip has something similar", lands here as a refusal rather than as a filing.

    Returns the paths that do not match: empty means the filing is present, byte for byte.
    """
    missing = []
    for path, blob in intended.items():
        if _blob(work, f"origin/{branch}", path) != blob:
            missing.append(path)
    return sorted(missing)


def _descends(work: Path, ancestor: str, ref: str) -> bool:
    """Is `ancestor` in the history of `ref`?"""
    return subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, ref], cwd=work,
                          capture_output=True, text=True, check=False).returncode == 0


def push_head(work: Path, branch: str, name: str, email: str, attempts: int = 2,
              paths: tuple[str, ...] | list[str] = ()) -> dict:
    """Push `HEAD` onto `branch`, once through a rebase if the tip moved under us.

    Why a rejection needs handling at all is §130: `File the guest evidence bundle in the repository`
    died at `e2e6deabc` with `exit 2` because a human push landed 45 seconds before the step ran, so the
    bundle commit's parent was no longer the branch tip. That is a *consequence* of §124's switch — with
    `cancel-in-progress: false` a walk is allowed to finish, and a walk that finishes may find the branch
    it is filing onto has moved — and the old behaviour was the worst of the three possible answers: the
    run went red, the evidence stayed in an artifact nobody reads, and nothing retried.

    The safety invariant this function is built around, and the reason its checks sit where they do:
    **no push may carry a flag that could publish over a rewritten branch, because the tool cannot know the
    branch has been rewritten until it fetches, and the fetch is followed by a refusal rather than by a
    second push.** The order is forced -- push (unflagged), fetch to learn the tip, `_descends(base, origin/B)`
    to decide whether the tip still contains the commit the filing sits on, then rebase, then push -- and any
    reordering that puts a force-capable push after the fetch turns a stale-lease test green and a real
    overwrite possible. `tests/test_completion.py::FilingPushRetryTests` holds both halves against a real bare
    origin: the plain rewrite (which `--force` fails) and the *fetched* rewrite, where the local remote-tracking
    ref matches the remote exactly and `--force-with-lease` would therefore have performed (which that case
    alone catches). Campaign 33 recorded that second mutant as surviving; it no longer can.

    So: a rejection is fetched over and rebased once, and re-pushed. A rebase that *conflicts* is aborted
    and refused, because a bundle whose paths collide with a human's edit is a decision for a person, not
    for a tool that has been guessing at collisions all day. And a failure that is not a rejection — no
    credentials, a protection rule, a remote that is not a repository — is raised exactly as it was, since
    retrying those turns one clear error into two.
    """
    identity = ["-c", f"user.name={name}", "-c", f"user.email={email}"]
    if remote_branch_state(work, branch) == "absent":
        raise ActionError(f"origin has no refs/heads/{branch}, and this tool does not create branches: "
                          f"a filing job writes the ref it was triggered on, so an absent ref is a wrong "
                          f"ref (check --branch against the run's own GITHUB_REF)")
    # The commit our filing sits on, recorded before any rebase can move it: the branch is allowed to have
    # grown *past* this commit and no further. A tip that does not contain it has been rewritten, or belongs
    # to another line of history, and rebasing evidence onto either would graft a bot's commit onto a
    # history that never produced it.
    base = _run(["git", "rev-parse", "HEAD^"], cwd=work).strip() if _is_repo_with_parent(work) else ""
    intended = {}
    for path in paths:
        here = _blob(work, "HEAD", path)
        was = _blob(work, "HEAD^", path) if base else ""
        if here == was:
            # The commit being filed does not change this path: a caller whose list drifted from its own
            # staging. Refused here because every later judgement -- "already upstream", "conflicted",
            # "filed" -- is made about these bytes, and a path that was never staged makes all three
            # statements about a filing that did not happen.
            raise ActionError(f"{path} is listed as filed but is unchanged by HEAD, so this commit does "
                              f"not file it: stage it, or drop it from the path list")
        intended[path] = here
    last = ""
    for attempt in range(1, attempts + 1):
        completed = subprocess.run(["git", "push", "origin", f"HEAD:refs/heads/{branch}"],
                                   cwd=work, capture_output=True, text=True, check=False)
        if completed.returncode == 0:
            return {"pushed": True, "push_attempts": attempt, "rebased": attempt > 1}
        last = (completed.stderr or completed.stdout).strip()
        if REFUSED_BY_POLICY.search(last):
            raise ActionError(f"git push origin HEAD:refs/heads/{branch} was refused by the remote's own "
                              f"policy, which a rebase cannot change: {last[:300]} — the bundle stays in "
                              f"this run's artifact, and `python3 tools/progress_record.py commit --apply` "
                              f"refils it by hand")
        if not REJECTION.search(last):
            raise ActionError(f"git push origin HEAD:refs/heads/{branch}: exit "
                              f"{completed.returncode}: {last[:300]}")
        if attempt == attempts:
            break
        # Read the tip, move our commit on top of it, and try again. `--no-tags` keeps this fetch from
        # doing to a tag census what §127's fetch did to a README: the census is no longer in a
        # committed row, but a filing job has no business changing what the clone believes about tags.
        _run(["git", "fetch", "--no-tags", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"],
             cwd=work)
        if base and not _descends(work, base, f"origin/{branch}"):
            raise ActionError(
                f"origin/{branch} does not contain {base[:9]}, the commit this filing was made on top of: "
                f"the branch was rewritten or the name refers to another line of history, and neither is a "
                f"race to rebase over. Nothing was pushed")
        rebase = subprocess.run(["git", *identity, "rebase", f"origin/{branch}"], cwd=work,
                                capture_output=True, text=True, check=False)
        if rebase.returncode == 0 and not _ahead(work, branch):
            # Git drops a commit whose patch is already upstream. The claim "the branch already carries it"
            # has to be *checked*, not inferred from a rebase that had nothing left to do: an empty commit --
            # a caller that staged nothing, a path that differs from the one just filed -- is dropped by the
            # same rule and means the opposite. So every intended path is compared blob-for-blob against the
            # new tip, and a mismatch is refused rather than reported as a filing that never happened.
            if not intended:
                # Nothing was asked to be filed, so "the branch already carries it" has no subject. The
                # production caller passes the paths it just staged (`commit_update`), which is what makes an
                # empty list meaningful: a caller wired to no paths at all is a caller whose evidence never
                # reached the commit, and the rebase's empty result is its symptom, not its explanation.
                raise ActionError("the rebase left nothing to push and no path was named for this filing, "
                                  "so it cannot be reported as already upstream -- nothing was staged, "
                                  "which is a different fact and a fixable one")
            missing = tip_carries_filing(work, branch, intended)
            if missing:
                state = {path: _blob(work, f"origin/{branch}", path) for path in missing}
                raise ActionError(
                    "the rebase left nothing to push, but the branch's tip does not carry this filing: "
                    + ", ".join(f"{path} ({'absent' if not state[path] else 'a different blob'})"
                               for path in missing)
                    + " -- reported instead of claimed as filed, because an evidence record that says "
                      "`already upstream` about bytes nobody committed is worse than a red run")
            return {"pushed": True, "push_attempts": attempt, "rebased": True,
                    "already_upstream": True, "verified_paths": sorted(intended)}
        if rebase.returncode != 0:
            subprocess.run(["git", "rebase", "--abort"], cwd=work, capture_output=True,
                           text=True, check=False)
            raise ActionError(
                f"the bundle commit conflicts with the branch's new tip: {last[:160]} / "
                f"{(rebase.stderr or rebase.stdout).strip()[:300]}. The rebase was aborted and nothing "
                f"was pushed: a collision between an evidence commit and a human's edit is read by a "
                f"person, not resolved by this tool")
    raise ActionError(f"git push origin HEAD:refs/heads/{branch} was rejected {attempts} time(s) and "
                      f"is not being retried again: {last[:300]} — the bundle stays in this run's "
                      f"artifact, and `python3 tools/progress_record.py commit --apply` refils it by hand")


def commit_update(message: str, dry_run: bool = True, push: bool = True,
                  branch: str = "main", root: Path | None = None,
                  author_name: str = "", author_email: str = "") -> dict:
    """Stage, commit, push -- only if there is a diff.  No force, no tag, no release."""
    work = root or ROOT
    # `-uall`, and not the default collapse: a wholly new directory is reported as `docs/evidence/`, and a
    # collapsed path is not a filing path. `git add` accepts it, so the commit gets made, and then the proof
    # beside it (`tip_carries_filing`) would be handed a directory and compare *tree* ids where the claim is
    # about the bundle file inside it -- `already_upstream` would then be true of a tree object that happens
    # to match, which is not the statement the record makes. The file list is what the record asserts over.
    status = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=work,
                            capture_output=True, text=True, check=False).stdout
    touched = [line[3:] for line in status.splitlines()
               if line[1:3] != "??" or line[3:].startswith(CI_DIR)]
    if not touched:
        return {"committed": False, "reason": "nothing changed", "paths": []}
    # Settled before anything is staged: a refusal has to leave the tree as it was found,
    # not half-staged, and a run that stops here has published nothing -- which is why this
    # failure is annoying and not dangerous.
    name, email = commit_identity(work, author_name, author_email)
    if dry_run:
        return {"committed": False, "reason": "dry run", "paths": sorted(touched),
                "author": f"{name} <{email}>"}
    _run(["git", "add", "--"] + sorted(touched), cwd=work)
    # The identity is passed with `-c`, not left to the environment, so the commit this step
    # makes is the same commit whoever runs it and wherever the config lives.
    _run(["git", "-c", f"user.name={name}", "-c", f"user.email={email}",
          "commit", "-m", message], cwd=work)
    sha = _run(["git", "rev-parse", "HEAD"], cwd=work).strip()
    pushed = False
    reason = "presentation regenerated from verified state"
    outcome = {"pushed": False}
    if push:
        outcome = push_head(work, branch, name, email, paths=touched)
        pushed = bool(outcome.get("pushed"))
        if outcome.get("rebased"):
            # A rebase rewrites the commit, so its id is a different id. Reporting the pre-rebase sha
            # would be a wrong fact stated with confidence -- the number a reader would go and look for
            # on the branch, where it does not exist -- so it is read back from the repository after the
            # push that made it final.
            sha = _run(["git", "rev-parse", "HEAD"], cwd=work).strip()
        if outcome.get("already_upstream"):
            reason = ("the branch's new tip already carries this content; the rebase dropped our commit "
                      "and nothing was pushed")
    return {"committed": True, "sha": sha, "pushed": pushed, "paths": sorted(touched),
            "verified_paths": outcome.get("verified_paths", []),
            "push_attempts": outcome.get("push_attempts", 0),  # 0 means no attempt: `--no-push`
            "rebased": bool(outcome.get("rebased")),
            "already_upstream": bool(outcome.get("already_upstream")),
            "author": f"{name} <{email}>",
            "reason": reason}


def git_output(argv: list[str], root: Path | None = None) -> str:
    return subprocess.run(argv, cwd=root or ROOT, capture_output=True, text=True,
                          check=False).stdout


# ---------------------------------------------------------------- cli
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("target", "guard", "record", "decide", "commit"))
    parser.add_argument("--sha", default="", help="for target: the commit to publish from")
    parser.add_argument("--event", default="", help="for target: the triggering event name")
    parser.add_argument("--ref-name", default="", help="for target: the ref a dispatch ran on")
    parser.add_argument("--run-event", default="", help="for target: the completed run's event")
    parser.add_argument("--run-repo", default="", help="for target: the run's head repository")
    parser.add_argument("--repository", default="", help="for target: this repository's full name")
    parser.add_argument("--main-ref", default=ORIGIN_MAIN,
                        help="for target: the ref to test ancestry against")
    parser.add_argument("--subject", default="", help="for guard: HEAD's commit subject")
    parser.add_argument("--author", default="", help="for guard: HEAD's commit author login")
    parser.add_argument("--run-id", default=None,
                        help="for record: fetch a run and its jobs with `gh api`")
    parser.add_argument("--run-json", default=None,
                        help="for record: the Actions run object, or - for stdin")
    parser.add_argument("--jobs-json", default=None,
                        help="for record: the run's jobs array (offline, and how tests drive it)")
    parser.add_argument("--root", default=None, help="repository to write into")
    parser.add_argument("--conclusion", default="success", help="for decide")
    parser.add_argument("--paths-file", default=None, help="for decide: changed paths, one per line")
    parser.add_argument("--changed", action="store_true", help="for decide: regeneration differed")
    parser.add_argument("--message", default=f"{PREFIX} at HEAD", help="for commit")
    parser.add_argument("--branch", default="main", help="for commit")
    parser.add_argument("--author-name", default="",
                        help="for commit: the author name to commit as, when git has none")
    parser.add_argument("--author-email", default="", help="for commit: the author email")
    parser.add_argument("--apply", action="store_true", help="for commit: actually write and push")
    parser.add_argument("--no-push", action="store_true", help="for commit: commit locally only")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else None

    if args.command == "target":
        verdict = target_verdict(args.event, args.sha, ref_name=args.ref_name,
                                 run_event=args.run_event, run_repo=args.run_repo,
                                 repository=args.repository, conclusion=args.conclusion,
                                 main_ref=args.main_ref, root=root)
        print(json.dumps(verdict) if args.json else verdict["reason"])
        return 0 if verdict["proceed"] else 4

    if args.command == "guard":
        verdict = guard(args.subject, args.author)
        print(json.dumps(verdict) if args.json else verdict["reason"])
        return 0 if verdict["proceed"] else 3

    if args.command == "record":
        run, jobs = {}, []
        if args.run_id:
            # CI path: the API is the source, and the annotations are where a run's
            # test tally actually survives, because the raw log is not reachable from
            # a reader's shell.  `record_line` below records what came back; nothing here
            # synthesises a conclusion the API did not report.
            run = json.loads(gh_api(f"/actions/runs/{args.run_id}"))
            jobs = jobs_from_payload(
                json.loads(gh_api(f"/actions/runs/{args.run_id}/jobs?per_page={JOBS_PAGE}")),
                args.run_id)
            for job in jobs:
                try:
                    job["annotations"] = json.loads(
                        gh_api(f"/check-runs/{job['id']}/annotations"))
                except ActionError:
                    job["annotations"] = []
        elif args.run_json:
            run = json.loads(Path(args.run_json).read_text(encoding="utf-8"))
        else:
            run = json.loads(sys.stdin.read())
        if args.jobs_json:
            jobs = json.loads(Path(args.jobs_json).read_text(encoding="utf-8")
                              if args.jobs_json != "-" else sys.stdin.read())
        record = build_record(run, jobs if isinstance(jobs, list) else [])
        path = write_record(record, root)
        print(f"recorded run {record['run_id']} ({record['conclusion']}) -> {path.relative_to(root or ROOT)}")
        return 0

    if args.command == "decide":
        raw = Path(args.paths_file).read_text(encoding="utf-8") if args.paths_file else ""
        paths = completion.parse_paths(raw)
        outcome = decide(args.conclusion, paths, args.changed)
        print(json.dumps(outcome, indent=2, sort_keys=True) if args.json
              else f"{outcome['action']}: {outcome['reason']}")
        return {"commit": 0, "noop": 0, "refuse": 1}[outcome["action"]]

    # commit
    if not args.apply:
        outcome = commit_update(args.message, dry_run=True, root=root,
                                author_name=args.author_name, author_email=args.author_email)
    else:
        outcome = commit_update(args.message, dry_run=False, push=not args.no_push,
                                branch=args.branch, root=root,
                                author_name=args.author_name, author_email=args.author_email)
    print(json.dumps(outcome, indent=2, sort_keys=True) if args.json
          else f"{'committed' if outcome['committed'] else 'no commit'}: {outcome['reason']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ActionError as exc:
        print(f"progress: {exc}", file=sys.stderr)
        sys.exit(2)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"progress: refused, input unreadable: {exc}", file=sys.stderr)
        sys.exit(2)
