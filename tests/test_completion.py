"""The progress figure has to be arithmetic, and the automation has to refuse.

Three obligations, each tested from the failing side:

  * **The percentage is derived.**  It is re-computed here straight out of
    `docs/architecture/roadmap.json` with independent arithmetic, so a bug in
    `tools/completion.py` cannot quietly move the headline number, and so a README
    that disagrees with the model is a test failure rather than a marketing choice.
  * **Nothing is invented.**  No partial credit without a recorded criterion, no
    promotion of a merge into a verification, no hosted status without a filed record,
    no figure that says something its own generated text does not.
  * **The maintenance cannot lie or loop.**  A failed, cancelled or absent verification
    produces no update; a green run whose regeneration changed nothing produces no
    commit; and the workflow's own contract -- least privilege, no cron churn, a guard
    against reacting to its own commits -- is asserted against the file that runs.
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import completion as C  # noqa: E402
import presentation as P  # noqa: E402
import progress_record as R  # noqa: E402

SVG_NS = "{http://www.w3.org/2000/svg}"
WORKFLOW = REPO / ".github/workflows/progress.yml"


def roadmap() -> dict:
    return json.loads((REPO / "docs/architecture/roadmap.json").read_text(encoding="utf-8"))


def independent_percent(data: dict) -> float:
    """The same arithmetic, written again on purpose.

    If `compute()` ever credits a milestone that is not `complete`, or weights a
    milestone by something other than its declared acceptance criteria, this function
    disagrees and the headline figure test fails.  Two implementations that were not
    written together are cheaper than an audit of one.
    """
    total = earned = 0.0
    for milestone in data["milestones"]:
        weight = float(len(milestone.get("acceptance") or []))
        total += weight
        if milestone.get("state") == "complete":
            earned += weight
    return round(100.0 * earned / total, 1)


@contextmanager
def redirected(root: Path):
    """Point the generator at a fixture tree instead of the real repository."""
    saved = (P.README, P.ASSETS)
    P.README = root / "README.md"
    P.ASSETS = root / "docs/assets"
    try:
        yield
    finally:
        P.README, P.ASSETS = saved


def fixture_tree(keep: tuple[str, ...] = ()) -> Path:
    """A temporary README + assets pair, with the real docs symlinked for link checks."""
    tmp = Path(tempfile.mkdtemp())
    (tmp / "docs").mkdir()
    for entry in (REPO / "docs").iterdir():
        if entry.name == "assets" or entry.name in keep:
            continue
        (tmp / "docs" / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
    for name in ("CONTRIBUTING.md", "LICENSE", "requirements-harness.txt", "ci"):
        (tmp / name).symlink_to(REPO / name, target_is_directory=(REPO / name).is_dir())
    (tmp / "docs/assets").mkdir()
    for name, body in P.rendered(roadmap()).items():
        (tmp / "docs/assets" / name).write_text(body, encoding="utf-8")
    (tmp / "README.md").write_text((REPO / "README.md").read_text(encoding="utf-8"),
                                   encoding="utf-8")
    return tmp


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.data = roadmap()
        self.model = C.compute(self.data)

    def test_matches_an_independent_recomputation(self):
        self.assertEqual(self.model["percent"], independent_percent(self.data))

    def test_the_real_repository_needs_no_refusal(self):
        self.assertEqual(C.validate(self.data), [])

    def test_percent_is_inside_its_bounds(self):
        self.assertGreaterEqual(self.model["percent"], 0.0)
        self.assertLessEqual(self.model["percent"], 100.0)

    def test_a_complete_milestone_is_required_for_credit(self):
        """Nothing here can be earned by code existing, or by a merge landing."""
        downgraded = copy.deepcopy(self.data)
        for milestone in downgraded["milestones"]:
            if milestone["state"] == "complete":
                milestone["state"] = "in_progress"
        model = C.compute(downgraded)
        self.assertEqual(model["percent"], 0.0)
        self.assertEqual(model["weighting"]["earned_weight"], 0.0)

    def test_partial_credit_is_refused_without_a_record(self):
        self.assertEqual(self.model["milestones"]["partial_credit"], [])
        earned = self.model["weighting"]["earned_weight"]
        by_complete = sum(len(m.get("acceptance") or []) for m in self.data["milestones"]
                          if m["state"] == "complete")
        self.assertEqual(earned, float(by_complete))

    def test_a_declared_criterion_is_credited_exactly(self):
        """A declared `criteria_met` of n earns exactly n, and nothing else moves.

        The milestone is chosen from the data rather than named, so this test is about
        the rule and not about which milestone happens to be open today.
        """
        candidates = [m["id"] for m in self.data["milestones"] if m["state"] == "in_progress"]
        if not candidates:
            self.skipTest("no in-progress milestone to declare a fraction on")
        target = candidates[0]
        data = copy.deepcopy(self.data)
        for milestone in data["milestones"]:
            if milestone["id"] == target:
                milestone["criteria_met"] = 2
                self.assertEqual(milestone["state"], "in_progress")
        model = C.compute(data)
        # contribution = (criteria_met / weight) * weight, so the earned weight grows by
        # exactly the declared count -- one criterion recorded, one criterion counted
        self.assertAlmostEqual(model["weighting"]["earned_weight"]
                               - self.model["weighting"]["earned_weight"], 2.0)
        self.assertEqual(model["milestones"]["partial_credit"], [target])
        self.assertEqual(model["counts"], self.model["counts"],
                         "declaring a fraction must not change a single state count")

    def test_two_models_agree_so_weighting_is_not_the_story(self):
        """The figure is not an artefact of the weight choice: say so with a number."""
        self.assertLessEqual(self.model["agreement_points"], 5.0)

    def test_the_model_is_deterministic(self):
        self.assertEqual(C.compute(self.data), self.model)

    def test_no_clock_and_no_git_state_enters_the_model(self):
        """Re-running must not change the answer, or the automation churns every hour."""
        first = io.StringIO()
        with redirect_stdout(first):
            self.assertEqual(C.main(["model", "--root", str(REPO)]), 0)
        second = io.StringIO()
        with redirect_stdout(second):
            self.assertEqual(C.main(["model", "--root", str(REPO)]), 0)
        self.assertEqual(first.getvalue(), second.getvalue())

    # ---- refusals: the data has to be able to make the generator stop
    def test_a_duplicated_milestone_is_refused(self):
        data = copy.deepcopy(self.data)
        data["milestones"].append(copy.deepcopy(data["milestones"][0]))
        with self.assertRaises(C.CompletionError) as caught:
            C.compute(data)
        self.assertIn("duplicated", str(caught.exception))

    def test_a_milestone_without_criteria_cannot_be_weighted(self):
        data = copy.deepcopy(self.data)
        data["milestones"][0]["acceptance"] = []
        with self.assertRaises(C.CompletionError):
            C.compute(data)
        self.assertTrue(any("weight is undefined" in problem for problem in C.validate(data)))

    def test_an_unknown_state_is_refused_not_rounded(self):
        data = copy.deepcopy(self.data)
        data["milestones"][0]["state"] = "mostly_done"
        self.assertTrue(any("state" in problem for problem in C.validate(data)))

    def test_complete_without_evidence_is_refused(self):
        """`complete` means evidenced here; a bare claim of completion is data corruption."""
        data = copy.deepcopy(self.data)
        for milestone in data["milestones"]:
            if milestone["state"] == "complete":
                milestone["evidence"] = []
                break
        self.assertTrue(any("no evidence filed" in problem for problem in C.validate(data)))

    def test_an_overstated_criterion_count_is_refused(self):
        data = copy.deepcopy(self.data)
        target = data["milestones"][0]
        target["criteria_met"] = len(target["acceptance"]) + 3
        self.assertTrue(any("outside" in problem for problem in C.validate(data)))

    def test_the_missing_file_fails_loudly(self):
        with self.assertRaises(C.CompletionError):
            C.load_roadmap(Path(tempfile.mkdtemp()) / "absent.json")


class StampTests(unittest.TestCase):
    def test_the_stamp_is_a_record_not_a_clock(self):
        stamp = C.verified_at(C.load_records())
        self.assertRegex(stamp["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(stamp["short"], r"^[0-9a-f]{7}$")
        self.assertGreater(stamp["gates"], 0)

    def test_the_newest_record_for_a_gate_wins_not_the_last_filename(self):
        """Two files, one gate: the stamp follows the evidence, not alphabetical order.

        A record named `a-late.json` must not lose to `verify.json` because of spelling --
        nor win because of it.  The directory is append-only history, so this is the
        ordinary case, not a curiosity.
        """
        tmp = Path(tempfile.mkdtemp())
        base = {"schema": "pc5.validation/1", "gate": "verify", "result": "passed",
                "checks": 11, "commit": "86b862f0000000000000000000000000000000", "date": "2026-11-23"}
        (tmp / "verify.json").write_text(json.dumps(base), encoding="utf-8")
        newer = dict(base, date="2026-12-01", checks=13, commit="abcdef1000000000000000000000000000000")
        (tmp / "a-earlier-filename-later-date.json").write_text(json.dumps(newer), encoding="utf-8")
        records = C.load_records(tmp)
        self.assertEqual(len(records), 1, "one gate, one record")
        self.assertEqual(C.verified_at(records)["date"], "2026-12-01")
        self.assertEqual(records["verify"]["_file"],
                         "docs/evidence/validation/a-earlier-filename-later-date.json")

    def test_the_figure_and_the_model_share_one_reader(self):
        """`presentation.load_records` is the model's reader, not a copy of it.

        The dashboard used to have its own: same directory, same schema filter, a
        different tie-break.  Pinning the delegation is what stops it coming back.
        """
        tmp = Path(tempfile.mkdtemp())
        base = {"schema": "pc5.validation/1", "gate": "iso", "result": "passed",
                "commit": "ccccccc00000000000000000000000000000000", "date": "2026-10-01",
                "checks": {"passed": 6, "total": 6}}
        (tmp / "a-old.json").write_text(json.dumps(base), encoding="utf-8")
        (tmp / "zz-newer.json").write_text(json.dumps(dict(base, date="2026-11-05")),
                                           encoding="utf-8")
        self.assertEqual(P.load_records(tmp), C.load_records(tmp))
        self.assertEqual(C.verified_at(P.load_records(tmp))["date"], "2026-11-05")

    def test_a_malformed_tally_cannot_crash_a_stat_card(self):
        """`checks` is a dict of counts or it is nothing; the generator never raises."""
        record = {"schema": "pc5.validation/1", "gate": "verify", "result": "passed",
                  "checks": 12, "date": "2026-11-27", "commit": "1" * 40}
        text, _colour = P.record_line({"verify": record}, "verify")
        self.assertIn("PASSED", text.upper())
        self.assertNotIn("12", text)

    def test_no_records_says_so_instead_of_defaulting_to_today(self):
        stamp = C.verified_at({})
        self.assertEqual(stamp["date"], "no record")
        self.assertEqual(stamp["gates"], 0)

    def test_the_hosted_row_reads_the_filed_record(self):
        hosted = C.hosted_summary()
        self.assertTrue(hosted["available"], "the repository files no hosted run record")
        self.assertEqual(hosted["conclusion"], "success")
        self.assertIn("host tests", hosted["text"])

    def test_a_recorded_failure_is_reported_as_a_failure(self):
        """No promotion, ever: the worst conclusion has to reach the README verbatim."""
        tmp = Path(tempfile.mkdtemp())
        (tmp / "docs" / "evidence" / "ci").mkdir(parents=True)
        record = {
            "schema": "pc5.ci/1", "run_id": 1, "head_sha": "0123456789abcdef",
            "conclusion": "cancelled", "completed_at": "2026-11-26T00:00:00Z",
        }
        (tmp / "docs/evidence/ci/1.json").write_text(json.dumps(record), encoding="utf-8")
        hosted = C.hosted_summary(tmp)
        self.assertEqual(hosted["light"], "amber")
        self.assertIn("CANCELLED", hosted["text"])
        self.assertNotIn("SUCCESS", hosted["text"])

    def test_an_absent_directory_is_an_absent_claim(self):
        hosted = C.hosted_summary(Path(tempfile.mkdtemp()))
        self.assertFalse(hosted["available"])
        self.assertIn("no hosted record", hosted["text"])



class AppRowTests(unittest.TestCase):
    """The `Windows application` row, which had outlived the fact it described.

    The row is generated, and the generator only ever read `docs/evidence/app/` — the channel the
    `windows app` job writes into from a run that can commit. A pull-request run cannot commit, so that
    directory stayed empty while hosted results were being filed by hand under `docs/evidence/`, and the
    README went on printing "`app/` is source that has never been built on Windows" over a build that had
    succeeded. These tests pin the fallback, the precedence, and the refusal to let a hand-read record
    masquerade as a job result.
    """

    @staticmethod
    def _app_record(**over):
        rec = {"schema": C.APP_SCHEMA, "run_id": 424242, "status": "passed",
               "generated_at": "2026-11-29T00:00:00Z", "tests": {"executed": 54, "passed": 54,
                                                                  "failed": 0},
               "maximum_claim": "application-builds (E1)", "milestone": "M23"}
        rec.update(over)
        return rec

    def test_the_repository_row_reads_the_dated_record(self):
        row = C.app_summary()
        self.assertTrue(row["available"], "the repository files dated app records")
        self.assertEqual("verified", row["status"].split(" ")[0],
                         "the newest dated record says the launch was verified headlessly, and the row repeats "
                         "exactly that phrase — not `passed`, not `launched and initialized`, nothing kinder")
        self.assertIn("VERIFIED HEADLESSLY", row["text"])
        self.assertIn("application-builds (E1)", row["text"],
                      "a verified launch does not move the ceiling the row prints beside it")
        self.assertEqual("amber", row["light"],
                         "verified without a window and with no record the job filed itself is not green, and it "
                         "is no longer blocked — amber is the colour of a fact that still needs a person")
        self.assertNotIn("never been built", row["text"],
                         "the row may not assert an absence the evidence directory contradicts")

    def test_a_hand_filed_record_is_never_printed_as_a_job_result(self):
        row = C.app_summary()
        # Not a keyword check: "hand" alone would survive deleting the sentence that matters, because
        # "filed by hand" and "never a job result" are two halves of one claim and the second is the gate.
        self.assertIn("docs/evidence/app/", row["text"], "the fallback has to name the channel it could not read")
        self.assertIn("filed by hand", row["text"], "and say who filed what it did read")
        self.assertIn("never a job result", row["text"],
                      "and refuse to let a reading of a run be printed as though the run had certified it")

    def test_precedence_is_the_machine_readable_channel(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "docs/evidence/app").mkdir(parents=True)
        (tmp / "docs/evidence/app/424242.json").write_text(json.dumps(self._app_record()), encoding="utf-8")
        dated = tmp / "docs/evidence/2026-11-30-app-thing"
        dated.mkdir(parents=True)
        (dated / "record.json").write_text(json.dumps({"level": "L", "outcome": "blocked"}), encoding="utf-8")
        row = C.app_summary(tmp)
        self.assertIn("PASSED", row["text"], "a record the job filed itself outranks a hand-filed one")
        self.assertNotIn("dated record", row["status"])

    def test_the_newest_ci_record_wins_by_generated_at_not_by_filename(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "docs/evidence/app").mkdir(parents=True)
        old = self._app_record(run_id=111, status="failed", generated_at="2026-01-01T00:00:00Z")
        new = self._app_record(run_id=222, status="passed", generated_at="2026-06-01T00:00:00Z")
        # deliberately adversarial names: the newest content sits in the file that sorts first
        # Adversarial on purpose: the *older* record sorts first by filename, so a generator that
        # forgets to sort picks the stale one and prints a failure the repository has outgrown.
        (tmp / "docs/evidence/app/aa.json").write_text(json.dumps(old), encoding="utf-8")
        (tmp / "docs/evidence/app/zz.json").write_text(json.dumps(new), encoding="utf-8")
        row = C.app_summary(tmp)
        self.assertIn("PASSED", row["text"], "the newest record is the repository's claim, not the first name")
        self.assertNotIn("FAILED", row["text"])

    def test_a_dated_record_must_declare_both_fields_to_count(self):
        tmp = Path(tempfile.mkdtemp())
        half = tmp / "docs/evidence/2026-11-30-app-half"
        half.mkdir(parents=True)
        (half / "record.json").write_text(json.dumps({"level": "application-builds (E1)"}), encoding="utf-8")
        row = C.app_summary(tmp)
        self.assertFalse(row["available"], "a record with no outcome states nothing and must fill nothing")
        self.assertIn("no record filed", row["text"])
        self.assertNotIn("never been built", row["text"],
                         "an empty channel is an absence of *records*, not proof that nothing was ever "
                         "built on Windows; only a scoped sentence may claim the first")

    def test_a_dated_directory_that_is_not_an_app_record_is_ignored(self):
        tmp = Path(tempfile.mkdtemp())
        other = tmp / "docs/evidence/2026-11-30-kernel-boot"
        other.mkdir(parents=True)
        (other / "record.json").write_text(json.dumps({"level": "L", "outcome": "passed"}), encoding="utf-8")
        self.assertFalse(C.app_summary(tmp)["available"],
                         "the fallback is scoped to app records; another subsystem's outcome is not this row")

    def test_the_records_own_date_outranks_the_directory_it_was_filed_under(self):
        tmp = Path(tempfile.mkdtemp())
        late_but_named_early = tmp / "docs/evidence/2026-01-01-app-late"
        early_but_named_late = tmp / "docs/evidence/2026-12-01-app-early"
        for d, date, outcome in ((late_but_named_early, "2026-12-31", "failed"),
                                 (early_but_named_late, "2026-01-02", "passed")):
            d.mkdir(parents=True)
            (d / "record.json").write_text(json.dumps({"date": date, "outcome": outcome,
                                                       "level": "application-builds (E1)"}), encoding="utf-8")
        row = C.app_summary(tmp)
        self.assertIn("FAILED", row["text"],
                      "the record dated 2026-12-31 is the newer claim even though its directory sorts "
                      "first; sorting on filenames alone would print the older `passed` over it")
        self.assertNotIn("PASSED", row["text"])

    def test_the_newest_dated_record_is_the_row_not_the_first(self):
        tmp = Path(tempfile.mkdtemp())
        for name, outcome in (("2026-11-01-app-old", "passed"), ("2026-12-01-app-new", "failed")):
            d = tmp / "docs/evidence" / name
            d.mkdir(parents=True)
            (d / "record.json").write_text(json.dumps({"level": "application-builds (E1)",
                                                       "outcome": outcome}), encoding="utf-8")
        row = C.app_summary(tmp)
        self.assertIn("FAILED", row["text"], "a later record that got worse has to reach the README")

    def test_the_readme_row_and_the_generator_agree(self):
        # The defect this class exists for was a generated block that had stopped being regenerated.
        block = (REPO / "README.md").read_text(encoding="utf-8")
        i = block.index("<!-- pc5:completion:begin -->")
        j = block.index("<!-- pc5:completion:end -->")
        row = next(l for l in block[i:j].split("\n") if l.startswith("| **Windows application**"))
        summary = C.app_summary()
        # The whole label, not its first word: `verified headlessly` is one claim and `VERIFIED` beside a row
        # that dropped the qualifier would pass a first-word check while printing something kinder than the
        # record said. The generator's `status` carries " (dated record)" as provenance, which is not part of
        # the label the row prints, so it is trimmed rather than duplicated in the expectation.
        label = summary["status"].split(" (dated")[0].upper()
        self.assertIn("**" + label + "**", row,
                      "the README's Windows application row no longer prints the status the generator "
                      "derives; a stale generated block is how `never been built` survived a green build")
        self.assertIn(summary["file"], row,
                      "and it has to name the record it read, or the row is an unsourced assertion")

class BlockTests(unittest.TestCase):
    def setUp(self):
        self.data = roadmap()
        self.block = C.markdown(C.compute(self.data), C.verified_at(C.load_records()),
                                C.release_state(self.data), C.hosted_summary())

    def test_the_block_carries_the_headline_and_its_provenance(self):
        for needle in ("Overall completion", "Milestones complete", "Current milestone",
                       "Remaining", "Release readiness", "Last verified", "Hosted CI",
                       "tools/completion.py"):
            self.assertIn(needle, self.block)

    def test_release_readiness_and_publication_are_two_different_rows(self):
        """`ready` and `published` must never collapse into one green light."""
        self.assertIn("nothing published", self.block)
        self.assertIn("BLOCKED", self.block)

    def test_partial_credit_row_states_the_refusal(self):
        self.assertIn("in-progress work counts 0", self.block)

    def test_every_number_in_the_figure_is_in_the_text(self):
        """A reader on a phone, or with images off, loses nothing.

        This is the mobile check, expressed as something a machine can verify: the
        figure is 1200 units wide, so at a 390-point viewport its type is rendered at
        roughly a third of its size, and any statistic that existed *only* in the
        picture would stop being readable.  None may.
        """
        body = P.completion_chart(self.data)
        root = ET.fromstring(body)
        numbers = set()
        for node in root.iter(SVG_NS + "text"):
            if node.text:
                numbers.update(re.findall(r"\d+(?:\.\d+)?", node.text))
        self.assertTrue(numbers)
        missing = sorted(number for number in numbers if number not in self.block)
        self.assertEqual(missing, [], f"{missing} appear only inside the figure")


class AnimationContractTests(unittest.TestCase):
    def setUp(self):
        self.data = roadmap()

    def test_no_figure_loops_or_omits_its_resting_value(self):
        for name, body in P.rendered(self.data).items():
            self.assertEqual(P.animation_problems(name, body), [], name)

    def test_a_looping_animation_is_rejected(self):
        bad = ('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
               '<rect x="0" y="0" width="4" height="4"><animate attributeName="width" '
               'from="0" to="4" dur="1s" repeatCount="indefinite"/></rect></svg>')
        self.assertTrue(P.animation_problems("x.svg", bad))

    def test_an_animation_that_disagrees_with_its_static_value_is_rejected(self):
        """The exact drift this rule exists to stop: a moving figure that lies when still."""
        bad = ('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
               '<rect x="0" y="0" width="4" height="4"><animate attributeName="width" '
               'from="0" to="9" dur="1s" fill="freeze"/></rect></svg>')
        problems = P.animation_problems("x.svg", bad)
        self.assertTrue(any("without animation" in p or "rests at" in p for p in problems),
                        problems)

    def test_figures_carry_no_script_no_style_and_no_external_reference(self):
        for name, body in P.rendered(self.data).items():
            for token in ("<script", "<style", "javascript:", "xlink:href", "url(",
                          "https://", "<image"):
                self.assertNotIn(token, body, f"{name}: {token}")

    def test_the_assets_stay_small_enough_to_be_worth_loading(self):
        total = 0
        for path in sorted(P.ASSETS.glob("*.svg")):
            size = path.stat().st_size
            total += size
            self.assertLess(size, 32 * 1024, f"{path.name} is {size} bytes")
        self.assertLess(total, 128 * 1024, f"{total} bytes of figures is too much for a README")

    def test_nothing_sits_outside_the_canvas(self):
        for name, body in P.rendered(self.data).items():
            root = ET.fromstring(body)
            width, height = (int(root.get("width")), int(root.get("height")))
            for node in root.iter():
                if node.tag.endswith("rect"):
                    x, y = float(node.get("x", 0)), float(node.get("y", 0))
                    w = float(node.get("width", 0))
                    self.assertLessEqual(x + w, width + 0.5, f"{name}: rect at {x}+{w}")
                    self.assertLessEqual(y + float(node.get("height", 0)), height + 0.5, name)
                    self.assertGreaterEqual(min(x, y), 0, f"{name}: negative origin")


class CheckTest(unittest.TestCase):
    """Each guard of the generated presentation gets a failure it must catch."""

    def setUp(self):
        self.data = roadmap()
        self.tmp = fixture_tree()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self) -> list:
        with redirected(self.tmp):
            return P.check(self.data)

    def test_the_shipped_repository_is_clean(self):
        self.assertEqual(P.check(self.data), [])

    def test_a_stale_completion_figure_is_caught(self):
        path = self.tmp / "docs/assets/pc5-completion.svg"
        path.write_text(path.read_text().replace("OF DECLARED SCOPE", "OF DECLARED SCOPE!"),
                        encoding="utf-8")
        self.assertTrue(any("pc5-completion.svg: stale" in problem for problem in self.check()))

    def test_a_hand_edited_percentage_is_caught(self):
        path = self.tmp / "README.md"
        text = path.read_text(encoding="utf-8")
        block = re.search(r"<!-- pc5:completion:begin -->.*?<!-- pc5:completion:end -->",
                          text, re.S).group(0)
        percent = re.search(r"\| \*\*Overall completion\*\* \| \*\*([\d.]+)%\*\*", block)
        self.assertIsNotNone(percent, "the block no longer prints the headline percentage")
        inflated = block.replace(percent.group(0), "| **Overall completion** | **99.9%**")
        self.assertNotEqual(inflated, block, "the fixture did not find a percentage to inflate")
        path.write_text(text.replace(block, inflated), encoding="utf-8")
        problems = self.check()
        self.assertTrue(any("generated completion block does not match" in p for p in problems),
                        problems)

    def test_a_percentage_typed_into_prose_is_caught(self):
        """STRAY is why this README can be trusted: a hand-typed figure fails the gate."""
        path = self.tmp / "README.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("## Read this first",
                                     "**PC5 is 71% complete.**\n\n## Read this first", 1),
                        encoding="utf-8")
        problems = self.check()
        self.assertTrue(any("71%" in p and "outside a generated block" in p for p in problems),
                        problems)

    def test_an_unowned_asset_is_caught(self):
        (self.tmp / "docs/assets/pc5-old-progress.svg").write_text(
            "<svg/>", encoding="utf-8")
        self.assertTrue(any("no generator owns" in p for p in self.check()))

    def test_a_figure_the_readme_does_not_embed_is_caught(self):
        path = self.tmp / "README.md"
        path.write_text(path.read_text(encoding="utf-8")
                        .replace("(docs/assets/pc5-completion.svg)", "(docs/assets/gone.svg)"),
                        encoding="utf-8")
        problems = self.check()
        self.assertTrue(any("does not embed docs/assets/pc5-completion.svg" in p for p in problems),
                        problems)

    def test_a_milestone_flip_reaches_the_figure_without_touching_an_svg(self):
        """The change-in-graph-changes-the-figure proof, on whichever milestone is open."""
        before = P.completion_chart(self.data)
        moved = copy.deepcopy(self.data)
        flip = next((m for m in moved["milestones"] if m["state"] != "complete"), None)
        if flip is None:
            self.skipTest("every milestone is complete; nothing left to earn")
        flip["state"] = "complete"
        flip["evidence"] = flip.get("evidence") or ["docs/TEST_RESULTS.md"]
        after = P.completion_chart(moved)
        self.assertNotEqual(before, after, f"{flip['id']} completing changed nothing")
        self.assertGreater(C.compute(moved)["percent"], C.compute(self.data)["percent"])
        # and the figure says the new number, not merely a different number
        self.assertIn(f"{C.compute(moved)['percent']}%", after)

    def test_a_released_milestone_moves_the_release_row_only(self):
        """Publication is not implied by readiness, in either direction."""
        data = copy.deepcopy(self.data)
        for milestone in data["milestones"]:
            if milestone["id"] == "M1b":
                milestone["state"] = "complete"
                milestone["blocker"] = ""
                milestone["evidence"] = milestone.get("evidence") or ["ci/README.md"]
        release = C.release_state(data)
        self.assertTrue(release["ready"])
        self.assertFalse(release["published"], "nothing here published anything")


class ReleaseDerivationTests(unittest.TestCase):
    """Debt D-6: publication and tags are *derived*, and an admitted unknown is allowed.

    The function used to return ``published: False`` with the note "no tag exists on this
    history and the release job has never executed". Both halves were false — ``pc5-0.1.0``
    exists, at a commit that is not an ancestor of ``main`` — and the dangerous part of a
    wrong certainty is that it reads like a verified negative forever. These tests pin the
    replacement: read the record, read the tag store, and say ``unknown`` when neither speaks.
    """

    def setUp(self):
        self.data = roadmap()
        self.root = Path(tempfile.mkdtemp())
        (self.root / "docs/evidence/ci").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def file_record(self, conclusion, run_id=901, assets=None):
        job = {"name": "publish release assets", "conclusion": conclusion}
        if assets is not None:
            job["assets"] = assets
        record = {"schema": C.CI_SCHEMA, "run_id": run_id, "conclusion": "success",
                  "head_sha": "0" * 40, "completed_at": "2026-11-28T00:00:00Z",
                  "jobs": [{"name": "build and verify", "conclusion": "success"}, job]}
        (self.root / "docs/evidence/ci" / f"{run_id}.json").write_text(json.dumps(record))

    def test_an_unfiled_record_leaves_publication_unknown_rather_than_false(self):
        release = C.release_state(self.data, self.root)
        self.assertIsNone(release["published"], "no record means no answer, not a negative one")
        self.assertEqual(release["publication"], "unknown")
        self.assertIn("publication unknown", release["note"])

    def test_a_skipped_publish_job_is_a_true_negative_about_that_run(self):
        self.file_record("skipped")
        release = C.release_state(self.data, self.root)
        self.assertIs(release["published"], False)
        self.assertIn("was `skipped`", release["note"])

    def test_a_successful_publish_job_is_reported_as_published(self):
        """The old hardcoding could not have said this at all, which was the bug's other half."""
        self.file_record("success", assets=3)
        release = C.release_state(self.data, self.root)
        self.assertIs(release["published"], True)
        self.assertEqual(release["publication"], "published")
        self.assertIn("3 asset(s)", release["note"])
        block = C.markdown(C.compute(self.data), C.verified_at(C.load_records()), release,
                           C.hosted_summary())
        self.assertNotIn("nothing published", block, "a published release must not be "
                           "described as an absence because a constant once said so")

    def test_a_tag_on_the_off_history_is_named_instead_of_denied(self):
        repo = Path(tempfile.mkdtemp())
        try:
            def git(*args):
                return subprocess.run(("git", "-C", str(repo)) + args, capture_output=True,
                                      text=True, check=True)
            git("init", "-q", "-b", "main")
            (repo / "a.txt").write_text("one\n")
            git("add", "a.txt")
            git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
            # The tagged commit lives on another branch only: `main` moved on without it,
            # which is the shape PC5's own pc5-0.1.0 tag has.
            git("checkout", "-qb", "side")
            (repo / "b.txt").write_text("two\n")
            git("add", "b.txt")
            git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "two")
            git("tag", "pc5-0.0.9")
            git("checkout", "-q", "main")

            facts = C.tag_facts(repo)
            self.assertTrue(facts["available"])
            self.assertIn("pc5-0.0.9", facts["names"])
            self.assertEqual(facts["on_history"], [], "the tag sits on the side branch only")
            self.assertTrue(facts["off_history"][0].startswith("pc5-0.0.9 at `"))

            release = C.release_state(self.data, repo)
            self.assertIn("none on this history", release["ambient"])
            self.assertNotIn("no tag exists", release["ambient"])
            self.assertNotIn("tag", release["note"].lower(),
                             "the committed row read a ref again (§127's whole point)")
        finally:
            shutil.rmtree(repo, ignore_errors=True)

    def _git(self, repo, *args):
        return subprocess.run(("git", "-C", str(repo)) + args, capture_output=True, text=True,
                              check=True)

    def _repo_with_tags(self, names, workflow=True, globs='["v*", "pc5-*"]'):
        """A throwaway repository on one commit, tagged with `names`, and optionally a publish workflow.

        Everything else about it is empty on purpose: this case is about which tags the release row
        is willing to name, and a commit graph with two branches would only add a second variable.
        """
        repo = Path(tempfile.mkdtemp())
        try:
            self._git(repo, "init", "-q", "-b", "main")
            if workflow:
                flow = repo / ".github/workflows"
                flow.mkdir(parents=True)
                (flow / "build.yml").write_text(f'on:\n  push:\n    branches: ["**"]\n    tags: {globs}\n'
                                                f'\njobs:\n  publish:\n    steps: []\n', encoding="utf-8")
            (repo / "a.txt").write_text("one\n")
            self._git(repo, "add", "a.txt")
            self._git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
            for name in names:
                self._git(repo, "tag", name)
        except Exception:
            shutil.rmtree(repo, ignore_errors=True)
            raise
        return repo

    def test_a_non_release_tag_is_counted_and_not_offered_as_a_release(self):
        """Campaign 31 pushed `recovery-*` tags as restore points, and the release row listed them as candidates.

        The row is generated, so it was not *wrong* about the tag store — it read `git tag --list`
        faithfully. It was wrong about which question it was answering: `Release readiness` is the
        line the publish job speaks to, and the only thing in this repository that says what a tag
        has to look like to publish is `on.push.tags` in `.github/workflows/build.yml`. So that is
        where the pattern comes from, parsed rather than copied, and a tag outside it is counted and
        named as not-release-evidence instead of being listed where a reader looks for releases.
        Nothing is dropped: a row that hid a tag could hide one that mattered.
        """
        self.assertTrue(C.publish_tag_globs(C.ROOT), "the globs can no longer be read out of "
                        "`build.yml`; the parser and the trigger have drifted, and the row has "
                        "started saying `not classified` about the real repository")
        repo = self._repo_with_tags(["pc5-0.0.9", "recovery-campaign31e-abc1234"])
        try:
            facts = C.tag_facts(repo)
            self.assertTrue(facts["classified"])
            self.assertEqual(["v*", "pc5-*"], facts["globs"])
            self.assertEqual(2, len(facts["names"]))
            self.assertEqual(1, len(facts["release_on_history"]),
                             "the release-shaped tag is not the one being listed")
            self.assertEqual(["recovery-campaign31e-abc1234"], facts["other"])
            self.assertEqual(2, facts["names"].__len__(), "both tags are still in `names`")
            self.assertEqual(2, len(facts["on_history"]),
                             "every tag on this history is still counted — the row's filter is about "
                             "which one it *names as a release*, not about what exists")

            # §127 moved the census out of the generated row, so the derivation is asserted where the
            # census now lives — `ambient`, the live report's text — and `note` is asserted *not* to
            # carry it. Same facts, same discrimination, different field: the test that "a restore
            # point is not offered as a release" is only worth keeping if it keeps checking it.
            release = C.release_state(self.data, repo)
            self.assertIn("1 release-shaped: pc5-0.0.9", release["ambient"])
            self.assertIn("1 tag(s) outside the publish globs are not release evidence",
                          release["ambient"])
            self.assertNotIn("recovery-campaign31e-abc1234 at `", release["ambient"],
                             "a restore point is being offered where a release is expected")
            self.assertNotIn("tag", release["note"].lower(),
                            "the committed row is reading the clone again; §127 is the measurement")
            self.assertTrue(release["note"].startswith(("nothing published", "published:",
                                                        "publication unknown")),
                            f"the row no longer speaks about publication at all: {release['note']}")

            # A `v*` tag is release-shaped too, and a repo with no workflow to read says so.
            v = self._repo_with_tags(["v9.9.0"])
            try:
                self.assertIn("1 release-shaped: v9.9.0",
                              C.release_state(self.data, v)["ambient"])
                self.assertNotIn("v9.9.0", C.release_state(self.data, v)["note"])
            finally:
                shutil.rmtree(v, ignore_errors=True)
            # And the file, not a copy inside this tool, decides: widen the trigger's pattern in the
            # fixture's `build.yml` and the same tag changes class. Without this clause the behaviour
            # could be a hardcoded list and every other assertion here would still pass.
            widened = self._repo_with_tags(["pc5-0.0.9"], globs='["v*"]')
            try:
                wide_facts = C.tag_facts(widened)
                self.assertEqual(["pc5-0.0.9"], wide_facts["other"],
                                 "the workflow says only `v*` publishes, so a `pc5-` tag is not "
                                 "release-shaped here — which is proof the pattern was read")
                self.assertEqual(1, len(wide_facts["on_history"]))
            finally:
                shutil.rmtree(widened, ignore_errors=True)

            blind = self._repo_with_tags(["pc5-0.0.9", "recovery-x"], workflow=False)
            try:
                blind_facts = C.tag_facts(blind)
                self.assertFalse(blind_facts["classified"])
                self.assertIn("release shapes not classified",
                              C.release_state(self.data, blind)["ambient"],
                              "an unreadable workflow must be admitted, not treated as `no release tags`")
                self.assertEqual(2, len(blind_facts["release_on_history"]),
                                 "the degradation is `list everything as today did`, not `hide some`")
            finally:
                shutil.rmtree(blind, ignore_errors=True)
        finally:
            shutil.rmtree(repo, ignore_errors=True)

    def test_a_checkout_without_git_says_so_rather_than_claiming_absence(self):
        bare = Path(tempfile.mkdtemp())
        try:
            facts = C.tag_facts(bare)
            self.assertFalse(facts["available"])
            self.assertIn("git could not be asked", facts["reason"])
        finally:
            shutil.rmtree(bare, ignore_errors=True)


class SyncTests(unittest.TestCase):
    def test_writing_twice_writes_once(self):
        """The no-empty-commit property of the automation, at the layer it is cheap to prove."""
        tmp = fixture_tree()
        readme = tmp / "README.md"
        text = readme.read_text(encoding="utf-8")
        readme.write_text(re.sub(r"<!-- pc5:completion:begin -->.*?<!-- pc5:completion:end -->",
                                 "<!-- pc5:completion:begin -->\n<!-- pc5:completion:end -->",
                                 text, flags=re.S), encoding="utf-8")
        try:
            with redirected(tmp):
                first = P.write(P.load())
                second = P.write(P.load())
            self.assertIn("README.md", first)
            self.assertEqual(second, [], "a second sync changed something it should not have")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_generated_block_is_idempotent_text(self):
        data = roadmap()
        args = (C.compute(data), C.verified_at(C.load_records()), C.release_state(data),
                C.hosted_summary())
        self.assertEqual(C.markdown(*args), C.markdown(*args))


class TriageTests(unittest.TestCase):
    def test_a_roadmap_change_is_significant(self):
        self.assertIn("roadmap", C.triage(["docs/architecture/roadmap.json"]))

    def test_a_kernel_change_is_significant_even_when_the_readme_was_the_point(self):
        self.assertEqual(C.triage(["kernel64/paging.c", "README.md"]), ("source",))

    def test_prose_only_changes_move_nothing(self):
        self.assertEqual(C.triage(["README.md", "docs/BRAND.md"]), ())

    def test_evidence_and_pipeline_paths_are_significant(self):
        self.assertEqual(C.triage(["docs/evidence/validation/check.json",
                                  ".github/workflows/build.yml"]),
                         ("evidence", "pipeline"))

    def test_paths_parse_from_newline_and_nul_lists(self):
        self.assertEqual(C.parse_paths("a.py\nb.py\0\nc.py\n"), ["a.py", "b.py", "c.py"])
        self.assertEqual(C.parse_paths(""), [])


class DecisionTests(unittest.TestCase):
    """The whole automation policy, as one table of outcomes."""

    def test_a_green_merge_with_new_numbers_commits(self):
        decision = C.decide("success", ("roadmap",), True)
        self.assertEqual(decision["action"], "commit")

    def test_a_running_or_cancelled_run_cannot_publish(self):
        for conclusion in ("in_progress", "cancelled", "failure", "skipped", "action_required"):
            decision = C.decide(conclusion, ("roadmap", "source"), True)
            self.assertEqual(decision["action"], "refuse", conclusion)
            self.assertIn("never published", decision["reason"], conclusion)

    def test_nothing_significant_means_no_work_at_all(self):
        decision = C.decide("success", (), True)
        self.assertEqual(decision["action"], "noop")
        self.assertIn("no source", decision["reason"])

    def test_no_diff_means_no_commit(self):
        decision = C.decide("success", ("source",), False)
        self.assertEqual(decision["action"], "noop")
        self.assertIn("byte-identical", decision["reason"])

    def test_the_summary_line_quotes_the_evidence_it_used(self):
        data = roadmap()
        line = C.summary_line(C.compute(data), C.verified_at(C.load_records()),
                              C.release_state(data))
        self.assertIn(f"{C.compute(data)['percent']}%", line)
        self.assertIn("release blocked", line)


class TargetBindingTests(unittest.TestCase):
    """Which commit the dashboard may be regenerated from, and what makes that a refusal.

    The workflow runs with `contents: write` and pushes to `main`, so `progress_record.py
    target` is the boundary between "a verified commit" and "a string that said main".  These
    run against a real throwaway repository, because the decisive check is `git
    merge-base --is-ancestor`: a fake that always agrees would test the fixture.
    """

    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", "-b", "main", str(cls.root)], check=True)
        for argv in (["config", "user.email", "t@example.invalid"],
                     ["config", "user.name", "Test"],
                     ["commit", "-q", "--allow-empty", "-m", "first"]):
            subprocess.run(["git"] + argv, cwd=cls.root, check=True, capture_output=True)
        cls.on_main = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cls.root,
                                     capture_output=True, text=True).stdout.strip()
        # a branch that is *called* main in somebody else's repository, and an unrelated commit
        subprocess.run(["git", "checkout", "-qb", "side"], cwd=cls.root, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "unmerged"], cwd=cls.root,
                       check=True, capture_output=True)
        cls.orphan = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cls.root,
                                     capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "branch", "-m", "side", "foreign-main"], cwd=cls.root,
                       check=True, capture_output=True)
        subprocess.run(["git", "update-ref", "refs/remotes/origin/main", cls.on_main],
                       cwd=cls.root, check=True, capture_output=True)
        subprocess.run(["git", "checkout", "-q", "main"], cwd=cls.root, check=True,
                       capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def verdict(self, **over):
        fields = {"event": "workflow_run", "sha": self.on_main, "run_event": "push",
                  "run_repo": "pc5/PC5", "repository": "pc5/PC5", "conclusion": "success",
                  "main_ref": "refs/remotes/origin/main", "root": self.root}
        fields.update(over)
        return R.target_verdict(fields.pop("event"), fields.pop("sha"), **fields)

    def test_a_verified_commit_on_main_is_allowed(self):
        verdict = self.verdict()
        self.assertTrue(verdict["proceed"], verdict)
        self.assertIn("ancestor-of-main", verdict["checks"])

    def test_a_fork_head_named_main_is_refused_by_ancestry(self):
        """The hole this closes: a pull-request run whose branch is called `main`."""
        verdict = self.verdict(sha=self.orphan, run_event="pull_request",
                               run_repo="someone-else/PC5")
        self.assertFalse(verdict["proceed"])
        self.assertIn("not a push", verdict["reason"])
        # and with the event fields spoofed into shape, Git is the last line: the commit is
        # simply not on main
        verdict = self.verdict(sha=self.orphan)
        self.assertFalse(verdict["proceed"], verdict)
        self.assertIn("not an ancestor", verdict["reason"])

    def test_each_refusal_says_which_field_moved(self):
        cases = {
            "not a sha": ({"sha": "18a9d7a"}, "not a 40-character commit id"),
            "a non-push run": ({"run_event": "schedule"}, "not a push"),
            "another repository": ({"run_repo": "elsewhere/PC5"}, "belongs to"),
            "not a success": ({"conclusion": "cancelled"}, "concluded 'cancelled'"),
            "an unknown event": ({"event": "repository_dispatch"}, "started by"),
            "a dispatch off main": ({"event": "workflow_dispatch", "ref_name": "side"},
                                    "dispatched on 'side'"),
        }
        for label, (over, expected) in cases.items():
            with self.subTest(label):
                verdict = self.verdict(**over)
                self.assertFalse(verdict["proceed"], verdict)
                self.assertIn(expected, verdict["reason"], verdict["reason"])

    def test_a_dispatch_on_main_is_allowed_without_a_run(self):
        verdict = self.verdict(event="workflow_dispatch", ref_name="main")
        self.assertTrue(verdict["proceed"], verdict)
        self.assertEqual(verdict["checks"], ["sha-shape", "dispatch-on-main"])

    def test_an_unavailable_comparison_ref_is_a_refusal_not_a_pass(self):
        verdict = self.verdict(main_ref="refs/remotes/origin/nope")
        self.assertFalse(verdict["proceed"])
        self.assertIn("not available to compare against", verdict["reason"])

    def test_a_commit_the_checkout_does_not_have_is_refused(self):
        verdict = self.verdict(sha="0" * 40)
        self.assertFalse(verdict["proceed"])
        self.assertIn("cannot resolve", verdict["reason"])

    def test_the_cli_exits_four_on_a_refusal_and_zero_on_a_pass(self):
        out = subprocess.run([sys.executable, str(REPO / "tools" / "progress_record.py"),
                              "target", "--json", "--event", "workflow_run",
                              "--sha", self.on_main, "--run-event", "push",
                              "--run-repo", "pc5/PC5", "--repository", "pc5/PC5",
                              "--main-ref", "refs/remotes/origin/main", "--root", str(self.root)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(json.loads(out.stdout)["proceed"])
        bad = subprocess.run([sys.executable, str(REPO / "tools" / "progress_record.py"),
                              "target", "--json", "--event", "workflow_run", "--sha", "nope"],
                             capture_output=True, text=True, check=False)
        self.assertEqual(bad.returncode, 4, bad.stdout + bad.stderr)
        self.assertFalse(json.loads(bad.stdout)["proceed"])


@unittest.skipUnless(WORKFLOW.exists(), "the maintenance workflow has not been installed yet")
class WorkflowContractTests(unittest.TestCase):
    """The YAML is part of the implementation, so it is tested like one.

    Comments are stripped before any assertion, because the file explains itself at
    length -- including the triggers it deliberately does not use -- and a check that
    read prose would be a check on the wording rather than on the behaviour.
    """

    @classmethod
    def setUpClass(cls):
        cls.full = WORKFLOW.read_text(encoding="utf-8")
        cls.text = "\n".join(line for line in cls.full.splitlines()
                              if not line.lstrip().startswith("#"))
        cls.body = cls.text.lower()

    def test_it_reacts_to_completed_verification_not_to_a_schedule(self):
        self.assertIn("workflow_run", self.text)
        self.assertNotIn("schedule:", self.text,
                         "a cron would restamp the README with nothing new to say")

    def test_it_only_publishes_after_a_successful_verification(self):
        self.assertRegex(self.text, r"conclusion\s*==\s*'success'")
        self.assertRegex(self.text, r"head_branch\s*==\s*'main'")
        # a branch name alone is not provenance: the trigger also requires a push, and the
        # repository match is re-checked in the tool, where a refusal is a tested exit code
        self.assertRegex(self.text, r"workflow_run\.event\s*==\s*'push'")
        self.assertIn("--run-repo", self.text)

    def test_the_trigger_never_reads_two_levels_below_the_event(self):
        """`github.event.workflow_run.x.y` throws when `workflow_run` is absent.

        A throwing `if:` fails the run before any job is created — a red CI run whose only
        defect is an expression, which is exactly what a shallow pre-filter is for.
        """
        condition = re.search(r"if: >-\n((?: {6}.*\n)+)", self.text)
        self.assertIsNotNone(condition, "the refresh job has no folded `if:` condition")
        for deep in re.finditer(r"workflow_run\.\w+\.\w+", condition.group(1)):
            self.fail(f"two-level access in the trigger: {deep.group(0)!r}")

    def test_it_binds_the_target_before_it_writes_anything(self):
        """The refusal step is *before* the guard, the regeneration and the commit."""
        self.assertIn("progress_record.py target", self.text)
        target = self.text.index("Refuse a target that is not verified main")
        for later in ("Refuse to refresh from a refresh", "Regenerate the figures",
                      "Commit and push the refresh"):
            self.assertLess(target, self.text.index(later), later)

    def test_no_event_field_is_interpolated_into_a_shell(self):
        """Every `github.event.*` reaches `run:` through `env:`, so none of it is command text."""
        for block in re.finditer(r"run: \|\n((?:          .*(?:\n|$))+)", self.text):
            for line in block.group(1).splitlines():
                self.assertNotIn("${{", line, f"injected expression in: {line.strip()}")

    def test_least_privilege(self):
        permissions = re.search(r"^permissions:\n((?:[ ]{2}\w+: \w+\n)+)", self.text, re.M)
        self.assertIsNotNone(permissions, "the workflow declares no top-level permissions block")
        declared = permissions.group(1)
        self.assertIn("contents: write", declared)
        for broader in ("admin", "security-events: write", "actions: write"):
            self.assertNotIn(broader, declared, broader)

    def test_it_does_not_react_to_its_own_kind_of_commit(self):
        # the loop break is the guard step, which calls the same function the unit tests
        # below drive directly; the release path is not reachable from here at all
        self.assertIn("progress_record.py guard", self.text)
        self.assertIn("Refuse to refresh from a refresh", self.text)
        for forbidden in ("git tag", "gh release", "--force", "--no-verify", "publish_release"):
            self.assertNotIn(forbidden, self.body, forbidden)

    def test_it_validates_before_it_commits(self):
        checks = re.search(r"- name: Verify the generated state\n(.*?)(?=\n      - name: )",
                           self.text, re.S)
        self.assertIsNotNone(checks, "no verification step before the commit step")
        for gate in ("presentation.py check", "completion.py check", "docs_check",
                     "test_completion.py"):
            self.assertIn(gate, checks.group(1), gate)
        # and the commit step comes after it, not before
        self.assertLess(checks.start(), self.text.index("Commit and push the refresh"))

    def test_a_refusal_is_reported_rather_than_crashing_the_run(self):
        """`refuse` is the policy speaking, not an error: the run stays green, loudly."""
        self.assertIn("|| true", self.text)
        self.assertIn('echo "::notice', self.text)

    def test_it_commits_only_when_something_changed(self):
        self.assertIn("git diff --quiet", self.text)

    def test_the_generator_is_the_same_command_locally_and_in_ci(self):
        self.assertIn("tools/presentation.py sync", self.text)
        self.assertIn("tools/completion.py check", self.text)

    def test_it_does_not_disturb_the_expensive_build(self):
        # nothing here can add a step to build.yml or re-run it
        self.assertNotIn("workflow_call", self.body)
        for expensive in ("make iso", "make check", "make boot-test", "make ovmf-test"):
            self.assertNotIn(expensive, self.body, "the refresh must not re-run the build")
        self.assertNotIn("workflow_dispatch: {}", self.body)


class AmbientRefIndependenceTests(unittest.TestCase):
    """A generated document must be a function of the tree, not of the clone that rendered it (§127).

    Three claims, and they are separable enough that each has its own case. (1) The census the row
    used to print is reproduced on a fixture repository with two tags and then with twenty, and the
    row's text does not move. (2) The real repository's committed row contains no census clause at
    all, which is what makes `test_the_shipped_repository_is_clean` a check of the tree rather than
    of the tags a machine happens to have fetched. (3) The census still exists and is still
    classified — it is printed by `tools/completion.py tags`, with a sentence saying it describes
    this clone. Deleting the information would have been the wrong fix: a recovery anchor beside a
    release tag in one list is precisely the confusion §31's campaign had to be told apart.
    """

    def setUp(self):
        self.data = C.load_roadmap(REPO / "docs/architecture/roadmap.json")

    def _repo_with_tags(self, names):
        repo = Path(tempfile.mkdtemp())
        try:
            C._run_git(repo, "init", "-q", "-b", "main") if hasattr(C, "_run_git") else None
            subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True,
                           capture_output=True)
            (repo / ".github/workflows").mkdir(parents=True)
            (repo / ".github/workflows/build.yml").write_text(
                'on:\n  push:\n    tags: ["v*", "pc5-*"]\n', encoding="utf-8")
            (repo / "a.txt").write_text("one\n", encoding="utf-8")
            for cmd in (["add", "a.txt"], ["-c", "user.email=t@t", "-c", "user.name=t",
                                            "commit", "-qm", "one"]):
                subprocess.run(["git", "-C", str(repo)] + cmd, check=True, capture_output=True)
            for name in names:
                subprocess.run(["git", "-C", str(repo), "tag", name], check=True, capture_output=True)
        except Exception:
            shutil.rmtree(repo, ignore_errors=True)
            raise
        self.addCleanup(shutil.rmtree, repo, True)
        return repo

    def test_the_release_row_does_not_move_when_ambient_refs_do(self):
        bare = C.release_state(self.data, self._repo_with_tags([]))["note"]
        some = C.release_state(self.data, self._repo_with_tags(["pc5-9.9.9"]))["note"]
        many = C.release_state(self.data,
                               self._repo_with_tags(["pc5-9.9.9", "v8.8.8"]
                                                    + [f"recovery-campaign33-{i}" for i in range(18)]))["note"]
        self.assertEqual(bare, some, "one ambient tag changed a committed row")
        self.assertEqual(some, many, "nineteen ambient tags changed a committed row")
        self.assertNotIn("tag", bare.lower(), "the word should not appear in the row at all")

    def test_the_census_is_still_reported_and_still_classified(self):
        repo = self._repo_with_tags(["pc5-9.9.9"] + [f"recovery-campaign33-{i}" for i in range(3)])
        out = subprocess.run([sys.executable, "-B", str(REPO / "tools/completion.py"), "tags",
                              "--root", str(repo)], capture_output=True, text=True, check=True)
        self.assertIn("4 tag(s) here", out.stdout)
        self.assertIn("1 release-shaped: pc5-9.9.9", out.stdout)
        self.assertIn("3 tag(s) outside the publish globs are not release evidence", out.stdout)
        self.assertIn("ambient refs in this clone", out.stdout,
                      "the report has to say what it is a report of")

    def test_the_committed_row_carries_no_census_clause(self):
        """Both generated pages, not just the one with the longer label.

        `README.md` calls the row `Release readiness` and `docs/ABOUT.md` calls it `Release`, and the
        invariant is the same for each: a committed table must not contain a sentence that only a
        particular clone can reproduce. So the census string is banned from both documents outright,
        and the release row is separately required to still say what publication actually did.
        """
        found = 0
        for document in ("README.md", "docs/ABOUT.md"):
            text = (REPO / document).read_text(encoding="utf-8")
            self.assertNotIn("tag(s) here", text,
                             f"{document} is quoting a clone's refs into a committed table")
            rows = [line for line in text.splitlines() if "Release readiness" in line or
                    "| **Release** |" in line]
            self.assertTrue(rows, f"{document} lost its release row entirely")
            for row in rows:
                self.assertIn("publish", row, "the row stopped naming the mechanism it is about")
                found += 1
        self.assertEqual(found, len([1 for d in ("README.md", "docs/ABOUT.md")
                                     for line in (REPO / d).read_text(encoding="utf-8").splitlines()
                                     if "Release readiness" in line or "| **Release** |" in line]))

class WorkflowStructureTests(unittest.TestCase):
    """A workflow that does not parse is a red run with no jobs, no log, and no clue.

    GitHub's Actions parser rejects a mapping key repeated inside one mapping.  That is the
    whole story of a run that is created, fails in seconds, and lists no jobs: there is no step
    to point at, so the failure looks like infrastructure.  It is also invisible to the obvious
    local check -- `yaml.safe_load` accepts the duplicate and keeps the last value -- so the
    assertion has to be made by something that knows the parser's rule.  PyYAML is therefore
    not imported here at all, and nothing in this class can skip: the hosted host-test venv
    installs only `unicorn`, and a gate that skips there would gate nothing.

    The duplicate this class exists for was real: two `env:` keys on the evidence step, which
    made every attempt at this workflow jobless until the file reached `main` and the run
    stayed red there too.  The second half of the class pins the requirement that duplicate was
    hiding -- `record` shells out to `gh api`, and `gh` needs a token in the environment that
    `actions/checkout`'s credential store does not provide.
    """

    @staticmethod
    def duplicate_keys(text: str) -> list[tuple[int, str, int]]:
        """`(line, key, first-seen line)` for each mapping key repeated in its own mapping.

        Three rules carry it, and each is exercised by a case below:

        * block scalars (`run: |`, `if: >-`) are skipped by indentation, so a shell line that
          reads like a key -- `echo "skip=true" >> "$GITHUB_OUTPUT"` -- is not mistaken for one;
        * comments and blank lines are ignored, because prose quotes keys here;
        * a sequence item is measured at the indent of its `- ` marker, which is always
          shallower than the keys it introduces.  Popping the stack at that marker starts every
          step with a clean set, which is why `name:`/`run:`/`env:` repeating across *steps* --
          the normal shape of a workflow -- is not a duplicate, while two `env:` inside one step
          is.
        """
        findings: list[tuple[int, str, int]] = []
        stack: list[tuple[int, dict]] = []
        scalar_at: int | None = None
        for number, raw in enumerate(text.splitlines(), 1):
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if scalar_at is not None:
                if indent > scalar_at:
                    continue
                scalar_at = None
            while stack and stack[-1][0] > indent:
                stack.pop()
            line = raw.strip()
            if line.startswith("- "):
                indent += 2
                line = line[2:].strip()
            match = re.match(r"^([A-Za-z0-9_.\"'-]+):(?:\s+(.*))?$", line)
            if match is None:
                continue
            key, value = match.group(1), (match.group(2) or "").strip()
            if not stack or stack[-1][0] != indent:
                stack.append((indent, {}))
            seen = stack[-1][1]
            if key in seen:
                findings.append((number, key, seen[key]))
            else:
                seen[key] = number
            if re.match(r"^[|>][-+]?\d*$", value):
                scalar_at = indent
        return findings

    def workflows(self) -> list[Path]:
        found = sorted((REPO / ".github/workflows").glob("*.yml"))
        self.assertTrue(found, "no workflow files in the tree: this gate has stopped guarding")
        return found
    def test_a_job_that_was_cancelled_at_its_budget_records_the_observation_and_leaves_headroom(self):
        """A timeout is not a verdict, and a budget set from nothing keeps producing them.

        At `5701c42d1` the `build and verify` job of the push run was cancelled by its own
        `timeout-minutes: 30` after 30m16s, while the pull-request twin of the same commit cleared the identical
        steps in 24m46s. Neither row says anything about the change -- `build.yml` had not been edited, only
        documentation -- and the pair is exactly the failure mode this file keeps meeting: a number that was
        chosen once and never re-derived, here in the workflow rather than in prose. So the budget is now held to
        two rules at once. The job that has been seen to time out carries its observation in the comment above the
        budget (`observed job time: …Xm Ys…`), and the budget leaves at least five minutes over the slower of the
        durations quoted there. Deleting the comment is red, because a budget with no recorded measurement beside
        it is the thing that produced the ambiguous pair; lowering `timeout-minutes` below the observation plus
        the margin is red, because that is the edit that quietly turns a green suite into a cancelled run.
        """
        text = (REPO / ".github/workflows/build.yml").read_text(encoding="utf-8")
        start = text.index("    name: build and verify")
        head = text[start:text.index("steps:", start)]
        budget = re.search(r"^\s*timeout-minutes: (\d+)\s*$", head, re.M)
        self.assertIsNotNone(budget, "the job has no job-level timeout-minutes line in the shape this gate can read")
        note_at = re.search(r"^[ \t]*#.*observed job time:", head, re.M)
        self.assertIsNotNone(note_at,
                             "the budget lost the observation that justified it: the cancelled push twin and the "
                             "green pull-request twin are the only evidence of what this job actually costs")
        # The whole comment block, not the one line the phrase happens to sit on. A measurement quoted on the
        # next line is the same measurement, and a gate that read only the first line would let the block grow
        # past the budget in prose while the number stayed unchecked -- which is how a budget ends up being a
        # guess with a citation under it.
        block = []
        for line in head[note_at.start():].splitlines():
            stripped = line.strip()
            if not stripped.startswith("#"):
                break
            block.append(stripped.lstrip("#").strip())
        seen = [int(m.group(1)) + int(m.group(2)) / 60 for m in
                 re.finditer(r"(\d+)m(\d+)s", " ".join(block))]
        self.assertTrue(seen, f"no `Xm Ys` duration in the observation: {' '.join(block)[:120]!r}")
        self.assertLessEqual(2, len(seen),
                             "the observation quotes one duration, and one duration cannot show whether the "
                             "budget is headroom or a coin flip; the pair (or triple) of readings is the point")
        worst = max(seen)
        self.assertGreaterEqual(int(budget.group(1)), worst + 5,
                                f"a {budget.group(1)}-minute budget over an observed {worst:.1f} minutes is a "
                                "verdict waiting to be cancelled by runner speed")

    def test_the_build_workflow_queues_rather_than_cancelling_its_own_verdict(self):
        """Cancellation is how this repository lost three hosted readings, and the fix is one word.

        `concurrency.cancel-in-progress: true` on a per-ref group means a push to a branch kills the walk already
        running on that branch. Cheap for a build, expensive for an evidence model: a cancelled run loses every
        step that had not started, and the reporting steps that name a failure are by construction at the end --
        `if: failure()` after the suite. `1faa85421` lost a pair that way with no tally printed at all,
        `3c677c077`'s pull-request twin was filed as `cancelled`, and at `a53785762` the run was cut mid-walk by
        this campaign's own push. What survives a cancellation is what a *finished* step already filed -- that
        last head kept `Ran 1809 tests in 749.978s` -- so the loss is uneven and easy to underestimate, which is
        the reason the switch is gated instead of commented (§124 has the measurement and the correction of a
        rule this file's comment used to overstate). The rule is gated across all three workflows rather than in one,
        because a rule about one file is a rule the other two can quietly violate: `build.yml` must not cancel,
        `progress.yml` (whose job is a commit) must not cancel, and `windows-app.yml` must keep having no
        concurrency block at all -- the shape that has never lost an app verdict, and adding a group there needs
        to survive the same argument this one did.
        """
        build = (REPO / ".github/workflows/build.yml").read_text(encoding="utf-8")
        cut = build.index("concurrency:")
        block = build[cut:build.index("\njobs:", cut)]
        # Settings only, comments removed: the comment above the switch *quotes* the value it forbids, to say
        # why it is forbidden, and a gate that matched prose would be reading the explanation instead of the
        # configuration. §122 met this same trap one cycle earlier, in `tools/app_evidence.py`, and wrote it
        # down; it arrived here anyway, which is the argument for gating it rather than remembering it.
        setting = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("#"))
        self.assertIn("cancel-in-progress: false", setting,
                      "the build workflow can cancel an in-flight host suite again; three verdicts are the "
                      "receipts, and §124 is the finding")
        self.assertNotIn("cancel-in-progress: true", setting, "both spellings in one block means someone re-added "
                                                              "the line GitHub's parser keeps")
        progress = (REPO / ".github/workflows/progress.yml").read_text(encoding="utf-8")
        self.assertIn("cancel-in-progress: false", progress,
                      "the filing workflow may no longer cancel itself either, and it is the precedent this "
                      "change was written against rather than invented for")
        app_lines = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8").splitlines()
        app = "\n".join(line for line in app_lines if not line.lstrip().startswith("#"))
        self.assertNotIn("cancel-in-progress", app,
                         "`windows-app.yml` grew a cancellation switch; if a concurrency group is wanted there it "
                         "has to carry the same `false` and the same reason, not a bare `group`")

    def test_a_red_host_suite_still_files_its_own_tally(self):
        """The step that reports the suite must not be aborted by the suite it reports.

        `Host tool tests` runs under the workflow's `set -eu` with `pipefail`, so while the discovery pipe was
        unguarded a red suite ended the step *before* the `tail -n 3` annotation and the job-summary block. At
        `91fae4494` that is exactly what happened: the job concluded `failure`, `tools/ci_triage.py`'s walk still
        named the failing case from the later reporting step, and the `Ran N` line plus the skip-reason list —
        the two things that turn "a test failed" into "which environment differed" — were never emitted. The
        order is now: capture the status, emit the notice, write the summary, re-raise. Gating it on order rather
        than on prose is deliberate: any of the four edits that undo the fix (deleting `exit $status`, moving the
        notice above the `\|\|`, dropping the capture) puts a number back in front of a verdict.
        """
        text = (REPO / ".github/workflows/build.yml").read_text(encoding="utf-8")
        step = text[text.index("- name: Host tool tests"):]
        step = step[:step.index("\n      - name:")]
        # The last one is quoted in the step's own comment, so the anchors are the lines as code: a mark that
        # matches prose would order the step by what it explains rather than what it runs.
        marks = ("\n          python3 -m unittest discover",
                 "\n          python3 tools/host_tally.py",
                 '>> "$GITHUB_STEP_SUMMARY"', "\n          exit $status")
        # The reporter is a tool with tests, so the step is only allowed to *call* it. `tail -n 3`
        # published the last three lines of a log that ends in test stdout, and a whole-log
        # `grep -E "^(Ran |OK|FAILED)"` paired one leg's count with another leg's verdict; both are
        # banned by name because both are one keystroke away and both were live in this file (§127).
        self.assertNotIn("tail -n 3 build/logs/host.log", step,
                         "the tally is being read from the end of a log again")
        self.assertNotIn('grep -E "^(Ran |OK|FAILED)" build/logs/host.log', step,
                         "the summary is pairing counts and verdicts independently again")
        where = [step.index(m) for m in marks]
        self.assertEqual(sorted(where), where,
                         "the tally or the summary has moved in front of the suite, or the exit code is re-raised "
                         "before both are filed: on a red `Host tool tests` a reader would get the failure and no "
                         "count again — the four lines must read: run, report, report, exit")
        self.assertIn("set -eu", step, "the step stopped asserting under the shell that aborts on a failed pipe, "
                                       "which is the half that makes the capture load-bearing")
        run = [line for line in step.splitlines() if "unittest discover -s tests" in line]
        self.assertEqual(1, len(run), "the suite is invoked from more than one line, so the ordering above "
                                      "describes one of them and the other can abort the step alone")
        self.assertTrue(run[0].rstrip().endswith("|| status=$?"),
                        f"the discovery line does not capture its status, so a red suite aborts the step and the "
                        f"reporting lines below it are dead code again: {run[0].strip()}")

    def test_a_successful_guest_shutdown_is_a_notice_not_a_failure_annotation(self):
        """The hosted run `48469298095` earned E2 on both boots, yet its two ordinary `graceful=True` shutdown
        events were emitted as `::error::` annotations. The job and its annotations disagreed. A backend event is
        diagnostic context, not the verdict: keep it visible at notice level and reserve error annotations for the
        evidence decider's unmet-criteria path, which must still make the step fail."""
        text = (REPO / ".github/workflows/build.yml").read_text(encoding="utf-8")
        start = text.index("- name: Build and boot the guest, twice, and judge it from the artifacts")
        step = text[start:text.index("\n      - name:", start)]
        self.assertIn('sed "s|^|::notice::boot $boot backend: |"', step,
                      "the lifecycle event should remain readable without labelling a clean stop as a failure")
        self.assertNotIn('sed "s|^|::error::boot $boot backend: |"', step,
                         "successful guest shutdowns still create failure-level annotations")
        self.assertIn("python3 tools/real_guest_evidence.py", step,
                      "the evidence decider must continue to own the guest verdict")
        self.assertIn("::error::EXP-BG did not earn E2", step,
                      "a real evidence failure must still reach the Checks annotations")
        self.assertIn("if [ \"$status\" -ne 0 ]; then", step,
                      "the decider's failing exit code must still fail the job")

    def test_no_workflow_repeats_a_key_inside_one_mapping(self):
        for path in self.workflows():
            with self.subTest(workflow=path.name):
                self.assertEqual(
                    [], self.duplicate_keys(path.read_text(encoding="utf-8")),
                    f"{path.relative_to(REPO)} will not parse on GitHub: a mapping key is "
                    "repeated inside one mapping, which makes every run of it jobless",
                )

    def test_the_detector_fires_on_the_mistake_it_guards(self):
        broken = "\n".join([
            "jobs:",
            "  x:",
            "    steps:",
            "      - name: A",
            "        env:",
            "          GH_REPO: one",
            "        env:",
            "          PC5_RUN_ID: two",
            "        run: echo hi",
        ])
        self.assertEqual([(7, "env", 5)], self.duplicate_keys(broken))

    def test_the_detector_ignores_repetition_across_steps_and_shell_bodies(self):
        # a false positive here would push someone into renaming harmless YAML, so the shape
        # that recurs in every real workflow has to come back empty.
        fine = "\n".join([
            "jobs:",
            "  x:",
            "    steps:",
            "      - name: A",
            "        env:",
            "          TOKEN: one",
            "        run: |",
            "          echo \"name: not a key\" >> \"$GITHUB_OUTPUT\"",
            "          # env: not a key either",
            "          echo {}",
            "      - name: B",
            "        env:",
            "          TOKEN: two",
            "        run: |",
            "          echo \"name: not a key\"",
        ])
        self.assertEqual([], self.duplicate_keys(fine))

    def test_the_evidence_step_authenticates_the_gh_calls_it_makes(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        tool = (REPO / "tools/progress_record.py").read_text(encoding="utf-8")
        self.assertIn('"gh", "api"', tool,
                      "progress_record.py no longer calls `gh api`; the assertion below is "
                      "guarding a dependency that has gone, so delete it rather than keep it")
        step = re.search(r"      - name: File the verified run as evidence\n(.*?)(?=\n      - name: |\Z)",
                         text, re.S)
        self.assertIsNotNone(step, "the evidence step is gone from the workflow")
        body = step.group(1)
        self.assertEqual(1, len(re.findall(r"^        env:$", body, re.M)),
                         "exactly one `env:` block per step, or the file stops parsing")
        for needed in ("GH_REPO:", "GH_TOKEN:", "PC5_RUN_ID:"):
            self.assertIn(needed, body, f"{needed} belongs to the one step that calls `gh`")


class CommitIdentityTests(unittest.TestCase):
    """The refresh's write step: an identity to commit as, and never an invented one.

    `actions/checkout` writes a credential and does not set `git config user.*`, and a runner
    has no global identity, so the first run ever to reach the commit step died with
    `Author identity unknown` -- exit 128 from git, exit 2 from the tool, on `main` `70803cb`
    (run 46060393638).  These run against a real throwaway repository because the assertion
    that matters is what Git does with the arguments, and they neutralise the ambient config
    with `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM` so "nothing is configured" is a fact of the
    test rather than a property of whoever runs it.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs" / "evidence" / "ci").mkdir(parents=True)
        self.record = self.tmp / "docs" / "evidence" / "ci" / "900.json"
        self.no_config = mock.patch.dict(
            os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *argv):
        return subprocess.run(["git", *argv], cwd=self.tmp, capture_output=True,
                              text=True, check=False)

    def bootstrap(self):
        """One commit, made by a human with a name, so the repo itself is normal."""
        self.git("init", "-q", "-b", "main", ".")
        self.record.write_text(json.dumps({"schema": "pc5.ci/1", "state": "first"}) + "\n",
                               encoding="utf-8")
        self.git("add", "-A")
        self.git("-c", "user.name=Human", "-c", "user.email=human@example.invalid",
                 "commit", "-q", "-m", "base")
        # the automation's change: a filed record, still untracked-but-modified
        self.record.write_text(json.dumps({"schema": "pc5.ci/1", "state": "second"}) + "\n",
                               encoding="utf-8")

    def test_an_unattributable_commit_is_refused_before_anything_is_staged(self):
        self.bootstrap()
        with self.no_config:
            with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
                R.commit_update("docs: refresh the progress dashboard at deadbe", root=self.tmp,
                                dry_run=False, push=False)
        self.assertIn("user.name", str(caught.exception))
        # the refusal leaves the tree as it was found: nothing half-staged for the next step
        self.assertEqual("", self.git("diff", "--cached", "--name-only").stdout.strip())
        status = self.git("status", "--porcelain").stdout.splitlines()
        self.assertEqual(["M docs/evidence/ci/900.json"], [line.strip() for line in status])
        # the X column -- the *index* -- has to be blank: a modification only, nothing staged
        self.assertTrue(all(line[0] == " " for line in status),
                        f"the refusal left something staged: {status}")
        self.assertEqual("base", self.git("log", "-1", "--format=%s").stdout.strip())

    def test_the_supplied_identity_is_the_author_that_lands(self):
        self.bootstrap()
        name = "github-actions[bot]"
        email = "41898282+github-actions[bot]@users.noreply.github.com"
        with self.no_config:
            outcome = R.commit_update("docs: refresh the progress dashboard at deadbe",
                                      root=self.tmp, dry_run=False, push=False,
                                      author_name=name, author_email=email)
        self.assertTrue(outcome["committed"])
        self.assertEqual(f"{name} <{email}>", outcome["author"])
        self.assertEqual([name, email],
                         self.git("log", "-1", "--format=%an%n%ae").stdout.split())
        # and the record the run filed is *in* the commit: this is the step that has to put
        # docs/evidence/ci/<run-id>.json on main, or the dashboard has no proof behind it
        self.assertEqual(["docs/evidence/ci/900.json"], outcome["paths"])
        self.assertIn("docs/evidence/ci/900.json",
                      self.git("show", "--name-only", "--format=", "HEAD").stdout)

    def test_the_automation_author_trips_the_loop_guard_it_writes_for(self):
        """The commit this step makes is the commit the next run must refuse to act on."""
        self.bootstrap()
        with self.no_config:
            outcome = R.commit_update("docs: refresh the progress dashboard at deadbe",
                                      root=self.tmp, dry_run=False, push=False,
                                      author_name="github-actions[bot]",
                                      author_email="bot@example.invalid")
        subject = self.git("log", "-1", "--format=%s").stdout.strip()
        author = self.git("log", "-1", "--format=%an").stdout.strip()
        self.assertFalse(R.guard(subject, author)["proceed"],
                         "a progress commit authored by the bot must not trigger a refresh")
        # the subject alone also refuses, so either signal is enough
        self.assertFalse(R.guard(subject, "somebody-else")["proceed"])
        self.assertTrue(outcome["committed"])

    def test_half_an_identity_is_a_refusal(self):
        self.bootstrap()
        with self.no_config:
            with self.assertRaises(R.ActionError):  # type: ignore[attr-defined]
                R.commit_update("docs: refresh the progress dashboard at deadbe", root=self.tmp,
                                dry_run=False, push=False, author_name="github-actions[bot]")

    def test_a_dry_run_reports_the_author_and_writes_nothing(self):
        self.bootstrap()
        with self.no_config:
            outcome = R.commit_update("docs: refresh the progress dashboard at deadbe",
                                      root=self.tmp, dry_run=True, author_name="N",
                                      author_email="n@example.invalid")
        self.assertFalse(outcome["committed"])
        self.assertEqual("dry run", outcome["reason"])
        self.assertEqual("N <n@example.invalid>", outcome["author"])
        self.assertEqual(["docs/evidence/ci/900.json"], outcome["paths"])
        self.assertEqual("base", self.git("log", "-1", "--format=%s").stdout.strip())

    def test_the_workflow_names_the_identity_it_commits_as(self):
        """A pin on the YAML, because the fix is worthless if the step stops passing it."""
        text = WORKFLOW.read_text(encoding="utf-8")
        step = re.search(r"      - name: Commit and push the refresh\n(.*?)(?=\n      - name: |\Z)",
                         text, re.S)
        self.assertIsNotNone(step, "the commit step is gone from the workflow")
        self.assertIn("--author-name", step.group(1))
        self.assertIn("--author-email", step.group(1))
        self.assertIn("github-actions[bot]", step.group(1),
                      "the author must be the actor whose token performs the write")



class FilingPushRetryTests(unittest.TestCase):
    """What the filing job does when the branch moves under it, on real repositories.

    `File the guest evidence bundle in the repository` died at `e2e6deabc` with `exit 2` from
    `tools/progress_record.py commit --apply`, forty-five seconds after a human push had moved the branch
    (§130). The step's own guard was right to refuse to force, and wrong to have no other answer: the
    bundle it could not file is the evidence the record is built from. These cases run against a real bare
    `origin` and real clones, because the behaviour under test is git's response to a moved tip and no
    mock of that would distinguish a rejection from a failure to authenticate.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.no_config = mock.patch.dict(
            os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)],
                       check=True, capture_output=True, text=True)
        self.a = self.clone("a")
        self.seed(self.a)
        self.b = self.clone("b")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clone(self, name):
        dest = self.tmp / name
        subprocess.run(["git", "clone", "-q", str(self.origin), str(dest)], check=True,
                       capture_output=True, text=True)
        return dest

    def seed(self, work):
        (work / "docs" / "evidence" / "ci").mkdir(parents=True, exist_ok=True)
        (work / "README.md").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=work, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=Seed", "-c", "user.email=seed@example.invalid",
                        "commit", "-q", "-m", "base"], cwd=work, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=work,
                       check=True, capture_output=True, text=True)

    def origin_log(self, count):
        out = subprocess.run(["git", "--git-dir", str(self.origin), "log", "--format=%s",
                              f"-{count}", "main"], capture_output=True, text=True, check=True)
        return out.stdout.splitlines()

    def write_and_commit(self, work, path, text, who):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text, encoding="utf-8")
        with self.no_config:
            return R.commit_update(f"evidence: file the bundle from {who}", root=work,
                                   dry_run=False, push=True, branch="main",
                                   author_name=who, author_email=f"{who}@example.invalid")

    def test_a_moved_tip_is_rebased_over_and_the_filing_lands(self):
        self.write_and_commit(self.b, "docs/evidence/ci/901.json", "from b\n", "BotB")
        outcome = self.write_and_commit(self.a, "docs/evidence/ci/900.json", "from a\n", "BotA")
        self.assertTrue(outcome["committed"], outcome["reason"])
        self.assertTrue(outcome["pushed"], "the rejection was not retried at all")
        self.assertTrue(outcome["rebased"], "the fix is the rebase; a push that happened to win a race "
                                           "proves nothing about one that lost it")
        self.assertEqual(2, outcome["push_attempts"], "the retry is bounded at one rebase")
        head = subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse", "main"],
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(head, outcome["sha"],
                         "the tool reported the sha of a commit it had already rewritten: a rebase "
                         "changes the id, and the reader would have gone looking for a commit that "
                         "exists nowhere")
        # Read the bare origin itself, not a clone's remote-tracking ref: `origin/main` in `b` is only
        # as current as the last thing `b` did, which would test the wrong repository.
        tip = self.origin_log(3)
        self.assertEqual("evidence: file the bundle from BotA", tip[0])
        self.assertEqual("evidence: file the bundle from BotB", tip[1],
                         "our commit went on top of theirs, not beside it: a force would have dropped "
                         "the other filing, and the file it carried is the point of the job")
        files = subprocess.run(["git", "--git-dir", str(self.origin), "ls-tree", "-r", "--name-only",
                                "main"], capture_output=True, text=True, check=True).stdout
        for path in ("docs/evidence/ci/900.json", "docs/evidence/ci/901.json"):
            self.assertIn(path, files, f"{path} was overwritten by the rebase")

    def test_a_conflicting_move_is_aborted_and_refused(self):
        self.write_and_commit(self.b, "docs/evidence/ci/900.json", "theirs\n", "BotB")
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            self.write_and_commit(self.a, "docs/evidence/ci/900.json", "ours\n", "BotA")
        message = str(caught.exception)
        self.assertIn("conflicts", message)
        self.assertIn("aborted", message)
        self.assertFalse((self.a / ".git" / "rebase-merge").exists(),
                         "a refused rebase left the repository mid-rebase: the next step in the same job "
                         "would then be operating on a tree git is half-way through rewriting")
        head = subprocess.run(["git", "log", "--format=%s", "-1", "HEAD"], cwd=self.a,
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual("evidence: file the bundle from BotA", head,
                         "the refusal rewrote local history on its way out; it pushes nothing and "
                         "changes nothing it was not asked to")
        origin_head = self.origin_log(1)[0]
        self.assertEqual("evidence: file the bundle from BotB", origin_head)

    def test_a_failure_that_is_not_a_rejection_is_raised_as_it_arrived(self):
        dead = self.tmp / "not-a-repo.git"
        dead.mkdir()
        subprocess.run(["git", "remote", "set-url", "origin", str(dead / "missing")], cwd=self.a,
                       check=True, capture_output=True, text=True)
        (self.a / "docs" / "evidence" / "ci" / "900.json").write_text("ours\n", encoding="utf-8")
        with self.no_config:
            with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
                R.commit_update("evidence: file the bundle", root=self.a, dry_run=False, push=True,
                                branch="main", author_name="BotA", author_email="a@example.invalid")
        message = str(caught.exception)
        self.assertIn("missing", message, "the remote's own words were replaced by ours")
        self.assertIn("exit", message, "the refusal lost git's exit status, which is the only part of an "
                                        "unreachable remote that says what happened")
        # A non-rejection must stop at the push: not a `fetch`, not a `rebase`, not a second attempt. Without
        # this line the case is satisfied by *any* second command's exit status, and a REJECTION pattern
        # widened to match every failure survives — which is the one mutation that turns a refused filing
        # into a tool quietly rebasing over an authentication problem.
        for attempted in ("fetch", "rebase"):
            self.assertNotIn(attempted, message.lower(),
                             f"a remote that was never reached was treated as a race and retried with "
                             f"`git {attempted}`; the answer to an unreadable origin is the origin's own "
                             f"message, not a second round")
        self.assertNotIn("2 time(s)", message, "a general failure was retried, so the sentence a reader "
                                               "gets is about a race that never happened — and this case "
                                               "stays green under a REJECTION pattern widened to match "
                                               "anything unless it says so here")
        self.assertNotIn("rebase", message.lower(), "an unreachable remote was retried as if it were a "
                                                    "race; the two failures need opposite answers and "
                                                    "only one of them is worth a second attempt")

    def test_a_tip_that_already_carries_the_content_says_so_instead_of_claiming_a_push(self):
        """The rebase drops a patch that is already upstream, so there is nothing to push.

        A filing job that reaches this state has *achieved* its purpose — the bundle is on the branch — and a
        tool that answered `pushed: true` would send the next reader to look for a commit that was never made.
        `git rebase` drops an already-applied patch silently, which is the whole reason this branch exists in
        the code rather than being assumed.
        """
        text = "identical evidence\n"
        self.write_and_commit(self.b, "docs/evidence/ci/900.json", text, "BotB")
        # The same bytes, committed independently by the loser of the race: same patch, different parent.
        outcome = self.write_and_commit(self.a, "docs/evidence/ci/900.json", text, "BotA")
        self.assertTrue(outcome["rebased"], "the case is about what a rebase decides, so it has to have rebased")
        self.assertTrue(outcome["already_upstream"],
                        "the tool reported a push it did not perform")
        self.assertIn("nothing was pushed", outcome["reason"])
        tip = self.origin_log(1)[0]
        self.assertEqual("evidence: file the bundle from BotB", tip,
                         "a dropped patch was pushed anyway, which cannot happen and must be said rather "
                         "than trusted")

    def test_the_bound_is_two_attempts_and_then_a_named_refusal(self):
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho 'rejected: this origin refuses every ref update' >&2\nexit 1\n",
                        encoding="utf-8")
        hook.chmod(0o755)
        (self.a / "docs" / "evidence" / "ci" / "900.json").write_text("ours\n", encoding="utf-8")
        with self.no_config:
            with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
                R.commit_update("evidence: file the bundle", root=self.a, dry_run=False, push=True,
                                branch="main", author_name="BotA", author_email="a@example.invalid")
        message = str(caught.exception)
        self.assertIn("2 time(s)", message)
        self.assertIn("artifact", message, "a bounded retry that does not say where the evidence still "
                                           "lives leaves the next person searching the run for it")


    def test_a_ref_the_remote_lacks_is_refused_not_created(self) -> None:
        """The recovery may move a branch; it may never bring one into existence.

        `branch` arrives from a workflow input, and `git push origin HEAD:refs/heads/<name>` *creates* what
        it cannot fast-forward. A mistyped name, or a run triggered on a tag, would then publish a new
        branch under an automation's identity -- an action this job has no authority to take, and one no
        later reader would describe as a filing. So the remote is consulted first.
        """
        self.write_and_commit(self.b, "docs/evidence/ci/901.json", "from b\n", "BotB")
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(self.a, "main-typo", "Bot", "bot@example.invalid",
                        paths=["docs/evidence/ci/901.json"])
        self.assertIn("does not create branches", str(caught.exception))
        listed = subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse", "--verify",
                                "-q", "refs/heads/main-typo"], capture_output=True, text=True,
                               check=False)
        self.assertNotEqual(0, listed.returncode,
                            "the refusal still created the ref, which makes the guard decorative")

    def test_an_unreadable_remote_stays_the_remote_own_error(self) -> None:
        """Three answers, so a broken URL is never reported as a missing branch.

        `git ls-remote --exit-code` is silent about *why* it failed: the ref is absent, or the remote cannot
        be read. Reading the second as the first would replace "does not appear to be a git repository" with
        a confident statement that the branch does not exist -- a new wrong fact invented to dodge an old one,
        and the kind of wording a reader acts on.
        """
        broken = self.tmp / "broken"
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", str(broken)],
                       check=True, capture_output=True, text=True)
        subprocess.run(["git", "remote", "add", "origin", str(self.tmp / "nowhere.git")], cwd=broken,
                       check=True, capture_output=True, text=True)
        self.assertEqual("unreadable", R.remote_branch_state(broken, "main"))
        (broken / "f.txt").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=broken, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=B", "-c", "user.email=b@example.invalid",
                        "commit", "-q", "-m", "work"], cwd=broken, check=True,
                       capture_output=True, text=True)
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(broken, "main", "B", "b@example.invalid", paths=["f.txt"])
        self.assertIn("does not appear to be a git repository", str(caught.exception),
                      "the remote's own complaint was overwritten by ours")

    def test_already_upstream_is_a_compared_claim_not_an_inference(self) -> None:
        """"Nothing left to push" has two causes, and only one of them means the evidence is filed.

        A rebase drops a commit whose patch is already upstream, and it drops an empty one for the same
        price. The old code reported either as `already_upstream`, which is how a run goes green while the
        bundle it meant to file was never staged -- a false record is worse than a red run, because the red
        one is looked at. So each path is compared blob-for-blob against the new tip, and a path the commit
        never changed is refused outright.
        """
        ci = self.a / "docs" / "evidence" / "ci"
        ci.mkdir(parents=True, exist_ok=True)
        # A staged nothing at all yet names a file as filed: the list and the commit disagree.
        (ci / "902.json").write_text("nobody staged me\n", encoding="utf-8")
        subprocess.run(["git", "-c", "user.name=BotA", "-c", "user.email=a@example.invalid",
                        "commit", "-q", "--allow-empty", "-m", "evidence: nothing at all"], cwd=self.a,
                       check=True, capture_output=True, text=True)
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(self.a, "main", "BotA", "a@example.invalid",
                        paths=["docs/evidence/ci/does-not-exist.json"])
        self.assertIn("unchanged by HEAD", str(caught.exception))
        # The real false-positive shape: a commit whose patch the moved tip already carries, so the rebase
        # drops it and the only honest answer is "already upstream" -- *provided the bytes are compared*.
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD^"], cwd=self.a, check=True,
                       capture_output=True, text=True)
        self.write_and_commit(self.b, "docs/evidence/ci/901.json", "from b\n", "BotB")
        subprocess.run(["git", "merge", "-q", "--ff-only", "origin/main"], cwd=self.a, check=False,
                       capture_output=True, text=True)
        (ci / "903.json").write_text("ours, and theirs\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.a, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=BotA", "-c", "user.email=a@example.invalid",
                        "commit", "-q", "-m", "evidence: file a path the tip lacks"], cwd=self.a,
                       check=True, capture_output=True, text=True)
        # The tip does not carry 903.json, so this is a real filing: it goes through, not through the
        # already-upstream door.
        outcome = R.push_head(self.a, "main", "BotA", "a@example.invalid",
                              paths=["docs/evidence/ci/903.json"])
        self.assertTrue(outcome["pushed"], outcome)
        self.assertFalse(outcome.get("already_upstream"),
                         "a path the new tip does not carry was called already upstream")
        # And the vacuous moment: the tip really does carry the patch, the rebase drops the commit, and this
        # caller named no path to compare. `already_upstream` would then be a claim about an empty list --
        # the one answer that turns "nothing was staged" into "the evidence is on the branch".
        self.write_and_commit(self.b, "docs/evidence/ci/905.json", "from b\n", "BotB")
        (ci / "905.json").write_text("from b\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.a, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=BotA", "-c", "user.email=a@example.invalid",
                        "commit", "-q", "-m", "evidence: bytes the tip already had"], cwd=self.a,
                       check=True, capture_output=True, text=True)
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(self.a, "main", "BotA", "a@example.invalid", paths=[])
        self.assertIn("nothing was staged", str(caught.exception),
                      "a filing with no paths at all was reported as already carried by the branch")

    def rewrite_origin_through(self, work, message):
        """Replace `main` on the shared origin with an orphan commit from `work`, dropping the seed.

        Only the test force-pushes, and only to a bare repository in a temporary directory: the point is to
        hand `push_head` a branch whose tip no longer contains the commit the filing sits on top of, which is
        the state a rebase cannot answer and a force flag could overwrite.
        """
        subprocess.run(["git", "-c", "user.name=Rewriter", "-c", "user.email=rewrite@example.invalid",
                        "checkout", "-q", "--orphan", "rewrite"], cwd=work, check=True,
                       capture_output=True, text=True)
        (work / "README.md").write_text("rewritten\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=work, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=Rewriter", "-c", "user.email=rewrite@example.invalid",
                        "commit", "-q", "-m", message], cwd=work, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "push", "-q", "-f", "origin", "HEAD:refs/heads/main"], cwd=work, check=True,
                       capture_output=True, text=True)

    def commit_on(self, work, path, text, who):
        """Commit a filing on `work` and push nothing: the push is the thing under test."""
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text, encoding="utf-8")
        with self.no_config:
            R.commit_update(f"evidence: file the bundle from {who}", root=work, dry_run=False, push=False,
                            branch="main", author_name=who, author_email=f"{who}@example.invalid")
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True,
                              check=True).stdout.strip()

    def test_a_rewritten_origin_is_refused_and_its_history_is_left_alone(self) -> None:
        """Campaign 33's R4 gap, closed at the level of the outcome: the remote keeps the rewrite.

        The seed is replaced on origin by `b`, so `a`'s filing commit no longer descends from anything the
        branch holds. `push_head` must refuse -- and, this being the safety property rather than a report,
        origin must still be holding the rewritten commit afterwards, with our filing nowhere on it. Under the
        R4 mutation that adds `--force` to the push, the very first push wins, the ancestor guard is never
        consulted, and `git log main` on origin answers with our history instead of the human's: red here.
        """
        subprocess.run(["git", "pull", "-q", "origin", "main"], cwd=self.b, check=True,
                       capture_output=True, text=True)
        head = self.commit_on(self.a, "docs/evidence/ci/900.json", "from a\n", "BotA")
        self.rewrite_origin_through(self.b, "rewritten by a human")
        with self.assertRaises(R.ActionError) as caught:
            R.push_head(self.a, "main", "BotA", "bot@example.invalid",
                        paths=["docs/evidence/ci/900.json"])
        self.assertIn("does not contain", str(caught.exception))
        self.assertEqual(self.origin_log(1), ["rewritten by a human"],
                         "the tool overwrote a rewritten branch instead of refusing it")
        inside = subprocess.run(["git", "--git-dir", str(self.origin), "merge-base", "--is-ancestor",
                                 head, "main"], capture_output=True, text=True, check=False)
        self.assertNotEqual(0, inside.returncode,
                            "the filing commit is on a branch that never asked for it")

    def test_a_rewritten_origin_is_refused_even_when_a_lease_would_have_performed(self) -> None:
        """The sharper half of the same scenario: knowledge is not permission.

        Here `a` has fetched, so its remote-tracking ref *matches* origin exactly -- the one condition
        `--force-with-lease` exists to satisfy, and the reason Campaign 33's R4 mutant survived: with a stale
        tracking ref the lease fails on its own and no test can tell the flag's absence from its presence.
        Fetched and lease-satisfiable, the tool must still refuse, because a branch that dropped our parent is
        not a race to rebase over. Adding `--force-with-lease` to the push reddens this case and is the
        evidence that the pair of them, not a grep for the flag, is what holds the property.
        """
        subprocess.run(["git", "pull", "-q", "origin", "main"], cwd=self.b, check=True,
                       capture_output=True, text=True)
        head = self.commit_on(self.a, "docs/evidence/ci/900.json", "from a\n", "BotA")
        self.rewrite_origin_through(self.b, "rewritten while a watched")
        subprocess.run(["git", "fetch", "-q", "--no-tags", "origin",
                        "+refs/heads/main:refs/remotes/origin/main"], cwd=self.a, check=True,
                       capture_output=True, text=True)
        with self.assertRaises(R.ActionError) as caught:
            R.push_head(self.a, "main", "BotA", "bot@example.invalid",
                        paths=["docs/evidence/ci/900.json"])
        self.assertIn("does not contain", str(caught.exception))
        self.assertEqual(self.origin_log(1), ["rewritten while a watched"])
        self.assertEqual("refs/remotes/origin/main", subprocess.run(
            ["git", "for-each-ref", "--format=%(refname)", "refs/remotes/origin/main"], cwd=self.a,
            capture_output=True, text=True, check=True).stdout.strip())
        inside = subprocess.run(["git", "--git-dir", str(self.origin), "merge-base", "--is-ancestor",
                                 head, "main"], capture_output=True, text=True, check=False)
        self.assertNotEqual(0, inside.returncode)

    def test_a_policy_refusal_is_not_mistaken_for_a_race(self) -> None:
        """`! [rejected]` is git's word for every refused update; a race is only one of them.

        GitHub's branch protection answers a push with `remote: error: GH006: Protected branch update
        failed` *inside* a `! [rejected]` line, which is the same shape as "someone pushed first". Reading
        only the word `rejected` spends the retry rebasing over a policy that has nothing to do with
        ordering, and reports `was rejected 2 time(s)` where the remote had already stated the reason -- a
        diagnosis invented from a classification, on a job whose whole duty is to report what happened.
        """
        counter = self.origin / "hook-count"
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nn=$(cat '%s' 2>/dev/null || echo 0)\necho $((n+1)) > '%s'\n"
                        "echo 'remote: error: GH006: Protected branch update failed for refs/heads/main.' "
                        ">&2\nexit 1\n" % (counter, counter), encoding="utf-8")
        hook.chmod(0o755)
        (self.a / "docs" / "evidence" / "ci" / "900.json").parent.mkdir(parents=True, exist_ok=True)
        (self.a / "docs" / "evidence" / "ci" / "900.json").write_text("ours\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.a, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=BotA", "-c", "user.email=a@example.invalid",
                        "commit", "-q", "-m", "evidence: file the bundle"], cwd=self.a, check=True,
                       capture_output=True, text=True)
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(self.a, "main", "BotA", "a@example.invalid",
                        paths=["docs/evidence/ci/900.json"])
        message = str(caught.exception)
        self.assertIn("GH006", message, "the remote's own sentence was replaced by ours")
        self.assertIn("a rebase cannot change", message)
        self.assertNotIn("2 time(s)", message,
                         "a policy was retried as if it were a race")
        self.assertEqual("1", counter.read_text(encoding="utf-8").strip(),
                         "the push was attempted twice against a refusal that could not change")

    def test_a_tip_that_dropped_our_base_is_not_a_race_to_rebase_over(self) -> None:
        """Filing rebases onto a branch that still contains the commit the run was built from.

        A rewritten history and an ordinary race look identical from the client: both arrive as a rejected
        non-fast-forward. The recovery for a race is to put our commit on top; done onto a rewrite, that
        publishes a filing whose ancestry is fiction -- the run id and commit sha in `bundle.json` would
        point at a build the branch never contained. So ancestry is checked after the fetch, and a tip that
        does not contain our base aborts nothing and pushes nothing.
        """
        filed = self.write_and_commit(self.a, "docs/evidence/ci/900.json", "from a\n", "BotA")
        self.assertTrue(filed["pushed"])
        # B replaces the branch with an orphan: one commit, none of A's history in it.
        orphan = self.tmp / "orphan"
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", str(orphan)], check=True,
                       capture_output=True, text=True)
        (orphan / "docs").mkdir()
        (orphan / "docs" / "rewritten.md").write_text("new line of history\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=orphan, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=BotB", "-c", "user.email=b@example.invalid",
                        "commit", "-q", "-m", "evidence: a rewritten tip"], cwd=orphan, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "push", "-q", "--force", str(self.origin), "HEAD:refs/heads/main"],
                       cwd=orphan, check=True, capture_output=True, text=True)
        (self.a / "docs" / "evidence" / "ci" / "903.json").parent.mkdir(parents=True, exist_ok=True)
        (self.a / "docs" / "evidence" / "ci" / "903.json").write_text("from a again\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.a, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=BotA", "-c", "user.email=a@example.invalid",
                        "commit", "-q", "-m", "evidence: file after the rewrite"], cwd=self.a, check=True,
                       capture_output=True, text=True)
        before = self.origin_log(1)[0]
        with self.assertRaises(R.ActionError) as caught:  # type: ignore[attr-defined]
            R.push_head(self.a, "main", "BotA", "a@example.invalid",
                        paths=["docs/evidence/ci/903.json"])
        self.assertIn("does not contain", str(caught.exception))
        self.assertEqual(before, self.origin_log(1)[0], "the refusal still moved the branch")


class HostedRowOrderTests(unittest.TestCase):
    """Which filed record the two CI rows speak for, when several workflows file into one directory.

    `docs/evidence/ci/` holds `build` and `windows app` records alike, ordered by when they finished, and the
    `windows app` ones arrive minutes earlier. Two rows used to follow that order blindly: the Hosted CI row
    could render an application run as the project's suite verdict (with the test count silently gone, because
    that workflow prints no `Ran N` line), and the Release-readiness row degraded from a read fact -- "the
    `publish release assets` job was `skipped`" -- to "publication unknown", because the newest record happened
    to be from a workflow that has no such job. Both rows now name what they read (docs/TEST_RESULTS.md §132).
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "docs" / "evidence" / "ci"
        self.dir.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def file(self, run_id, workflow, completed_at, jobs, host_tests=None, conclusion="success",
             head_sha="0" * 40):
        record = {"schema": "pc5.ci/1", "run_id": run_id, "workflow": workflow,
                  "event": "push", "branch": "arena/x", "head_sha": head_sha,
                  "conclusion": conclusion, "started_at": completed_at, "completed_at": completed_at,
                  "jobs": jobs}
        if host_tests:
            record["host_tests"] = host_tests
        (self.dir / f"{run_id}.json").write_text(json.dumps(record), encoding="utf-8")

    def test_a_later_application_run_does_not_become_the_suite_verdict(self) -> None:
        self.file(10, "build.yml", "2026-12-02T05:00:00Z",
                  [{"name": "build and verify", "conclusion": "success"}],
                  {"ran": 1857, "result": "OK", "skipped": 13}, head_sha="a" * 40)
        self.file(11, "windows-app.yml", "2026-12-02T06:00:00Z",
                  [{"name": "PC5.exe builds and packages on Windows", "conclusion": "success"}],
                  head_sha="b" * 40)
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(10, summary["run_id"], "the newest record is not the one holding the suite")
        self.assertIn("1857 host tests OK", summary["text"], summary["text"])
        self.assertIn("windows app", summary["text"],
                      "the later run has to be visible, or the row hides a measurement that happened")
        self.assertIn("`windows app`", summary["text"])

    def test_both_sides_of_the_later_run_comparison_read_the_same_field_chain(self) -> None:
        """The figure's own instant is taken through `_when` too, or an older record is announced as later.

        A figure with no completion is not hypothetical: a tallied record filed mid-flight (the shape §136 forced)
        has `completed_at: null` and a `last_seen_at`. If the comparison used `completed_at` for the figure and the
        chain for the candidates, the figure would sit at the epoch and every other record would be reported as
        arriving after it -- a row that invents sequence out of one asymmetric line of code.
        """
        figure = {"schema": "pc5.ci/1", "run_id": 30, "workflow": "build.yml", "event": "push",
                  "branch": "arena/x", "head_sha": "e" * 40, "conclusion": "in_progress",
                  "started_at": "2026-12-02T07:00:00Z", "completed_at": None,
                  "last_seen_at": "2026-12-02T09:00:00Z", "jobs": [],
                  "host_tests": {"ran": 1907, "result": "OK", "skipped": 13}}
        (self.dir / "30.json").write_text(json.dumps(figure), encoding="utf-8")
        self.file(31, "windows-app.yml", "2026-12-02T08:00:00Z",
                  [{"name": "PC5.exe builds and packages on Windows", "conclusion": "success"}],
                  head_sha="f" * 40)
        older = json.loads((self.dir / "31.json").read_text(encoding="utf-8"))
        older["completed_at"] = None
        older["last_seen_at"] = "2026-12-02T08:00:00Z"
        (self.dir / "31.json").write_text(json.dumps(older), encoding="utf-8")
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(30, summary["run_id"], "the tallied record is the figure even mid-flight")
        self.assertNotIn("\u00b7", summary["text"],
                         "a record that ended before the figure was last seen is not a later run: " + summary["text"])

    def test_a_record_with_no_completion_still_sorts_after_the_older_figure(self) -> None:
        """Nulling `completed_at` for a run in flight must not slide it to the bottom of the ordering.

        The row's later-run clause is the only place a reader learns that something followed the figure, and that
        clause is chosen by sort order. Sorting on `completed_at` alone would treat `null` as the epoch, drop the
        unfinished record behind the tallied one, and let the row report an older run as the last word -- so the key
        falls back to `last_seen_at`, then `started_at`, all of them fields of the filed file and none a live read.
        """
        self.file(20, "build.yml", "2026-12-02T05:00:00Z",
                  [{"name": "build and verify", "conclusion": "success"}],
                  {"ran": 1907, "result": "OK", "skipped": 13}, head_sha="c" * 40)
        in_flight = {"schema": "pc5.ci/1", "run_id": 21, "workflow": "build.yml", "event": "push",
                     "branch": "arena/x", "head_sha": "d" * 40, "conclusion": "in_progress",
                     "started_at": "2026-12-02T09:05:38Z", "completed_at": None,
                     "last_seen_at": "2026-12-02T09:10:20Z", "jobs": []}
        (self.dir / "21.json").write_text(json.dumps(in_flight), encoding="utf-8")
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(20, summary["run_id"], "an unfinished record must not become the figure")
        self.assertIn("1907 host tests OK", summary["text"], summary["text"])
        self.assertIn("in_progress", summary["text"],
                      "the run still going has to be named, or the row hides that something followed")

    def test_the_later_run_clause_is_a_claim_about_time_and_workflow(self) -> None:
        """Three orders, three sentences, none of them invented.

        `later` is the row's only way of admitting that a faster workflow filed something after the suite. The
        first version took "the next record in the directory", which is *older* whenever the newest record is
        itself the build one -- and a row about a run that finished earlier is not a caveat, it is a false
        statement. A later build record is also not worth naming: it is the same measurement, superseded.
        """
        self.file(30, "build.yml", "2026-12-02T05:00:00Z", [{"name": "b", "conclusion": "success"}],
                  {"ran": 1870, "result": "OK", "skipped": 13}, head_sha="c" * 40)
        self.file(31, "build.yml", "2026-12-02T06:00:00Z", [{"name": "b", "conclusion": "success"}],
                  {"ran": 1871, "result": "OK", "skipped": 13}, head_sha="d" * 40)
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(31, summary["run_id"], "the newest build record is the figure")
        self.assertNotIn("finished later", summary["text"],
                         "a later run of the *same* workflow is a newer measurement, not a second event")
        self.assertIn("1871", summary["text"])

    def test_an_earlier_application_run_is_not_reported_as_happening_after(self) -> None:
        self.file(32, "windows-app.yml", "2026-12-02T05:00:00Z",
                  [{"name": "app", "conclusion": "success"}], head_sha="e" * 40)
        self.file(33, "build.yml", "2026-12-02T06:00:00Z", [{"name": "b", "conclusion": "success"}],
                  {"ran": 1872, "result": "OK", "skipped": 13}, head_sha="f" * 40)
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(33, summary["run_id"])
        self.assertNotIn("finished later", summary["text"], summary["text"])
        self.assertIsNone(summary["later_run"])

    def test_a_cancelled_run_that_filed_nothing_is_named_and_not_adopted(self) -> None:
        """The newest build record is not the same thing as the newest build *measurement*.

        Filed for real at `95543bc`: a push run cancelled with zero jobs, twelve minutes after the run that
        measured 1896. Read as the figure it would have replaced the number with an apology about a tally, and
        a reader would have lost the suite result to a scheduling event -- the mirror image of the row's other
        hazard, where a fast application run used to become the verdict. So the row takes the newest tallied
        build record and names the newer empty one.
        """
        self.file(50, "build.yml", "2026-12-02T07:14:18Z", [{"name": "b", "conclusion": "success"}],
                  {"ran": 1888, "result": "OK", "skipped": 13}, head_sha="a1" * 20)
        self.file(51, "build.yml", "2026-12-02T07:35:13Z", [], conclusion="cancelled",
                  head_sha="b2" * 20)
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(50, summary["run_id"], "a run with no jobs is not the project's CI verdict")
        self.assertEqual("green", summary["light"])
        self.assertIn("1888 host tests OK", summary["text"])
        self.assertIn("a later `build` run", summary["text"], summary["text"])
        self.assertIn("carrying no suite tally", summary["text"])
        self.assertEqual(1, summary["later_count"])

    def test_several_later_runs_are_counted_as_well_as_named(self) -> None:
        """Naming only the newest of several would be a row that under-reports its own staleness."""
        self.file(52, "build.yml", "2026-12-02T07:00:00Z", [{"name": "b", "conclusion": "success"}],
                  {"ran": 1890, "result": "OK", "skipped": 13}, head_sha="c3" * 20)
        self.file(53, "windows-app.yml", "2026-12-02T07:20:00Z",
                  [{"name": "app", "conclusion": "success"}], head_sha="d4" * 20)
        self.file(54, "build.yml", "2026-12-02T07:40:00Z", [], conclusion="action_required",
                  head_sha="e5" * 20)
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(52, summary["run_id"])
        self.assertEqual(2, summary["later_count"])
        self.assertIn("2 later runs, the newest a `build` run", summary["text"], summary["text"])
        self.assertNotIn("a later `build` run", summary["text"],
                         "one-at-a-time phrasing for two records is a count that hides a record")

    def test_untallied_build_records_are_reported_as_the_only_thing_filed(self) -> None:
        """When nothing has a tally, say that -- do not quietly adopt the newest empty run's shape."""
        self.file(55, "build.yml", "2026-12-02T08:00:00Z", [], conclusion="cancelled", head_sha="f6" * 20)
        summary = C.hosted_summary(self.tmp)
        self.assertIn("no suite tally in any filed build record", summary["text"], summary["text"])
        self.assertEqual("amber", summary["light"])
        self.assertIn("CANCELLED", summary["text"])

    def test_a_record_written_before_the_workflow_key_exists_is_still_the_figure(self) -> None:
        """Backwards compatibility has to have a case, or it is a guess about the past.

        `workflow` entered the record with §131's parser, so a record predating it names no workflow at all,
        and `hosted_summary` reads such a record as a build run. The measured census behind the clause: all 16
        committed records in `docs/evidence/ci/` carry the key (`grep -L '"workflow"'` returns nothing), so
        the clause is not carrying a legacy file that exists today -- it is what keeps a record that ever loses
        the key (written by hand, or by a `record` call whose API response had no `name`) from silently
        stopping being the figure the row reports. Which is a behaviour, and a behaviour needs a case.
        """
        (self.dir / "9.json").write_text(json.dumps({"schema": "pc5.ci/1", "run_id": 9, "event": "push",
                                                      "branch": "arena/x", "head_sha": "9" * 40,
                                                      "conclusion": "success", "started_at": "2026-11-01T00:00:00Z",
                                                      "completed_at": "2026-11-01T00:00:00Z",
                                                      "host_tests": {"ran": 1748, "result": "OK", "skipped": 14},
                                                      "jobs": []}), encoding="utf-8")
        # ...so the fixture has to put the application run *after* the old build record. Make it the older of
        # the two and `next((r for r in runs if _is_build(r)), runs[0])` still lands on the build record by
        # way of its fallback, and the clause stays invisible: the first version of this case did exactly
        # that, and the mutation survived it. A case no deletion can redden is a comment with an assert in it.
        self.file(40, "windows-app.yml", "2026-12-01T00:00:00Z", [{"name": "app", "conclusion": "success"}])
        summary = C.hosted_summary(self.tmp)
        self.assertEqual(9, summary["run_id"], "a record with no `workflow` key is not a stranger to be skipped")
        self.assertIn("1748 host tests OK", summary["text"], summary["text"])

    def test_a_zero_job_build_record_says_there_is_no_tally(self) -> None:
        """The cancelled-and-filed case, which the row reaches whenever a filing dies before its suite.

        `docs/evidence/ci/` holds two of these (`46813983500`, `46813988526`): a build run cancelled with zero
        jobs, whose record therefore has no `host_tests` at all. The row must say the tally is missing rather
        than fall back to the "no hosted record filed" wording -- the record *is* filed, and the light has to
        stay amber for the cancellation, or the row would report a healthy-looking run that never ran.
        """
        self.file(41, "build.yml", "2026-12-02T08:00:00Z", [], conclusion="cancelled")
        summary = C.hosted_summary(self.tmp)
        self.assertIn("no suite tally", summary["text"], summary["text"])
        self.assertIn("CANCELLED", summary["text"])
        self.assertEqual("amber", summary["light"])
        self.assertNotIn("no hosted record filed", summary["text"])

    def test_a_build_record_without_a_tally_says_so(self) -> None:
        """Pre-§131 records carry `ran` and no verdict; the row must not render that as a mystery mark."""
        self.file(12, "build.yml", "2026-12-02T07:00:00Z",
                  [{"name": "build and verify", "conclusion": "success"}], {"ran": 1848})
        summary = C.hosted_summary(self.tmp)
        self.assertIn("no verdict line", summary["text"], summary["text"])
        self.assertIn("1848", summary["text"])
        self.assertNotIn("?", summary["text"],
                         "a question mark is not a statement of what was missing")

    def test_publication_is_read_from_the_record_that_can_see_it(self) -> None:
        publish = {"name": "publish release assets", "conclusion": "skipped"}
        self.file(20, "build.yml", "2026-12-02T05:00:00Z",
                  [{"name": "build and verify", "conclusion": "success"}, publish])
        self.file(21, "windows-app.yml", "2026-12-02T06:00:00Z",
                  [{"name": "PC5.exe builds and packages on Windows", "conclusion": "success"}])
        facts = C.publication_facts(self.tmp)
        self.assertEqual("not published", facts["state"], facts)
        self.assertEqual(20, facts["run_id"], "a workflow with no publish job was read as an absence of data")
        self.assertIn("was `skipped`", facts["reason"])

    def test_a_directory_of_records_with_no_publish_job_is_an_explicit_unknown(self) -> None:
        self.file(22, "windows-app.yml", "2026-12-02T06:00:00Z",
                  [{"name": "PC5.exe builds and packages on Windows", "conclusion": "success"}])
        facts = C.publication_facts(self.tmp)
        self.assertEqual("unknown", facts["state"])
        self.assertIn("1 filed record(s)", facts["reason"],
                      "the row has to say how many records it read and found nothing in")


class TipCarriesFilingTests(unittest.TestCase):
    """The proof behind `already_upstream`, read straight off the repository.

    `push_head()` enters its already-upstream answer on a *signal* -- a rebase that leaves
    `rev-list --count origin/B..HEAD` at zero -- and `tip_carries_filing()` is the *proof* that turns that
    signal into a claim about bytes. Under the one production caller the proof is provably redundant, and
    §132 states the argument: `git rebase` drops a commit only when applying it leaves no diff, so a whole
    dropped commit means every path it named already holds exactly those bytes at the tip. The function is
    tested directly anyway, for two reasons. A hand-run `commit --apply` builds its own path list, so the
    redundancy is a property of one caller and not of this function; and the state a reader most fears --
    the branch carries something *similar* and the tool calls it a filing -- is decided here, not by the
    signal. Deleting the comparison reddens this class, which is the mutation §131 recorded as surviving.

    Real blobs in a real bare repository, because "the tip carries it" is a statement about git objects.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True,
                       capture_output=True, text=True)
        self.work = self.tmp / "work"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True,
                       capture_output=True, text=True)
        (self.work / "README.md").write_text("base\n", encoding="utf-8")
        (self.work / "docs" / "evidence").mkdir(parents=True, exist_ok=True)
        self.publish("base")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, text):
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def publish(self, message, push=True):
        subprocess.run(["git", "add", "-A"], cwd=self.work, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "-q", "-m", message], cwd=self.work, check=True,
                       capture_output=True, text=True)
        if push:
            subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=self.work,
                           check=True, capture_output=True, text=True)
            subprocess.run(["git", "fetch", "-q", "origin"], cwd=self.work, check=True,
                           capture_output=True, text=True)

    def amend(self, message):
        subprocess.run(["git", "add", "-A"], cwd=self.work, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "-q", "--amend", "-m", message], cwd=self.work, check=True,
                       capture_output=True, text=True)

    def intended(self, *paths):
        return {path: R._blob(self.work, "HEAD", path) for path in paths}

    def test_the_tip_carrying_the_exact_blob_is_a_filing(self) -> None:
        self.write("docs/evidence/ci/900.json", "bundle\n")
        self.publish("evidence: file the bundle")
        self.assertEqual([], R.tip_carries_filing(self.work, "main",
                                                  self.intended("docs/evidence/ci/900.json")),
                         "a filing the branch holds byte for byte was reported as missing")

    def test_a_path_the_tip_lacks_is_never_already_upstream(self) -> None:
        """One commit, two files, and the branch only knows one of them.

        The amend puts both paths into a single commit that the remote has never seen, which is the shape a
        caller gets when its list describes the commit correctly and the branch still disagrees about part of
        it -- precisely the disagreement `already_upstream` must not be allowed to paper over.
        """
        self.write("docs/evidence/ci/900.json", "bundle\n")
        self.publish("evidence: file one bundle")
        self.write("docs/evidence/ci/901.json", "a second bundle\n")
        self.amend("evidence: file both bundles")
        self.assertEqual(["docs/evidence/ci/901.json"],
                         R.tip_carries_filing(self.work, "main",
                                              self.intended("docs/evidence/ci/900.json",
                                                            "docs/evidence/ci/901.json")))

    def test_a_similar_patch_is_not_the_same_bytes(self) -> None:
        """The near-miss: same lines, different whitespace, so the tip holds something *like* the filing.

        This is the state `already_upstream` must never describe. Git's 3-way merge does not treat the two as
        equal (measured on git 2.39: a whitespace-only divergence conflicts rather than dropping the commit),
        and a reader told "already upstream" about a bundle whose digest differs from the branch's would go
        looking for a `bundle.json` that does not exist. The blob ids here differ by construction, so the
        refusal is about content, not about a string comparison the test could accidentally satisfy.
        """
        self.write("docs/evidence/ci/900.json", "a\n  b\n")
        self.publish("evidence: two spaces")
        ours = "a\n\tb\n"
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.work, input=ours,
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertNotEqual(R._blob(self.work, "origin/main", "docs/evidence/ci/900.json"), blob,
                            "the fixture collapsed both contents to one object")
        self.assertEqual(["docs/evidence/ci/900.json"],
                         R.tip_carries_filing(self.work, "main", {"docs/evidence/ci/900.json": blob}),
                         "a whitespace variant at the tip satisfied the proof")

    def test_a_deletion_the_branch_already_applied_is_carried(self) -> None:
        """An intended blob of "" is a removal, and it is carried when the tip has no such path."""
        self.write("docs/evidence/ci/902.json", "temporary\n")
        self.publish("evidence: file, to be removed")
        (self.work / "docs" / "evidence" / "ci" / "902.json").unlink()
        self.publish("evidence: remove it")
        self.assertEqual([], R.tip_carries_filing(self.work, "main", {"docs/evidence/ci/902.json": ""}))

    def test_a_deletion_the_branch_has_not_applied_is_not_carried(self) -> None:
        self.write("docs/evidence/ci/900.json", "bundle\n")
        self.publish("evidence: file it")
        (self.work / "docs" / "evidence" / "ci" / "900.json").unlink()
        self.publish("evidence: remove it locally", push=False)
        self.assertEqual(["docs/evidence/ci/900.json"],
                         R.tip_carries_filing(self.work, "main", {"docs/evidence/ci/900.json": ""}),
                         "a removal the branch has not made was reported as carried")

    def test_the_proof_and_the_signal_agree_on_a_real_race(self) -> None:
        """End to end: the tip moves onto the same bytes, and the refusal does NOT fire.

        The other direction of the same relationship. Two clones, a real push order, and the filing that
        arrives second finds its own patch already upstream -- the signal says "nothing to push" and the
        proof says "carried", and `push_head()` is allowed to say `already_upstream` with the paths it
        checked. Both halves are asserted together because the defect this class guards is a disagreement
        between them, whichever way it falls.
        """
        other = self.tmp / "other"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True,
                       capture_output=True, text=True)
        (other / "docs" / "evidence" / "ci" / "903.json").parent.mkdir(parents=True, exist_ok=True)
        (other / "docs" / "evidence" / "ci" / "903.json").write_text("theirs\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=other, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-c", "user.name=O", "-c", "user.email=o@example.invalid",
                        "commit", "-q", "-m", "evidence: the same filing, first"], cwd=other, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=other, check=True,
                       capture_output=True, text=True)
        self.write("docs/evidence/ci/903.json", "theirs\n")
        outcome = R.commit_update("evidence: file the same bytes a second time", root=self.work,
                                  dry_run=False, branch="main",
                                  author_name="T", author_email="t@example.invalid")
        self.assertTrue(outcome["pushed"], outcome["reason"])
        self.assertTrue(outcome["already_upstream"], outcome)
        self.assertEqual(["docs/evidence/ci/903.json"], outcome["verified_paths"])
        self.assertEqual([], R.tip_carries_filing(self.work, "main",
                                                  self.intended("docs/evidence/ci/903.json")))


class RecordToolTests(unittest.TestCase):
    """Part 11, as a runnable cycle: the fixtures are synthetic, the code path is real."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.run = {"id": 900, "event": "push", "head_branch": "main",
                    "head_sha": "0123456789abcdef0123456789abcdef01234567",
                    "status": "completed", "conclusion": "success", "run_attempt": 1,
                    "run_started_at": "2026-11-27T00:00:00Z",
                    "updated_at": "2026-11-27T00:25:00Z",
                    "path": ".github/workflows/build.yml"}
        self.jobs = [
            {"id": 1, "name": "build and verify", "conclusion": "success",
             "started_at": "2026-11-27T00:00:03Z", "completed_at": "2026-11-27T00:25:00Z",
             "steps": [{"conclusion": "success"}] * 20 + [{"conclusion": "skipped"}] * 2,
             "annotations": [{"body": "Ran 1227 tests in 485.350s"},
                             {"body": "OK (skipped=13)"}]},
            {"id": 2, "name": "UEFI boot under genuine OVMF", "conclusion": "success",
             "steps": [{"conclusion": "success"}]},
            {"id": 3, "name": "publish release assets", "conclusion": "skipped", "steps": []},
        ]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_verified_run_is_recorded_with_its_real_tally(self):
        record = R.build_record(self.run, self.jobs)
        # The record carries the verdict *and* the line it was read from, with the job that published it:
        # a number without its sentence cannot be put beside the API by a reader who has only the file.
        self.assertEqual(record["host_tests"], {
            "ran": 1227, "seconds": 485.35, "result": "OK", "skipped": 13,
            "annotation": "Ran 1227 tests in 485.350s / OK (skipped=13)",
            "job": "build and verify"})
        self.assertEqual(record["conclusion"], "success")
        publish = [j for j in record["jobs"] if j["name"] == "publish release assets"][0]
        self.assertEqual(publish["conclusion"], "skipped", "a skipped job must stay skipped")

    def test_the_published_one_line_verdict_is_read_as_a_pair(self) -> None:
        """The shape the API really returns, not the shape a log has.

        `tools/host_tally.py --github` publishes the count and the verdict as ONE annotation
        (`Ran 1853 tests in 508.048s / OK (skipped=13)`), and GitHub files it in `message` with `body`
        null. The record tool read annotations with its own two patterns -- `"Ran "` in the text, the text
        *starting* with `OK` -- which matched a hand-made two-annotation fixture and matched nothing real:
        every record the hosted filing job wrote carried `ran` and no verdict, and the published dashboard
        rendered `1853 host tests ?`. Measured against run `46814124622`, whose annotation this is.
        """
        jobs = [{"id": 1, "name": "build and verify", "conclusion": "success", "steps": [],
                 "annotations": [{"annotation_level": "notice", "path": ".github", "start_line": 2650,
                                  "body": None,
                                  "message": "Ran 1853 tests in 508.048s / OK (skipped=13)"}]}]
        tests = R.build_record(self.run, jobs)["host_tests"]
        self.assertEqual(1853, tests["ran"])
        self.assertEqual("OK", tests.get("result"), "the verdict was lost again")
        self.assertEqual(13, tests.get("skipped"))
        self.assertEqual(508.048, tests["seconds"])
        self.assertEqual(".github:2650", tests["annotation_path"])
        self.assertEqual("Ran 1853 tests in 508.048s / OK (skipped=13)", tests["annotation"])

    def test_a_count_with_no_verdict_is_recorded_as_a_gap(self) -> None:
        """"Ran N" alone is not a pass, and the record says so instead of saying nothing.

        The other half of the same defect: a run whose suite died between the count and the verdict used to
        produce a record that looked merely unfinished. `gap` keeps the reason, so a reader of the
        dashboard sees a stated hole rather than a number to be read generously.
        """
        jobs = [{"id": 1, "name": "build and verify", "conclusion": "success", "steps": [],
                 "annotations": [{"annotation_level": "notice", "message": "Ran 12 tests in 0.501s"}]}]
        tests = R.build_record(self.run, jobs)["host_tests"]
        self.assertEqual(12, tests["ran"])
        self.assertNotIn("result", tests, "a verdict was invented for a run that printed none")
        self.assertIn("no status line", tests["gap"], tests)

    def test_a_failed_verdict_keeps_its_details(self) -> None:
        """`FAILED (failures=2)` is recorded as failed, with the numbers, not as a bare count."""
        jobs = [{"id": 1, "name": "build and verify", "conclusion": "failure", "steps": [],
                 "annotations": [{"annotation_level": "notice",
                                  "message": "Ran 1853 tests in 508.048s / FAILED (failures=2)"}]}]
        tests = R.build_record(self.run, jobs)["host_tests"]
        self.assertEqual("FAILED", tests["result"])
        self.assertEqual("failures=2", tests["details"],
                         "the count without its failure list reads like a pass one grep away")

    def test_a_cancelled_run_is_recorded_as_cancelled(self):
        run = dict(self.run, conclusion="cancelled", status="completed")
        jobs = [dict(self.jobs[0], conclusion="cancelled")]
        record = R.build_record(run, jobs)
        self.assertEqual(record["conclusion"], "cancelled")
        self.assertEqual(record["jobs"][0]["steps_failed"], 0)  # steps were not run, not failed

    def test_a_runner_ceiling_is_not_recorded_as_a_failing_step(self):
        """A step the runner killed is counted where a reader will not mistake it for a broken test.

        Two live `windows app` guest jobs on 2026-12-02 each ended with one step `cancelled` after the 40-minute
        job ceiling, and the shipped counter lumped `cancelled` and `timed_out` into `steps_failed` -- so the filed
        record said a step had failed when no step failed. Both counts are asserted here in both directions: the
        ceiling case must not read as a failure, and a real failure must not be softened into a cancellation.
        """
        stalled = [dict(self.jobs[0], conclusion="cancelled",
                        steps=[{"conclusion": "success"}] * 12 + [{"conclusion": "cancelled"}]
                              + [{"conclusion": "skipped"}] * 5)]
        record = R.build_record(dict(self.run, status="completed", conclusion="cancelled"), stalled)
        self.assertEqual(record["jobs"][0]["steps_failed"], 0,
                         "a job killed by the runner's ceiling has no failing step")
        self.assertEqual(record["jobs"][0]["steps_cancelled"], 1)
        self.assertEqual(record["jobs"][0]["steps_skipped"], 5)
        self.assertEqual(record["jobs"][0]["steps_success"], 12)
        self.assertEqual(record["conclusion"], "cancelled")
        # and the mirror: a step that genuinely failed is still a failure, not a cancellation
        broken = [dict(self.jobs[0], conclusion="failure",
                       steps=[{"conclusion": "success"}] * 6 + [{"conclusion": "failure"},
                                                                {"conclusion": "timed_out"}])]
        record = R.build_record(dict(self.run, status="completed", conclusion="failure"), broken)
        self.assertEqual(record["jobs"][0]["steps_failed"], 1)
        self.assertEqual(record["jobs"][0]["steps_cancelled"], 1,
                         "`timed_out` belongs with the ceiling, not with a test that returned non-zero")

    def test_the_record_is_written_once_and_stable(self):
        record = R.build_record(self.run, self.jobs)
        first = R.write_record(record, self.tmp)
        payload = first.read_text(encoding="utf-8")
        R.write_record(record, self.tmp)
        self.assertEqual(first.read_text(encoding="utf-8"), payload)
        self.assertEqual(first.name, "900.json")

    def test_a_run_that_has_not_finished_is_never_drawn_as_green(self):
        """An incomplete verification is recorded faithfully and stays non-committal."""
        run = dict(self.run, status="in_progress", conclusion=None)
        record = R.build_record(run, self.jobs)
        self.assertEqual(record["conclusion"], "in_progress")
        tmp = self.tmp / "inflight"
        R.write_record(record, tmp)
        hosted = C.hosted_summary(tmp)
        self.assertNotEqual(hosted["light"], "green")
        self.assertNotIn("SUCCESS", hosted["text"])
        # and the policy refuses to publish from it
        self.assertEqual(R.decide(str(record["conclusion"]), ["kernel64/x.c"], True)["action"],
                         "refuse")

    def test_an_unfinished_run_owns_no_completion_timestamp(self):
        """A run that has not ended cannot have a completion, and the record has to say so in its fields.

        `test_a_run_that_has_not_finished_is_never_drawn_as_green` already holds the verdict line; this one is about
        the *timestamps*, because the API's `updated_at` is a last-write stamp and the shipped record put it in
        `completed_at` regardless. A reader who subtracts `started_at` from that gets a duration for a run with no
        end -- which is not hypothetical: a live record filed mid-flight on 2026-12-02 read 09:05:38Z to
        09:10:20Z, five minutes of a suite that takes thirty, and the run it described was still going.
        """
        run = dict(self.run, status="in_progress", conclusion=None)
        record = R.build_record(run, self.jobs)
        self.assertIsNone(record["completed_at"], "a completion was invented out of an `updated_at`")
        self.assertEqual(record["last_seen_at"], self.run["updated_at"])
        self.assertEqual(record["started_at"], self.run["run_started_at"])
        self.assertEqual(record["conclusion"], "in_progress")
        # a finished run keeps the completion it really has, and the stamp keeps its own name beside it
        done = R.build_record(self.run, self.jobs)
        self.assertEqual(done["completed_at"], self.run["updated_at"])
        self.assertEqual(done["last_seen_at"], self.run["updated_at"])

    def test_the_guard_refuses_a_progress_commit(self):
        self.assertFalse(R.guard("docs: refresh the progress dashboard at 0123456", "")["proceed"])

    # --- the live `--run-id` path -------------------------------------------------------
    # Everything above drives `record` through fixtures, which is why the bug these tests
    # exist for survived every gate: the CI-only branch that calls `gh api` was never
    # executed, and on the first real `workflow_run` (2026-11-27) it built the endpoint
    # `"…/jobs --paginate --jq '.jobs'"` -- one argv element, spaces and all -- which the
    # API answers with 404 because `subprocess.run` gets no shell to split it.  These cases
    # run that branch with `_run` replaced, so the assertion is on the arguments `gh` would
    # be handed, with no network and no credential.

    def drive_record(self, payloads: dict | None = None):
        """Run `record --run-id 900` with `_run` stubbed; return (argvs, exception-or-None).

        Responses are keyed by the *tail* of the endpoint (`run`, `jobs`, `annotations`),
        matched after the query string is dropped: `/actions/runs/900` is a substring of
        `/actions/runs/900/jobs`, so a substring search would answer the wrong question and
        the fixture would prove nothing.
        """
        argvs: list[list[str]] = []
        original = R._run
        table = {"run": dict(self.run, id=900),
                 "jobs": {"total_count": len(self.jobs), "jobs": self.jobs},
                 "annotations": []}
        table.update(payloads or {})

        def fake(argv, cwd=None):
            argvs.append(list(argv))
            tail = argv[-1].split("repos/{owner}/{repo}", 1)[-1].split("?", 1)[0]
            for kind in ("jobs", "annotations", "run"):
                if tail.endswith(f"/{kind}") or (kind == "run" and tail.endswith("/runs/900")):
                    return json.dumps(table[kind])
            raise AssertionError(f"unexpected endpoint: {argv[-1]!r}")

        R._run = fake
        try:
            error = None
            try:
                R.main(["record", "--run-id", "900", "--root", str(self.tmp)])
            except R.ActionError as exc:            # type: ignore[attr-defined]
                error = exc
        finally:
            R._run = original
        return argvs, error

    def test_every_live_read_hands_gh_exactly_one_endpoint(self):
        argvs, error = self.drive_record({
            "jobs": {"total_count": 1, "jobs": [{"id": 1, "name": "build and verify",
                                                 "conclusion": "success"}]},
        })
        self.assertIsNone(error, f"record refused: {error}")
        self.assertTrue(argvs, "the live path read nothing")
        for argv in argvs:
            self.assertEqual(3, len(argv), f"flags must not ride inside the endpoint: {argv!r}")
            self.assertEqual(["gh", "api"], argv[:2])
            endpoint = argv[2]
            self.assertNotIn(" ", endpoint, f"{endpoint!r} would be requested as one path")
            self.assertTrue(endpoint.startswith("repos/{owner}/{repo}/"),
                            f"{endpoint!r} is not template-qualified, so `gh` cannot resolve it")

    def test_an_option_glued_into_an_endpoint_is_refused_at_build_time(self):
        with self.assertRaises(R.ActionError):      # type: ignore[attr-defined]
            R.api_endpoint("/actions/runs/900/jobs --paginate --jq '.jobs'")

    def test_a_truncated_jobs_page_is_a_refusal_not_a_smaller_record(self):
        with self.assertRaises(R.ActionError):      # type: ignore[attr-defined]
            R.jobs_from_payload({"total_count": 9, "jobs": [{"id": 1}]}, 900)
        self.assertEqual(2, len(R.jobs_from_payload(
            {"total_count": 2, "jobs": [{"id": 1}, {"id": 2}]}, 900)))
        # and the refusal has to survive the whole live path, not just the helper
        _, error = self.drive_record({
            "jobs": {"total_count": 4, "jobs": [{"id": 1, "conclusion": "success"}]},
        })
        self.assertIsNotNone(error, "a partial run was accepted as evidence")
        self.assertIn("1 of 4", str(error))
        self.assertTrue(R.guard("feat(kernel64): enable SMEP", "Adham Badran")["proceed"])
        self.assertFalse(R.guard("anything", "github-actions[bot]")["proceed"])

    def test_decide_reflects_the_verification_that_actually_happened(self):
        owed = R.decide("success", ["docs/architecture/roadmap.json"], True)
        self.assertEqual(owed["action"], "commit")
        quiet = R.decide("success", ["docs/architecture/roadmap.json"], False)
        self.assertEqual(quiet["action"], "noop")
        red = R.decide("failure", ["kernel64/paging.c"], True)
        self.assertEqual(red["action"], "refuse")

    def test_a_commit_is_made_only_when_the_tree_actually_changed(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        for argv in (["init", "-q"], ["config", "user.email", "t@example.invalid"],
                     ["config", "user.name", "Test"], ["add", "."]):
            subprocess.run(["git"] + argv, cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "seed"], cwd=repo,
                       check=True, capture_output=True)
        # nothing outstanding -> no commit, which is the property the workflow depends on
        outcome = R.commit_update("docs: refresh the progress dashboard at x", dry_run=False,
                                  push=False, root=repo)
        self.assertFalse(outcome["committed"])
        self.assertEqual(outcome["reason"], "nothing changed")
        # something outstanding, dry run -> reported, not written
        (repo / "docs").mkdir()
        (repo / "docs" / "evidence").mkdir(parents=True)
        (repo / "docs/evidence/ci").mkdir(parents=True)
        (repo / "docs/evidence/ci/901.json").write_text("{}\n", encoding="utf-8")
        preview = R.commit_update("docs: refresh", dry_run=True, push=False, root=repo)
        self.assertFalse(preview["committed"])
        self.assertEqual(preview["reason"], "dry run")
        message = "docs: refresh the progress dashboard at abc1234"
        applied = R.commit_update(message, dry_run=False, push=False, root=repo)
        self.assertTrue(applied["committed"])
        self.assertTrue(applied["sha"])
        self.assertFalse(applied["pushed"], "a test must never push")
        subject = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=repo,
                                 capture_output=True, text=True).stdout.strip()
        self.assertEqual(subject, message)
        # and the cycle closes: the commit it just made is exactly what the guard
        # refuses to act on, so a second pass over this repository makes no second commit
        self.assertFalse(R.guard(subject)["proceed"])
        again = R.commit_update(message, dry_run=False, push=False, root=repo)
        self.assertFalse(again["committed"], "the second pass found a diff it should not have")
