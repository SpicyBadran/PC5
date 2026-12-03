#!/usr/bin/env python3
"""The gate record's two readers: which line says what happened, and what the totals mean.

`tools/validation.py` writes the committed records in `docs/evidence/validation/` that the published
dashboard reads ("11 validation record(s) read"), and until §132 it read a suite's output with its own
regular expressions. Those two readers were the third and last copy of the tally law in this repository
(`tools/host_tally.py` is the first, and `tools/progress_record.py` and `tools/ci_report.py` were brought
back onto it in §127 and §131/§132), and each copy had its own way of being wrong. The cases below are the
behaviour, not the wording: a gate log is a transcript with several legs in it, and the questions are which
leg speaks and what a missing answer means.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "tools") not in sys.path:
    sys.path.insert(0, str(REPO / "tools"))

import validation  # noqa: E402


class SummariseTests(unittest.TestCase):
    def test_a_red_suite_is_summarised_as_red(self) -> None:
        """The case the ranking lost: a count ranked above its own verdict.

        A gate whose suite failed used to be recorded as `Ran 1840 tests in 170.0s`, which is the shape of a
        pass, while `FAILED (failures=1)` sat unread two lines below. A record a dashboard reads must not
        look like green when the gate it describes is red.
        """
        output = ("test_one ... ok\nFAIL: test_two (tests.x.Y.test_two)\nAssertionError: nope\n"
                  "Ran 1840 tests in 170.0s\nFAILED (failures=1)\nmake: *** [Makefile:519: check] Error 1\n")
        self.assertEqual("Ran 1840 tests in 170.0s / FAILED (failures=1)",
                         validation.summarise(output))

    def test_a_green_pair_says_both_halves(self) -> None:
        output = "Ran 501 tests in 51s\n\nOK (skipped=2)\n"
        self.assertEqual("Ran 501 tests in 51s / OK (skipped=2)", validation.summarise(output))

    def test_a_count_with_no_verdict_is_not_promoted_into_a_verdict(self) -> None:
        """A log cut between the count and the answer keeps the count, and says nothing else."""
        output = "registry OK\nPASSED: 165 checks, 0 failures\nRan 501 tests in 51s\n"
        self.assertEqual("Ran 501 tests in 51s", validation.summarise(output))

    def test_a_non_unittest_gate_keeps_its_own_vocabulary(self) -> None:
        """The manifest and image gates print their own words, and those are their verdicts."""
        output = "MANIFEST VALID: 42 files, 2 boot entries\n"
        self.assertEqual(output.strip(), validation.summarise(output))


class CountsTests(unittest.TestCase):
    def test_the_last_leg_decides_the_totals(self) -> None:
        """Two legs, two totals: the record is about the gate, so it quotes the leg that ran last.

        The old `re.search` took the *first* `Ran N tests` line, which for `make check` meant whichever leg
        happened to be listed first — a number that looked authoritative and described something else.
        """
        output = ("Ran 12 tests in 1.0s\nOK\nsomething else ran\n"
                  "Ran 501 tests in 51s\nOK (skipped=2)\n")
        self.assertEqual({"passed": 499, "total": 501, "skipped": 2}, validation.counts(output))

    def test_a_failure_reports_no_passes(self) -> None:
        output = "Ran 501 tests in 51s\nFAILED (failures=3, skipped=2)\n"
        self.assertEqual({"passed": 0, "total": 501, "skipped": 0}, validation.counts(output))

    def test_an_ok_printed_by_a_test_is_not_the_verdict(self) -> None:
        """A line a test prints at column 0 cannot supply the suite's answer.

        `counts` used to search for `^(OK|FAILED)...` anywhere after the count, so a fixture that quotes the
        word — several of this repository's own tests about reporters do exactly that — became the verdict
        and moved `passed` from 0 to the whole total.
        """
        output = "Ran 501 tests in 51s\nFAILED (failures=3)\nsome test printed OK\n"
        self.assertEqual({"passed": 0, "total": 501, "skipped": 0}, validation.counts(output))

    def test_a_collection_that_gathered_nothing_reports_no_totals(self) -> None:
        """`Ran 0 tests` is not `0 of 0 passed`, so it is not recorded as a measurement at all."""
        output = "Ran 0 tests in 0.000s\nOK\n"
        self.assertIsNone(validation.counts(output))

    def test_the_checks_vocabulary_still_works(self) -> None:
        output = "registry OK\nPASSED: 165 checks, 0 failures\n"
        self.assertEqual({"passed": 165, "total": 165, "skipped": 0}, validation.counts(output))

    def test_a_log_with_neither_form_reports_nothing(self) -> None:
        self.assertIsNone(validation.counts("nothing measured here\n"))

    def test_the_unit_gate_line_is_read_at_all(self) -> None:
        """`make unit` prints `PASSED: 165 checks, 0 failures`, and no reader here matched it.

        Measured, not inferred: `make unit` on this tree ends with that line, while `counts` looked for
        `PASSED: (\d+)/(\d+) checks` — the *stubtest* spelling. So the kernel-unit gate's record has never
        carried the totals its own output states, and the row in `docs/PROGRESS.md` that quotes "165 checks"
        has been quoting a human reading of the log. The pattern now comes from `tools/buildmeta.py`'s
        `UNIT_RE`, which already parses this line for release metadata: one spelling of a format, one owner.
        """
        self.assertEqual({"passed": 165, "total": 165, "skipped": 0},
                         validation.counts("kernel/lib.c: note\nPASSED: 165 checks, 0 failures\n"))
        self.assertEqual({"passed": 0, "total": 165, "skipped": 0},
                         validation.counts("FAILED: 165 checks, 3 failures\n"),
                         "a red unit run was reported as something else")

    def test_both_check_spellings_survive_because_both_gates_exist(self) -> None:
        """`make unit` and `make stubtest` print different lines, and both are produced by real targets."""
        self.assertEqual(165, validation.counts("PASSED: 165 checks, 0 failures\n")["total"])
        self.assertEqual({"passed": 42, "total": 47, "skipped": 0},
                         validation.counts("PASSED: 42/47 checks against the stub firmware\n"))


class ReleaseMetadataTallyTests(unittest.TestCase):
    """`tools/buildmeta.py`'s reading of the host suite, which travels into a release's metadata.

    The entry used to be two independent scans: the first `Ran N tests` in the log, and `verdict: ok` if a
    line beginning `OK` appeared anywhere. A gate transcript holds several legs and this repository's own
    tests print the words `OK` and `FAILED` as data, so a release could state a count from one leg beside a
    verdict borrowed from elsewhere. `host_tally_entry` now asks the pair, and says `unknown` when there is
    no pair to ask.
    """

    def test_the_last_legs_pair_is_the_entry(self) -> None:
        import buildmeta
        text = ("Ran 12 tests in 1.0s\nFAILED (failures=1)\n"
                "Ran 501 tests in 51s\nOK (skipped=2)\n")
        self.assertEqual({"tests": 501, "verdict": "ok", "skipped": 2},
                         buildmeta.host_tally_entry(text))

    def test_a_line_that_quotes_ok_is_not_the_verdict(self) -> None:
        import buildmeta
        text = "Ran 501 tests in 51s\nFAILED (failures=3)\nsome test printed OK\n"
        self.assertEqual("failed", buildmeta.host_tally_entry(text)["verdict"],
                         "a quotation became a release record's verdict")

    def test_a_log_without_a_pair_is_unknown_and_not_zero(self) -> None:
        import buildmeta
        entry = buildmeta.host_tally_entry("make: *** [Makefile:519: check] Error 2\n")
        self.assertEqual("unknown", entry["verdict"])
        self.assertIsNone(entry["tests"], "a missing count was recorded as a number")

    def test_summarise_log_reads_the_host_leg_through_the_pair(self) -> None:
        """The function a release calls, with a file on disk, so the shape of the entry is checked too."""
        import buildmeta
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "host.log"
            log.write_text("Ran 501 tests in 51s\nFAILED (failures=3)\n", encoding="utf-8")
            entry = buildmeta.summarise_log("host_tests", str(log), buildmeta.HOST_RE)
        self.assertEqual("host_tests", entry["name"])
        self.assertEqual(501, entry["tests"])
        self.assertEqual("failed", entry["verdict"])
        self.assertEqual(64, len(entry["sha256"]), "the log's own digest still travels with it")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
