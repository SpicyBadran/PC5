"""`tools/host_tally.py` — the pairing rules, and the shapes that made `tail -n 3` lie.

Every case here is built from a log shape that was actually observed, not from a guess about what
`unittest` might print. The noise case is the one that matters most: it is the measured output of
this repository's own suite in this sandbox (docs/TEST_RESULTS.md §127), where the three lines the
workflow used to publish as its tally were the destructive-scope guard's closing `print`s.
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import host_tally  # noqa: E402


def parse(*lines: str) -> dict:
    return host_tally.tally(list(lines))


class TallyPairTests(unittest.TestCase):
    def test_a_green_suite_is_reported_as_one_paired_line(self):
        out = parse("test_foo (tests.test_bar.FooTests) ... ok",
                    "----------------------------------------------------------------------",
                    "Ran 1792 tests in 160.938s",
                    "",
                    "OK (skipped=141)")
        self.assertEqual(out["ran"], 1792)
        self.assertEqual(out["status"], "OK")
        self.assertEqual(out["details"], "skipped=141")
        self.assertEqual(host_tally.lines_of(out),
                         ["Ran 1792 tests in 160.938s / OK (skipped=141)"])
        self.assertEqual(out["notes"], [], "a clean pair must not attract commentary")

    def test_a_red_suite_reports_its_failures_and_not_a_nearby_ok(self):
        # The shape `make check` produces: a module's own `OK` earlier in the log, the aggregate's
        # `FAILED` at the end. A reader that takes the last `Ran` and the last status independently
        # would print `Ran 1814 / OK (skipped=13)` for a suite that failed twice.
        out = parse("Ran 33 tests in 0.428s", "OK (skipped=9)",
                    "Ran 1814 tests in 465.809s", "FAILED (failures=2)")
        self.assertEqual(out["ran"], 1814)
        self.assertEqual(out["status"], "FAILED")
        self.assertEqual(out["details"], "failures=2")

    def test_test_output_after_the_summary_is_not_the_tally(self):
        """Measured, not imagined: this is what the last three lines of host.log actually were."""
        out = parse("refusing to write outside the scratch directory ... ok",
                    "Ran 1814 tests in 465.809s",
                    "OK (skipped=13)",
                    "sha256   6dc87bf3ac7649b799be35cdd8b3a0bdae66a0447c69c286e01df5c87c589859",
                    "refusing to overwrite /dev/sda2: /dev/sda2 is a partition of the disk carrying '/'",
                    "nothing was written")
        published = host_tally.lines_of(out)
        self.assertEqual(published, ["Ran 1814 tests in 465.809s / OK (skipped=13)"])
        joined = "\n".join(published)
        for noise in ("sda2", "nothing was written", "6dc87bf3"):
            self.assertNotIn(noise, joined, "the guard's stdout is not a suite verdict")

    def test_a_ran_line_with_no_status_line_says_the_verdict_is_not_recorded(self):
        out = parse("Ran 1814 tests in 465.809s")
        self.assertEqual(out["ran"], 1814)
        self.assertIsNone(out["status"])
        self.assertEqual(out["notes"], [host_tally.NO_STATUS_NOTE])
        self.assertIn("Ran 1814 tests in 465.809s", host_tally.lines_of(out)[0])

    def test_a_later_legs_verdict_is_not_borrowed_by_an_earlier_count(self):
        # The last `Ran` line here has no status of its own; the `OK` below it belongs to a leg that
        # finished earlier in the file. Pairing is atomic, so the count comes with a stated gap and
        # not with someone else's conclusion.
        out = parse("Ran 82 tests in 2.509s", "OK (skipped=9)", "Ran 110 tests in 1.323s")
        self.assertEqual(out["ran"], 110)
        self.assertIsNone(out["status"], "the `OK (skipped=9)` line is three legs away in meaning")
        self.assertEqual(out["notes"], [host_tally.NO_STATUS_NOTE])

    def test_a_test_that_prints_ok_after_the_summary_does_not_become_the_verdict(self):
        # `grep -E "^(Ran |OK|FAILED)"` over the whole log — what the workflow used to do for its
        # job summary — lists both lines and lets a reader pair them wrongly. Pairing by adjacency
        # cannot: the status must sit under its own count.
        out = parse("Ran 1814 tests in 465.809s", "FAILED (failures=2)",
                    "OK", "nothing was written")
        self.assertEqual(out["status"], "FAILED")
        self.assertEqual(out["details"], "failures=2")
        self.assertEqual(host_tally.lines_of(out), ["Ran 1814 tests in 465.809s / FAILED (failures=2)"])

    def test_a_blank_line_between_the_count_and_the_verdict_is_normal(self):
        out = parse("Ran 7 tests in 0.5s", "", "OK (skipped=1)")
        self.assertEqual(out["status"], "OK")
        self.assertEqual(out["details"], "skipped=1")

    def test_a_run_that_collected_nothing_is_flagged_as_such(self):
        out = parse("Ran 0 tests in 0.000s", "OK")
        self.assertEqual(out["ran"], 0)
        self.assertEqual(out["status"], "OK")
        self.assertIn(host_tally.EMPTY_TOTAL_NOTE, out["notes"],
                      "`OK` beside `Ran 0` is the class-level-skip shape §121 recorded")
        self.assertIn("Ran 0 tests in 0.000s / OK", host_tally.lines_of(out)[0])


    def test_the_published_form_round_trips_into_the_pair(self) -> None:
        """Whatever `lines_of` publishes, `published_pair` hands back as the pair `tally` reads.

        The workflow publishes to a log reader and to an annotation reader from the same two lines. The
        annotation side used to be parsed by hand in `tools/progress_record.py` and drifted, so the join is
        undone here -- beside the code that makes it -- and the law is this round trip, on the shapes that
        matter: a clean pass, a pass with skips, a failure with a list, and the class-level `Ran 0`.
        """
        for log in (["Ran 1853 tests in 508.048s", "OK (skipped=13)"],
                    ["Ran 1 test in 0.001s", "OK"],
                    ["Ran 12 tests in 1.000s", "FAILED (failures=1, errors=2)"],
                    ["Ran 0 tests in 0.000s", "OK"],
                    ["noise", "Ran 5 tests in 0.4s", "OK"]):
            first = host_tally.tally(log)
            published = "\n".join(host_tally.lines_of(first))
            again = host_tally.tally(host_tally.published_pair(published))
            self.assertEqual(first["ran"], again["ran"], published)
            self.assertEqual(first["status"], again["status"], published)
            self.assertEqual(first["details"], again["details"], published)
            self.assertEqual(first["seconds"], again["seconds"], published)


class CommandLineTests(unittest.TestCase):
    def run_tool(self, log_lines: list[str], *args: str) -> tuple[int, str]:
        return self.run_tool_in(log_lines, None, *args)

    def run_tool_in(self, log_lines: list[str], summary: str | None,
                    *args: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "host.log"
            log.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            if summary is not None:
                # A summary file that already holds a heading: the workflow writes its own block
                # first, so an append-only reporter is the difference between a summary and a
                # truncated one.
                (Path(work) / summary).write_text("### Host suite\n\n", encoding="utf-8")
                args = (*args, "--summary", str(Path(work) / summary))
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = host_tally.main(["--log", str(log), *args])
            if summary is not None:
                self.summary_text = (Path(work) / summary).read_text(encoding="utf-8")
            return code, buffer.getvalue()

    def test_the_summary_file_gets_bullets_and_keeps_what_was_there(self):
        code, _ = self.run_tool_in(["Ran 1814 tests in 465.809s", "", "FAILED (failures=2)"],
                                   "summary.md")
        self.assertEqual(code, 0)
        self.assertIn("- Ran 1814 tests in 465.809s / FAILED (failures=2)", self.summary_text)
        self.assertTrue(self.summary_text.startswith("### Host suite"),
                        "the reporter appended; it did not replace the block above it")
        self.assertEqual(self.summary_text.count("### Host suite"), 1,
                         "the heading was already in the file, so the reporter should not have "
                         "written a second one")
        self.assertNotIn("sda2", self.summary_text)

    def test_a_summary_file_that_does_not_exist_yet_gets_the_heading(self):
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "host.log"
            log.write_text("Ran 5 tests in 1.0s\n\nOK\n", encoding="utf-8")
            summary = Path(work) / "new.md"
            with redirect_stdout(io.StringIO()):
                host_tally.main(["--log", str(log), "--summary", str(summary)])
            text = summary.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("### Host suite\n\n"), text)
            self.assertIn("- Ran 5 tests in 1.0s / OK", text)

    def test_a_missing_pair_still_writes_a_line_the_reader_can_trust(self):
        code, _ = self.run_tool_in(["python3 -VV", "Python 3.11.2"], "summary.md")
        self.assertEqual(code, 0)
        self.assertIn("no `Ran N` summary line", self.summary_text)

    def test_github_mode_emits_notices_for_a_clean_pair(self):
        code, text = self.run_tool(["Ran 1792 tests in 159.007s", "", "OK (skipped=141)"],
                                   "--github")
        self.assertEqual(code, 0)
        self.assertIn("::notice title=Host suite::Ran 1792 tests in 159.007s / OK (skipped=141)",
                      text)
        self.assertNotIn("::warning", text)

    def test_a_missing_tally_is_a_warning_and_still_exit_zero(self):
        # The reporter that cannot fail is the reporter that stays in the pipeline: §122's rule,
        # which was bought by a step whose reporting lines stood behind a failing pipe.
        code, text = self.run_tool(["python3 -VV", "Python 3.11.2"], "--github")
        self.assertEqual(code, 0, "a missing verdict is reported, never raised")
        self.assertIn("::warning title=Host suite::", text)
        self.assertIn("no `Ran N` summary line", text)

    def test_an_unreadable_log_is_said_to_be_unreadable(self):
        with tempfile.TemporaryDirectory() as work:
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = host_tally.main(["--log", str(Path(work) / "absent.log"), "--github"])
            self.assertEqual(code, 0)
            self.assertIn("could not be read", buffer.getvalue())

    def test_plain_mode_prints_the_pair_and_nothing_else(self):
        code, text = self.run_tool(["Ran 5 tests in 1.00s", "FAILED (failures=1, errors=2)"])
        self.assertEqual(code, 0)
        self.assertEqual(text.strip(), "Ran 5 tests in 1.00s / FAILED (failures=1, errors=2)")


if __name__ == "__main__":
    unittest.main()
