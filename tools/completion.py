#!/usr/bin/env python3
"""PC5's overall project completion: the calculation, its evidence, and its refusals.

This module is the only place the headline percentage is computed.  It reads two
canonical sources and invents nothing:

* ``docs/architecture/roadmap.json`` -- the milestone graph, its states, and each
  milestone's objective acceptance criteria (``tools/roadmap.py`` is the validator of
  that file, and ``make roadmap`` renders ``docs/ROADMAP.md`` from it);
* ``docs/evidence/validation/*.json`` -- the committed records of what the gates
  actually reported, at which commit (``tools/validation.py`` writes them).

Why weighting is *derived* rather than authored
----------------------------------------------
Milestones do not have equal scope: ``M1c`` (ten acceptance criteria, nine pieces of
evidence) is not ``M1f`` (two criteria, one).  A hand-maintained weight table would be
a second source of truth that nobody reviews, which is how a progress figure silently
becomes fiction.  So the weight of a milestone is its own acceptance-criteria count --
the roadmap's definition of what completing it means -- and it therefore cannot drift
away from the milestone it measures::

    overall completion = sum(weight of milestones whose state is "complete")
                         / sum(weight of every milestone)          x 100

Counting milestones instead (9 of 35) is the same figure without the scope proxy, so
both are published side by side: if the number were an artefact of the weighting
choice, the two would disagree, and a reader can see that they do not.

Partial credit is refused unless the canonical data states it
-------------------------------------------------------------
An ``in_progress`` milestone earns nothing here, because nothing in the repository
records *which* of its acceptance criteria are satisfied.  The mechanism exists -- a
milestone may carry ``criteria_met: N``, an integer between 0 and the size of its
acceptance list, and ``tools/roadmap.py`` ignores the field as it ignores any other
additive one -- but no milestone currently declares it, so the README says plainly
that in-progress work is excluded rather than guessing at a fraction.

Five states, five meanings, never merged
----------------------------------------
``implemented``, ``merged``, ``locally verified``, ``CI verified``, ``milestone
complete`` and ``released`` are different claims.  This model awards credit for the
fifth only, and only because ``complete`` in the roadmap is itself defined as
"acceptance criteria met, evidence filed" -- which is why a ``complete`` milestone with
no ``evidence`` list is an error here rather than a smaller number.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROADMAP = ROOT / "docs/architecture/roadmap.json"
VALIDATION = ROOT / "docs/evidence/validation"

COMPLETE = "complete"
STATES = ("complete", "in_progress", "not_started", "blocked", "not_tested")

#: Paths whose change can alter what is true about progress.  Anything else is
#: prose, and prose never moves a milestone.  ``source`` is deliberately the widest
#: bucket: a commit that touches the kernel or the loader has to be re-read even
#: when the presentation is what someone came here to edit.
SIGNIFICANT = {
    "roadmap": ("docs/architecture/roadmap.json", "docs/ROADMAP.md"),
    "evidence": ("docs/evidence/", "evidence/", "docs/TEST_RESULTS.md"),
    "source": ("boot/", "kernel/", "kernel64/", "psm/"),
    "build": ("Makefile", "tools/mkiso.py", "tools/mkefiimg.py", "tools/verify_iso.py",
              "tools/buildmeta.py", "tools/presentation.py", "tools/completion.py"),
    "pipeline": (".github/workflows/", "ci/"),
    "tests": ("tests/",),
}

#: The shapes a merged diff can take that justify rewriting the presentation.  A
#: cosmetic-only change returns ``()`` and the automation then commits nothing.
CATEGORIES = tuple(SIGNIFICANT)


class CompletionError(ValueError):
    """The canonical data cannot support a percentage.  Never silently approximate."""


# ---------------------------------------------------------------- loading
def load_roadmap(path: Path | None = None) -> dict:
    target = path or ROADMAP
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CompletionError(f"{target.name}: cannot be read ({exc})") from exc
    except json.JSONDecodeError as exc:
        raise CompletionError(f"{target.name}: is not valid JSON ({exc})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("milestones"), list):
        raise CompletionError(f"{target.name}: has no milestones list")
    return data


def load_records(directory: Path | None = None) -> dict:
    """Committed gate records, keyed by gate.  Unreadable ones are skipped, not trusted."""
    found: dict[str, dict] = {}
    for path in sorted((directory or VALIDATION).glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict) or record.get("schema") != "pc5.validation/1":
            continue
        record["_file"] = f"docs/evidence/validation/{path.name}"
        gate = str(record.get("gate") or path.stem)
        previous = found.get(gate)
        # `tools/validation.py` keeps one file per gate, but this directory is also
        # append-only history, and the dashboard's whole point is that it reports the
        # *newest* verification.  So the newest date wins and the filename is only a
        # stable tiebreak -- never the sort order of the directory, which would let a
        # file named `zzz.json` decide the stamp by its spelling.
        rank = (str(record.get("date") or ""), path.name)
        if previous is not None:
            if (str(previous.get("date") or ""), Path(previous["_file"]).name) >= rank:
                continue
        found[gate] = record
    return found


# ---------------------------------------------------------------- validation
def validate(data: dict) -> list[str]:
    """Every way the graph could make a percentage dishonest, checked before arithmetic."""
    problems: list[str] = []
    milestones = data["milestones"]
    seen: set[str] = set()
    for index, milestone in enumerate(milestones):
        where = f"milestones[{index}]"
        if not isinstance(milestone, dict):
            problems.append(f"{where}: is not an object")
            continue
        mid = str(milestone.get("id") or "")
        if not mid:
            problems.append(f"{where}: has no id")
            continue
        where = f"{mid}"
        if mid in seen:
            problems.append(f"{where}: duplicated milestone id")
            continue
        seen.add(mid)
        state = milestone.get("state")
        if state not in STATES:
            problems.append(f"{where}: state {state!r} is not one of {STATES}")
        criteria = milestone.get("acceptance")
        if not isinstance(criteria, list) or not criteria:
            problems.append(f"{where}: has no acceptance criteria, so its weight is undefined")
        elif not all(isinstance(item, str) and item.strip() for item in criteria):
            problems.append(f"{where}: an acceptance criterion is not a non-empty string")
        met = milestone.get("criteria_met")
        if met is not None:
            if isinstance(met, bool) or not isinstance(met, int):
                problems.append(f"{where}: criteria_met must be an integer, not {type(met).__name__}")
            elif not 0 <= met <= len(criteria or []):
                problems.append(f"{where}: criteria_met={met} is outside 0..{len(criteria or [])}")
            elif state == COMPLETE and met != len(criteria or []):
                problems.append(f"{where}: complete milestones must not under-report criteria_met")
        if state == COMPLETE and not (milestone.get("evidence") or []):
            problems.append(f"{where}: is complete with no evidence filed")
        for dep in milestone.get("depends_on") or []:
            if dep not in {m.get("id") for m in milestones}:
                problems.append(f"{where}: depends on {dep!r}, which is not a milestone")
    destination = ((data.get("product") or {}).get("destination") or {}).get("milestone")
    if destination and destination not in seen:
        problems.append(f"product.destination {destination!r} is not a milestone")
    return problems


CI_EVIDENCE = "docs/evidence/ci"
CI_SCHEMA = "pc5.ci/1"
#: Where the `windows app` dimension files its derived record (see `tools/app_evidence.py`).
#: The row is deliberately its own: a legacy ISO that builds says nothing about PC5.exe, and
#: this table is where that separation has to be visible (ADR-029).
APP_EVIDENCE = "docs/evidence/app"
APP_SCHEMA = "pc5.app-evidence/1"
#: Dated app records a reviewer filed by hand beside the job's own machine-readable channel. The job
#: cannot commit into `docs/evidence/app/` from a pull request, so that directory is legitimately empty
#: while real hosted results exist — and a row that printed “no record filed” over them would be the
#: README asserting an absence its own evidence directory contradicts. The fallback never invents a
#: status: it prints the dated record's outcome and says out loud that the job filed nothing.
APP_DATED = "docs/evidence"
APP_DATED_GLOB = "*-app-*"


def _when(record: dict) -> str:
    """The instant a filed record claims, from the only three fields it may claim one in.

    `completed_at` when the run ended, `last_seen_at` for a run filed while it was still going (whose completion is
    null by §136's rule), `started_at` if neither exists. Two places need this — the sort in `hosted_runs` and the
    later-run comparison in `hosted_summary` — and they read it through one function on purpose: with a hand-written
    copy each, the comparison half keeps looking at `completed_at` alone, treats a null as the epoch, and reports an
    unfinished run as older than everything, which is the row going silent about the one thing it should name.
    """
    return str(record.get("completed_at") or record.get("last_seen_at") or record.get("started_at") or "")


def hosted_runs(root: Path | None = None) -> list[dict]:
    """Filed records of hosted runs of any state, newest first.

    The dashboard's CI row reads committed evidence rather than a live badge, on
    purpose.  A badge is fresher, but it would make the README assert something no
    gate can check, it would depend on a third-party service, and while a run is in
    flight it would display the status of a workflow that has not finished, which is
    the one thing this dashboard must never do.  A run is credited here when it is
    filed, and filing is what the maintenance workflow does after a green run.
    """
    directory = (root or ROOT) / CI_EVIDENCE
    found = []
    if not directory.is_dir():
        return []
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict) and record.get("schema") == CI_SCHEMA:
            record["_file"] = f"{CI_EVIDENCE}/{path.name}"
            found.append(record)
    # Ordering is the row's only notion of "later", so it has to survive a record that has no completion: a run
    # filed while still in flight carries `completed_at: null` by §136's rule, and sorting on that alone would
    # slide it below every finished one and let the row report a stale figure as the last word. `_when` is the one
    # place the fallback chain lives, and `hosted_summary` reads the same function.
    found.sort(key=lambda r: (_when(r), str(r.get("run_id") or "")), reverse=True)
    return found


def _workflow_name(record: dict) -> str:
    """`windows-app.yml` -> `windows app`, for the one place a row has to name a workflow.

    The file name is what the record stores because that is what the API reports; a dashboard row is for a
    person, and the two should not be the same string when they mean different things.
    """
    name = str(record.get("workflow") or "").removesuffix(".yml") or "unnamed workflow"
    return name.replace("-", " ")


def _later_clause(after: list[dict]) -> str:
    """One sentence naming what filed after the figure, or nothing at all.

    Built as a function because the row is published text: the phrasing has to stay grammatical for one later run
    and for several, and each of those states has to say whether the later record carried a tally. What it must
    never do is go silent -- a row that reports the figure and not the newer cancelled run reads as though the
    figure were the last word (docs/TEST_RESULTS.md §132).
    """
    if not after:
        return ""
    newest = after[0]
    tail = " carrying no suite tally" if not _has_tally(newest) else ""
    head = str(newest.get("head_sha") or "")[:7]
    name = _workflow_name(newest)
    if len(after) == 1:
        return f" · a later `{name}` run (`{head}`, {newest.get('conclusion')}){tail}"
    return (f" · {len(after)} later runs, the newest a `{name}` run (`{head}`, "
            f"{newest.get('conclusion')}){tail}")


def _has_tally(record: dict) -> bool:
    """Whether a filed record carries a suite total this row can report."""
    tests = record.get("host_tests")
    return isinstance(tests, dict) and tests.get("ran") is not None


def hosted_summary(root: Path | None = None) -> dict:
    """One honest line about hosted CI, or the explicit statement that none is filed."""
    runs = hosted_runs(root)
    if not runs:
        return {"available": False, "text": "**no hosted record filed**", "light": "grey", "ref": "",
                "conclusion": "unknown", "attempts": 0}
    # The row's meaning has to be pinned, not left to the calendar. "Newest filed record" and "the hosted
    # suite" are different things: `windows app` runs finish minutes after their push and carry no `Ran N`
    # line at all (their legs print per-project dot output), so a row that simply took the newest record
    # would one day render a Windows application run as the project's CI verdict — and lose the test count
    # without saying so, which is the silent half of the swap. So the figure comes from the newest `build`
    # record, and a later non-build run is *named* rather than preferred or hidden (docs/TEST_RESULTS.md
    # §132). A record with no `workflow` key is read as a build record: that is what every record predating
    # this clause was.
    def _is_build(record: dict) -> bool:
        return str(record.get("workflow") or "build.yml") in ("build.yml", "build")

    # The figure is the newest *tallied* build record, which is a narrower thing than "the newest build record".
    # The distinction earned its place the same day the row was written: `46831248507` is a build run that was
    # cancelled with no jobs while this head was being pushed, and taking the newest build record would have put
    # a run that decided nothing in the row -- and buried the 1896 that `e2a200f38`'s PR run measured. A record
    # with no tally is still named below, so skipping it here is not the same as hiding it.
    newest = next((r for r in runs if _is_build(r) and _has_tally(r)),
                  next((r for r in runs if _is_build(r)), runs[0]))
    # "Finished later" is a claim about time and about which workflow, so both are checked: an earlier run would
    # be described as having happened after the figure the row reports, and a later *tallied build* run is not
    # an event worth announcing -- it is the same measurement, updated. Anything else that finished later is
    # named, including a later build run that carried no tally. `_when` is the only ordering the records
    # carry, and `hosted_runs` sorts on it descending, so the first candidate is the newest.
    when = _when(newest)
    after = [r for r in runs if (not _has_tally(r) or not _is_build(r)) and _when(r) > when]
    conclusion = str(newest.get("conclusion") or "unknown")
    tests = newest.get("host_tests") or {}
    tally = ""
    if tests.get("ran") is not None:
        result = tests.get("result")
        if result:
            tally = f", {tests['ran']} host tests {result}"
            if tests.get("skipped") is not None:
                tally += f" ({tests['skipped']} skipped)"
        else:
            # A count with no verdict, which is what every record the hosted job filed before §131 holds.
            # It used to render as `1848 host tests ?` — a punctuation mark standing in for "this tool
            # could not read its own source". The sentence is the fix's evidence: the gap is stated, and a
            # reader who wants the verdict is pointed at the run that produced the count.
            tally = (f", {tests['ran']} host tests counted with no verdict line in this record "
                     f"(docs/TEST_RESULTS.md §131)")
    elif _is_build(newest):
        # A build record with no tally to speak of, reached only when no build record has one: no `Ran N` line
        # was ever filed, or the newest filing is a run that was cancelled before its suite started.
        tally = " — no suite tally in any filed build record (docs/TEST_RESULTS.md §132)"
    # The ref is part of the figure, not a footnote to it.  `run 46102447128 SUCCESS at a79df48`
    # read as a statement about `main` at a moment when main's tip had no run at all, and the row was
    # not lying — it was silent about which history it described (docs/TEST_RESULTS.md §125).  A row
    # that names its ref can be stale and legible; a row that does not can be stale and believed.
    ref = str(newest.get("branch") or "no branch recorded")
    light = {"success": "green", "failure": "red", "cancelled": "amber"}.get(conclusion, "grey")
    return {"available": True, "run_id": newest.get("run_id"), "light": light,
            "conclusion": conclusion, "attempts": len(runs),
            "head": str(newest.get("head_sha") or ""), "file": newest["_file"],
            "completed_at": newest.get("completed_at"),
            "text": f"run `{newest.get('run_id')}` **{conclusion.upper()}** at "
                    f"`{str(newest.get('head_sha') or '')[:7]}` on `{ref}`" + tally
                    + _later_clause(after),
            "ref": ref, "event": str(newest.get("event") or ""),
            "workflow": str(newest.get("workflow") or "build.yml"),
            "later_run": (after[0] if after else {}).get("run_id"), "later_count": len(after),
            "skipped_note": str(newest.get("notes") or "")}


def _dated_app_records(root: Path | None = None) -> list[dict]:
    """Dated app records under `docs/evidence/`, oldest first.

    A record counts here only if it declares both a `level` and an `outcome`, which is the shape
    `docs/evidence/<date>-app-*/record.json` files have. Anything else in that directory is a
    different subsystem's business and must not be able to fill the Windows application row.
    """
    base = (root or ROOT) / APP_DATED
    out: list[dict] = []
    if not base.is_dir():
        return out
    for d in base.glob(APP_DATED_GLOB):
        f = d / "record.json"
        if not f.is_file():
            continue
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict) or "level" not in rec or "outcome" not in rec:
            continue
        rec["_file"] = f"{APP_DATED}/{d.name}/record.json"
        # The record's own date outranks the directory it was filed under: the name is a filing
        # convention, the field is the claim. Sorting on the name alone would let a mis-filed or
        # back-dated directory decide which hosted result the README prints.
        rec["_date"] = str(rec.get("date") or (d.name[:10] if d.name[:4].isdigit() else ""))
        out.append(rec)
    # The only ordering step: the glob yields directory order, which is neither newest-first nor
    # stable across checkouts, so the row would depend on how the filesystem happened to list things.
    out.sort(key=lambda r: (str(r.get("_date")), str(r.get("_file"))))
    return out


def app_summary(root: Path | None = None) -> dict:
    """The Windows application dimension, read from its own filed record or declared absent.

    Three states, because the difference between them is the whole point of the dimension:
    a record that says `passed`, a record that says anything else, and *no record at all* --
    which is what "the code exists and has never been built on Windows" looks like in data.
    The absence is printed as an absence, never folded into the CI row above it and never
    reported as a failure of the legacy pipeline.
    """
    directory = (root or ROOT) / APP_EVIDENCE
    found = []
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(record, dict) and record.get("schema") == APP_SCHEMA:
                record["_file"] = f"{APP_EVIDENCE}/{path.name}"
                found.append(record)
    # Newest first, and *before* any emptiness test: sorting a list that is about to be
    # abandoned is how a second filed record silently loses to the first by filename order.
    found.sort(key=lambda r: str(r.get("generated_at") or ""), reverse=True)
    if not found:
        dated = _dated_app_records(root)
        if dated:
            latest = dated[-1]
            outcome = str(latest.get("outcome") or "unrecorded")
            level = str(latest.get("level") or "no level recorded")
            return {"available": True, "light": {"passed": "green", "failed": "red"}.get(outcome, "amber"),
                    "status": f"{outcome} (dated record)", "file": latest["_file"], "ceiling": level,
                    "milestone": latest.get("milestone"),
                    "text": (f"dated record `{latest['_file']}` **{outcome.upper()}**; claim ceiling: "
                             f"{level} — filed by hand from run annotations, because the job has written "
                             "nothing into `docs/evidence/app/`; a hand-filed record is a reading of what "
                             "the job said, never a job result of its own")}
        return {"available": False, "light": "grey", "status": "no record",
                "text": "**no record filed** — the `windows app` workflow has not filed an "
                        "evidence record on this history, and no dated record beside it claims one "
                        "either, so `app/` has no hosted result to point at (ceiling: E1 unproven)"}
    newest = found[0]
    status = str(newest.get("status") or "unknown")
    tests = newest.get("tests") or {}
    ceiling = str(newest.get("maximum_claim") or "no claim recorded")
    tally = ""
    if isinstance(tests.get("executed"), int):
        tally = f", {tests['executed']} test(s) executed"
        if isinstance(tests.get("passed"), int):
            tally += f" / {tests['passed']} passed"
        if isinstance(tests.get("failed"), int):
            tally += f" / {tests['failed']} failed"
    light = {"passed": "green", "failed": "red", "blocked": "amber",
             "not_run": "grey"}.get(status, "amber")
    return {"available": True, "light": light, "status": status, "file": newest["_file"],
            "tally": tally, "ceiling": ceiling, "milestone": newest.get("milestone"),
            "text": (f"record `{newest.get('run_id') or newest.get('generated_at')}` "
                     f"**{status.upper()}**{tally}; claim ceiling: {ceiling}")}


# ---------------------------------------------------------------- the model
def weight_of(milestone: dict) -> float:
    """The scope proxy: how many objective criteria completion was defined as."""
    return float(len(milestone.get("acceptance") or []))


def credit_of(milestone: dict) -> float:
    """Earned weight.  Complete earns everything; partial only what the data states."""
    state = milestone.get("state")
    criteria = len(milestone.get("acceptance") or [])
    if state == COMPLETE:
        return float(criteria)
    met = milestone.get("criteria_met")
    if isinstance(met, int) and not isinstance(met, bool) and criteria:
        return weight_of(milestone) * (met / criteria)
    return 0.0


def compute(data: dict) -> dict:
    """The whole model, as plain JSON-serialisable arithmetic anyone can re-run."""
    problems = validate(data)
    if problems:
        raise CompletionError("; ".join(problems))
    milestones = data["milestones"]
    total_weight = sum(weight_of(m) for m in milestones)
    earned_weight = sum(credit_of(m) for m in milestones)
    if total_weight <= 0:
        raise CompletionError("the roadmap carries no acceptance criteria at all")
    if not 0 <= earned_weight <= total_weight:
        raise CompletionError(f"earned weight {earned_weight} escaped 0..{total_weight}")

    complete = [m["id"] for m in milestones if m["state"] == COMPLETE]
    in_progress = [m["id"] for m in milestones if m["state"] == "in_progress"]
    blocked = [m["id"] for m in milestones if m["state"] == "blocked"]
    not_started = [m["id"] for m in milestones if m["state"] == "not_started"]
    partial = [m["id"] for m in milestones
                if m["state"] != COMPLETE and isinstance(m.get("criteria_met"), int)
                and m["criteria_met"] > 0]
    levels: dict[str, dict] = {}
    for milestone in milestones:
        level = f"L{milestone.get('level')}"
        bucket = levels.setdefault(level, {"total": 0, "complete": 0, "weight": 0.0,
                                           "earned": 0.0})
        bucket["total"] += 1
        bucket["weight"] += weight_of(milestone)
        bucket["earned"] += credit_of(milestone)
        if milestone["state"] == COMPLETE:
            bucket["complete"] += 1
    gating = [m for m in milestones if m.get("release_gating")]
    gating_complete = [m for m in gating if m["state"] == COMPLETE]
    destination = str(((data.get("product") or {}).get("destination") or {}).get("milestone"))
    by_id = {m["id"]: m for m in milestones}
    percent = 100.0 * earned_weight / total_weight
    if percent > 100.0 or percent < 0.0:
        raise CompletionError(f"completion {percent}% is outside 0..100")
    return {
        "percent": round(percent, 1),
        "percent_by_count": round(100.0 * len(complete) / len(milestones), 1),
        "agreement_points": round(abs(percent - 100.0 * len(complete) / len(milestones)), 1),
        "weighting": {
            "rule": "weight = number of acceptance criteria in the canonical roadmap",
            "earned": "full weight when state is complete; otherwise only criteria_met, if declared",
            "total_weight": total_weight,
            "earned_weight": earned_weight,
            "milestones": len(milestones),
        },
        "counts": {"total": len(milestones), "complete": len(complete),
                   "in_progress": len(in_progress), "blocked": len(blocked),
                   "not_started": len(not_started),
                   "workstreams": len(data.get("workstreams") or [])},
        "milestones": {"complete": complete, "in_progress": in_progress,
                       "blocked": blocked, "not_started": not_started,
                       "partial_credit": partial},
        "levels": {k: dict(levels[k], percent=round(100.0 * levels[k]["earned"] / levels[k]["weight"], 1))
                   for k in sorted(levels)},
        "release_gating": {"total": len(gating), "complete": len(gating_complete),
                           "outstanding": [m["id"] for m in gating if m["state"] != COMPLETE]},
        "destination": {"id": destination,
                        "title": (by_id.get(destination) or {}).get("title", ""),
                        "state": (by_id.get(destination) or {}).get("state", "unknown")},
        "criteria": {"total": int(sum(weight_of(m) for m in milestones)),
                     "complete": int(sum(weight_of(m) for m in milestones
                                         if m["state"] == COMPLETE))},
        "roadmap_version": data.get("document_version"),
        "roadmap_updated": data.get("updated"),
        "product_version": data.get("_product_version"),
    }


def verified_at(records: dict) -> dict:
    """The stamp: the newest committed record, and the commit it ran at.

    Deliberately *not* ``git log -1`` and not the clock.  A README that recorded "the
    SHA at the moment somebody regenerated it" would change on every run, which would
    make the automation commit a diff every time and make the figure unverifiable
    after the fact.  The record is the evidence, so the record is the stamp.
    """
    usable = [r for r in records.values() if r.get("date") and r.get("commit")]
    if not usable:
        return {"date": "no record", "commit": "no record", "gates": 0,
                "result": "no record", "summary": ""}
    newest = max(usable, key=lambda r: (str(r["date"]), str(r.get("gate", ""))))
    return {"date": str(newest["date"]),
            "commit": str(newest["commit"]),
            "short": str(newest["commit"])[:7],
            "gate": str(newest.get("gate", "")),
            "result": str(newest.get("result", "")),
            "dirty": bool(newest.get("dirty")),
            "summary": str(newest.get("summary", "")),
            "gates": len(records),
            "passed": sum(1 for r in usable if r.get("result") == "passed")}


# ---------------------------------------------------------------- release state
PUBLISH_JOB = "publish release assets"
# The workflow whose `on.push.tags` filter decides whether a tag push publishes anything: the one
# place in the repository that states what a release tag is, and therefore the file `publish_tag_globs`
# reads instead of restating. `Path` division below is why it is stored as a plain string.
PUBLISH_WORKFLOW = ".github/workflows/build.yml"


def publish_tag_globs(root: Path | None = None) -> list | None:
    """The tag patterns that publish, read out of the workflow that defines them — or `None`.

    `release_state` has to decide which of a checkout's tags are *release* tags, and this
    repository already answers that question in exactly one place: `.github/workflows/build.yml`,
    whose `on.push.tags` filter is what decides whether a tag push runs the publish job at all.
    Restating the patterns here would create a second opinion that can drift from the first — the
    day someone widens the trigger, the dashboard would keep calling a new release tag "not
    release-shaped". A checkout where the file, the key, or the shape cannot be read returns
    `None`, and the row then says classification did not happen rather than assuming every tag
    counts (which is what this function did before `recovery-*` tags existed and started appearing
    on the release-readiness line).
    """
    path = (root or ROOT) / PUBLISH_WORKFLOW
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    push = re.search(r"(?m)^\s{2}push:\s*$", text)
    if push is None:
        return None
    tail = text[push.end(): push.end() + 600]
    line = re.search(r"^\s+tags:\s*\[([^\]]*)\]", tail, re.M)
    if line is None:
        return None
    globs = [item.strip().strip("\"'") for item in line.group(1).split(",")]
    globs = [item for item in globs if item]
    return globs or None


def _is_release_tag(name: str, globs) -> bool:
    """Whether `name` matches a publishing pattern, or is treated as one because nothing said."""
    if not globs:
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in globs)


def tag_facts(root: Path | None = None) -> dict:
    """What this checkout's tag store actually says, or why it cannot be asked.

    A release tag is a *fact about history*, not a fact about publication: a tag can exist
    against a commit that was later superseded, and PC5 has done exactly that. The answer is
    therefore three-valued per tag — present, and either on this history or not — and
    `unavailable` when git cannot be asked at all, which is reported as such rather than as
    "no tag exists".

    Three-valued *per tag* is not the whole question, though. Campaign 31 pushed `recovery-*`
    tags as immutable restore points, and the row began naming them where a reader looks for
    releases. Every tag is still reported — hiding one would be worse than mislabelling the
    line — but the release-shaped ones are listed separately from the ones the publish trigger
    would never act on.
    """
    root = root or ROOT

    def git(*args: str):
        try:
            return subprocess.run(("git", "-C", str(root)) + args, capture_output=True,
                                  text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None

    listed = git("tag", "--list", "--format=%(refname:short)\t%(objectname:short)")
    if listed is None or listed.returncode != 0:
        return {"available": False, "names": [], "on_history": [], "off_history": [],
                "reason": "git could not be asked about this checkout"}
    globs = publish_tag_globs(root)
    names, on, off = [], [], []
    release_on, release_off, other = [], [], []
    for row in listed.stdout.splitlines():
        name, _, sha = row.partition("\t")
        name, sha = name.strip(), sha.strip()
        if not name:
            continue
        names.append(name)
        ancestor = git("merge-base", "--is-ancestor", sha, "HEAD")
        if ancestor is None:
            continue
        entry = f"{name} at `{sha[:7]}`"
        (on if ancestor.returncode == 0 else off).append(entry)
        if _is_release_tag(name, globs):
            (release_on if ancestor.returncode == 0 else release_off).append(entry)
        else:
            other.append(name)
    return {"available": True, "names": names, "on_history": on, "off_history": off,
            "release_on_history": release_on, "release_off_history": release_off,
            "other": other, "globs": globs or [], "classified": bool(globs), "reason": ""}


def publication_facts(root: Path | None = None) -> dict:
    """Whether a release was published, read from the filed CI record that would have done it.

    The publish job is the only mechanism PC5 has for putting assets on a release, so its
    recorded conclusion is the evidence — and when no record has been filed, the state is
    `unknown`, not `False`. A hardcoded "nothing published" reads as a verified negative and
    is not one: it would stay true-looking even after the day a release does happen.
    """
    runs = hosted_runs(root)
    if not runs:
        return {"state": "unknown", "run_id": None, "conclusion": None,
                "reason": "no hosted CI record has been filed, so no publish job has been read"}
    # Not just the newest record: the newest record that *could* observe publication.
    # `windows app` has no publish job, so as soon as one of its runs became the most recently filed record
    # (it happens minutes after any app-touching push, because the workflow is fast), this row degraded from
    # "nothing published: the `publish release assets` job in run N was `skipped`" to "publication unknown",
    # which is a weaker statement about the same world and a false one about the tool -- the job had been
    # read, in a build record sitting in the same directory. The loop walks the filed records newest-first
    # and stops at the first one that holds the job; the fallback keeps the verified negative out of the
    # sentence, as it always has.
    newest = runs[0]
    for record in runs:
        for job in record.get("jobs") or []:
            if str(job.get("name", "")) != PUBLISH_JOB:
                continue
            conclusion = str(job.get("conclusion") or "unknown")
            assets = job.get("assets")
            detail = f"the `{PUBLISH_JOB}` job in run `{record.get('run_id')}` was `{conclusion}`"
            if isinstance(assets, int):
                detail += f" with {assets} asset(s)"
            return {"state": "published" if conclusion == "success" else "not published",
                    "run_id": record.get("run_id"), "conclusion": conclusion, "assets": assets,
                    "reason": detail}
    return {"state": "unknown", "run_id": newest.get("run_id"), "conclusion": None,
            "reason": f"{len(runs)} filed record(s), none of them naming a `{PUBLISH_JOB}` job, so "
                      f"publication was never observed by this tool"}


def release_tags_line(tags: dict) -> str:
    """The ambient tag census, as one sentence — for the live report, never for a generated row.

    Kept as a function of its own because the *content* is worth having: a recovery anchor beside a
    release tag in the same `git tag --list` output is the confusion that made this sentence
    necessary, and a row that silently drops a tag is a row that can also hide one.  What changed in
    §127 is only where the sentence is allowed to appear.
    """
    if not tags["available"]:
        return f"tags {tags['reason'].lower()}"
    if not tags["names"]:
        return "no tag in this checkout"
    on_list = tags.get("release_on_history", tags["on_history"])
    off_list = tags.get("release_off_history", tags["off_history"])
    other = tags.get("other") or []
    line = f"{len(tags['names'])} tag(s) here, " + (
        f"{len(on_list) + len(off_list)} release-shaped: " if tags.get("classified") else
        "release shapes not classified (`build.yml` unreadable here), so all are listed: ") + (
        ", ".join(on_list) if on_list else
        "none on this history" + (f" ({', '.join(off_list)})" if off_list else ""))
    if other:
        line += f"; {len(other)} tag(s) outside the publish globs are not release evidence"
    return line


def release_state(data: dict, root: Path | None = None) -> dict:
    """Publication and readiness as three derived facts, never one assumed flag.

    ``M1b`` is the release milestone in the graph, so *readiness* comes from it. *Tag* and
    *publication* are independent observations: a tag can point off this history, and the
    publish job can be skipped while a release page exists. The earlier version of this
    function returned ``published: False`` with the note "no tag exists on this history", which
    was false in both halves -- ``pc5-0.1.0`` exists, at a commit that is not an ancestor of
    ``main`` -- and a stale certainty is worse than an admitted unknown, because it is
    quotable. See debt D-6 in ``docs/TRANSFORMATION_BASELINE.md``.
    """
    by_id = {m["id"]: m for m in data["milestones"]}
    m1b = by_id.get("M1b") or {}
    state = m1b.get("state", "unknown")
    tags, published = tag_facts(root), publication_facts(root)
    if published["state"] == "published":
        note = f"published: {published['reason']}"
    elif published["state"] == "not published":
        note = f"nothing published: {published['reason']}"
    else:
        note = f"publication unknown: {published['reason']}"
    # The tag census is deliberately NOT part of `note`, and therefore not part of any generated
    # row.  It was, and that made a committed document a function of the clone that rendered it:
    # `git tag --list` reads refs, and refs are not tree content.  Measured at `82e64bfa3`, the
    # clause read "4 tag(s) here, 3 tag(s) outside the publish globs"; a recovery anchor was
    # created 20 seconds after that head's run checked out; the run's `Host tool tests` leg stayed
    # green and its later `make check` legs went red on `test_the_shipped_repository_is_clean` and
    # `test_the_shipped_page_is_current` — two verdicts for one commit, inside one job, because a
    # gate was reading the environment.  The same 3 failures reproduce in this sandbox with no tree
    # change at all, by `git tag` alone (docs/TEST_RESULTS.md §127).  The census is not hidden: it
    # moved to `tools/completion.py tags`, where it is labelled as a statement about a clone and
    # cannot be pasted into a document that claims to describe a commit.
    ambient = release_tags_line(tags)
    return {"milestone": "M1b",
            "state": state,
            "ready": state == COMPLETE,
            "criteria": len(m1b.get("acceptance") or []),
            "blocker": str(m1b.get("blocker") or ""),
            "published": {"published": True, "not published": False}.get(published["state"]),
            "publication": published["state"],
            "tags": tags,
            # `note` is what a generated row prints, so it is a function of the tree; `ambient` is the
            # same clone's ref census, printed by `tools/completion.py tags` and by nothing that gets
            # committed. Two fields, two contracts, one line of code each — see §127.
            "note": note,
            "ambient": ambient}


# ---------------------------------------------------------------- rendering
def _row(label: str, value: str) -> str:
    return f"| **{label}** | {value} |"


def markdown(model: dict, stamp: dict, release: dict, hosted: dict | None = None,
             root: Path | None = None) -> str:
    """The generated block.  Numbers live here and nowhere else in the README.

    `root` is threaded to `app_summary` so a caller generating against a temporary tree sees
    that tree's evidence, exactly as the CI-record reader does; the default is this checkout.
    """
    counts = model["counts"]
    lines = ["<!-- pc5:completion:begin -->"]
    lines.append(f"**{model['percent']}% of PC5's declared scope is complete and evidenced.** "
                 f"{counts['complete']} of {counts['total']} milestones are `complete` "
                 f"({model['percent_by_count']}% counted by milestone), "
                 f"{model['criteria']['complete']} of {model['criteria']['total']} acceptance "
                 f"criteria are met, and the destination `{model['destination']['id']}` is "
                 f"**{model['destination']['state'].upper().replace('_', ' ')}**.")
    lines.append("")
    lines.append("| Measure | Value |")
    lines.append("|---|---|")
    lines.append(_row("Overall completion", f"**{model['percent']}%** — criteria-weighted"))
    lines.append(_row("Same figure by milestone count", f"{model['percent_by_count']}% "
                       f"(the two models agree within {model['agreement_points']} points)"))
    lines.append(_row("Earned weight / total weight",
                      f"{model['weighting']['earned_weight']:g} / "
                      f"{model['weighting']['total_weight']:g}"))
    lines.append(_row("Milestones complete", f"{counts['complete']} of {counts['total']} in "
                      f"{counts['workstreams']} workstreams"))
    lines.append(_row("Current milestone", ", ".join(f"`{m}`" for m in model["milestones"]["in_progress"])
                      or "none `in_progress`"))
    lines.append(_row("Remaining", f"{counts['not_started']} not started, {counts['blocked']} "
                      f"blocked, {counts['in_progress']} in progress"))
    levels = model["levels"]
    lines.append(_row("By level of the hierarchy", " · ".join(
        f"`{level}` {bucket['percent']}%" for level, bucket in sorted(levels.items()))
        + " — the low levels are the ones with evidence, the top levels have none yet"))
    gating = model["release_gating"]
    lines.append(_row("Release-gating milestones", f"{gating['complete']} of {gating['total']} "
                      f"complete; outstanding: " + ", ".join(f"`{m}`" for m in gating["outstanding"])))
    lines.append(_row("Partial credit", "excluded — " + (
        f"{len(model['milestones']['partial_credit'])} milestone(s) declare"
        " `criteria_met`"
        if model["milestones"]["partial_credit"] else
        "no milestone declares `criteria_met`, so in-progress work counts 0")))
    hosted = hosted if hosted is not None else hosted_summary()
    app = app_summary(root)
    lines.append(_row("Windows application", app["text"]))
    lines.append(_row("Hosted CI", hosted["text"] + (
        f" · {hosted['skipped_note']}" if hosted.get("skipped_note") else "")))
    lines.append(_row("Release readiness", f"`{release['milestone']}` "
                      f"**{release['state'].upper().replace('_', ' ')}** — "
                      f"{release['criteria']} acceptance criteria outstanding "
                      f"({release.get('note', '')})"))
    lines.append(_row("Last verified", f"{stamp['date']} — `{stamp['gate']}` recorded "
                      f"**{stamp['result']}** at `{stamp['short'] if stamp.get('short') else 'no record'}` "
                      f"({stamp['passed']}/{stamp['gates']} committed gate records passed)"))
    lines.append("")
    lines.append("One number, one formula, one source: `python3 tools/completion.py model` "
                 "reprints this calculation from `docs/architecture/roadmap.json` and the records "
                 "under `docs/evidence/validation/`, and `python3 tools/completion.py check` fails "
                 "if a milestone id is duplicated, a weight is undefined, an in-progress fraction "
                 "is invented, or a percentage is typed into prose instead of generated here.")
    lines.append("<!-- pc5:completion:end -->")
    return "\n".join(lines)


# ---------------------------------------------------------------- automation core
def triage(paths: list[str]) -> tuple[str, ...]:
    """Which kinds of truth a merged diff could have changed.

    Empty means "nothing a dashboard may claim has moved", and the automation then
    produces no commit.  The categories mirror the sources this model reads, not the
    directories a reviewer happens to like.
    """
    hit: set[str] = set()
    for path in paths:
        # `lstrip("./")` would be a bug here, not a shortcut: it strips *characters*, so
        # ".github/workflows/build.yml" loses its leading dot and stops matching the
        # prefix it is supposed to be classified by.  A dotfile path is exactly the kind
        # of path a pipeline change lives at.
        normalised = path.strip()
        while normalised.startswith("./"):
            normalised = normalised[2:]
        if not normalised:
            continue
        for category, prefixes in SIGNIFICANT.items():
            if normalised.startswith(prefixes):
                hit.add(category)
    return tuple(sorted(hit))


def parse_paths(text: str) -> list[str]:
    """Accept a newline- or NUL-separated path list, and ignore anything blank."""
    parts = re.split(r"[\n\0]+", text or "")
    return [p.strip() for p in parts if p.strip()]


def decide(conclusion: str, categories: tuple[str, ...], changed: bool) -> dict:
    """The whole automation policy, as one pure function the tests can pin.

    A verification that did not succeed cannot publish an update -- not even a
    "honest" one, because a red run says nothing about what the current figure should
    be.  A green run with nothing significant to re-read does no work.  And a green
    run whose regeneration produced no diff commits nothing, which is what keeps the
    pipeline from churning the README on merges that changed no claim.
    """
    reason = ""
    if conclusion != "success":
        action, reason = "refuse", (f"verification concluded {conclusion!r}; an unverified "
                                   f"progress update is never published")
    elif not categories:
        action, reason = "noop", "no source, evidence, roadmap, pipeline or test path changed"
    elif not changed:
        action, reason = "noop", "regenerated figures and blocks are byte-identical"
    else:
        action = "commit"
        reason = "changed categories: " + ", ".join(categories)
    return {"action": action, "reason": reason, "categories": list(categories),
            "conclusion": conclusion}


SUMMARY = ("overall completion {percent}% ({complete}/{total} milestones, "
           "{criteria_done}/{criteria_total} acceptance criteria); "
           "current {current}; release {release_state}; verified {verified} at {commit}")


def summary_line(model: dict, stamp: dict, release: dict) -> str:
    counts = model["counts"]
    return SUMMARY.format(
        percent=model["percent"], complete=counts["complete"], total=counts["total"],
        criteria_done=model["criteria"]["complete"], criteria_total=model["criteria"]["total"],
        current=", ".join(model["milestones"]["in_progress"]) or "none",
        release_state=release["state"],
        verified=stamp["date"], commit=stamp.get("short", "no record"))


# ---------------------------------------------------------------- command line
def _product_version(root: Path) -> str:
    try:
        text = (root / "Makefile").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    match = re.search(r"^VERSION\s*[?:]?=\s*(\S+)\s*$", text, re.MULTILINE)
    return match.group(1) if match else "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("model", "check", "markdown", "summary", "triage",
                                    "tags"))
    parser.add_argument("--root", default=None, help="read a different repository (tests)")
    parser.add_argument("--roadmap", default=None, help="explicit roadmap.json path")
    parser.add_argument("--records", default=None, help="explicit validation record directory")
    parser.add_argument("--paths-file", default=None,
                        help="for triage: a file of changed paths, or - for stdin")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else ROOT

    if args.command == "tags":
        # Live output only. The framing is the point of the subcommand: without it, this is a list of
        # tag names in a terminal, and with it a reader knows they are looking at *their* clone.
        facts = tag_facts(root)
        globs = ", ".join(f"`{g}`" for g in (facts.get("globs") or [])) or "none readable"
        on = len(facts.get("release_on_history") or [])
        off = len(facts.get("release_off_history") or [])
        print("RELEASE TAGS — ambient refs in this clone, not tree content, and never part of a "
              "generated row (docs/TEST_RESULTS.md §127)")
        print(f"  {release_tags_line(facts)}")
        print(f"  publish globs: {globs}")
        print(f"  therefore release-shaped here: {on} on this history, {off} off it")
        return 0 if facts["available"] else 1

    roadmap = Path(args.roadmap) if args.roadmap else root / "docs/architecture/roadmap.json"
    records_dir = Path(args.records) if args.records else root / "docs/evidence/validation"
    try:
        data = load_roadmap(roadmap)
    except CompletionError as exc:
        print(f"completion: {exc}", file=sys.stderr)
        return 2
    if args.root:
        data["_product_version"] = _product_version(root)
    if args.command == "triage":
        raw = sys.stdin.read() if args.paths_file in (None, "-") else Path(args.paths_file).read_text()
        categories = triage(parse_paths(raw))
        print(json.dumps(list(categories)) if args.json else (",".join(categories) or "none"))
        return 0 if categories else 3
    try:
        model = compute(data)
    except CompletionError as exc:
        print(f"completion: {exc}", file=sys.stderr)
        return 2
    stamp = verified_at(load_records(records_dir))
    release = release_state(data, root)
    if args.command == "check":
        problems = validate(data)
        for problem in problems:
            print(f"[FAIL] {problem}")
        print(f"COMPLETION OK: {model['percent']}% from {model['counts']['total']} milestones, "
              f"{model['criteria']['total']} acceptance criteria, "
              f"{stamp['gates']} verification record(s)")
        return 1 if problems else 0
    if args.command == "markdown":
        print(markdown(model, stamp, release))
    elif args.command == "summary":
        print(summary_line(model, stamp, release))
    else:
        model["verified_at"] = stamp
        model["release"] = release
        print(json.dumps(model, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
