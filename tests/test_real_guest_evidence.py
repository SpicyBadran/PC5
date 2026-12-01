#!/usr/bin/env python3
"""EXP-BG: the real-guest evidence decider, tested against the false successes it exists to refuse.

`tools/real_guest_evidence.py` is the program whose exit code is the CI job's verdict, so this file is where
its honesty is checked — and no emulator is needed for any of it. The positive fixture is a complete,
self-consistent two-boot record; every other case is a way a run could *look* like a guest booted:

* the guest never ran and a marker was written by something else (the host's own boot id, or a boot id that
  was already in the provisioning log);
* the payload was executed **on the host** — the last case here does exactly that with a real compiler and a
  real binary, and the decider must refuse it, because a line printed by the host's kernel is not evidence
  that another kernel ran;
* the boot is not attributable to the image built for it (missing kernel version in the log);
* the log is stale, repeated, or reused across boots;
* the emulator was started by a shell step instead of by the production backend;
* the image on disk is no longer the image that was hashed;
* an emulator process survived the stop;
* a PC5-authored workload is described as a generic guest.

Run: python3 -m unittest tests.test_real_guest_evidence
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import real_guest_evidence as evidence  # noqa: E402

MARKER = "PC5-GUEST-BOOT-COMPLETE"
#: Spelled here rather than imported, so that a change to one side has to be made twice and is caught by the
#: case that compares them (`test_the_notice_and_the_completion_marker_...`). The fixture below uses this value.
NOTICE = "PC5-GUEST-INIT-RUNNING"
KERNEL_VERSION = "6.8.0-1003-guest"
HOST_BOOT_ID = "11111111-2222-3333-4444-555555555555"


def serial_text(nonce: str, boot_id: str, *, with_kernel_version: bool = True) -> str:
    lines = []
    if with_kernel_version:
        lines.append(f"Linux version {KERNEL_VERSION} (builder@runner) #1 SMP")
    lines.append(NOTICE)
    lines.append(f"{MARKER} nonce={nonce} bootid={boot_id}")
    return "\r\n".join(lines) + "\r\n"


class Fixture:
    """A complete, decidable evidence set in a temp directory."""

    def __init__(self, root: Path, boots: int = 2) -> None:
        self.root = root
        self.guest = root / "guest"
        self.guest.mkdir(parents=True, exist_ok=True)
        self.nonces = [hashlib.sha256(f"nonce-{index}".encode()).hexdigest()[:16] for index in range(boots)]
        self.boot_ids = [f"eeeeeeee-0000-0000-0000-00000000000{index}" for index in range(boots)]
        self.serials: list[Path] = []
        for index, (nonce, boot_id) in enumerate(zip(self.nonces, self.boot_ids)):
            path = self.guest / f"serial-{index + 1}.log"
            path.write_text(serial_text(nonce, boot_id), encoding="utf-8")
            self.serials.append(path)

        self.kernel = self.guest / "guest-kernel"
        self.kernel.write_bytes(b"\x00" * 512 + KERNEL_VERSION.encode() + b"\x00" * 100)
        self.initrd = self.guest / "guest-initramfs.cpio.gz"
        self.initrd.write_bytes(b"\x1f\x8b\x08fake initramfs")

        self.record = {
            "marker": {"prefix": MARKER, "nonce": self.nonces[0]},
            "kernel": {
                "path": str(self.kernel), "bytes": self.kernel.stat().st_size,
                "sha256": hashlib.sha256(self.kernel.read_bytes()).hexdigest(),
                "version": KERNEL_VERSION, "kind": "GenericGuest",
            },
            "initramfs": {
                "path": str(self.initrd), "bytes": self.initrd.stat().st_size,
                "sha256": hashlib.sha256(self.initrd.read_bytes()).hexdigest(),
            },
            "init": {"source": "tools/guest_init.c"},
            "host": {"boot_id": HOST_BOOT_ID, "uname": "Linux 6.8.0 x86_64"},
        }
        # one record per boot: the fixture reuses the same kernel and initramfs files, which is enough to
        # exercise the pairing, and a real run rebuilds the image so its two records differ in their digests
        self.guests = []
        for index in range(boots):
            path = self.guest / f"guest-evidence-{index + 1}.json"
            path.write_text(json.dumps(self.record, indent=2), encoding="utf-8")
            self.guests.append(path)
        self.guest_json = self.guests[0]

        self.backend_log = self.guest / "backend.log"
        self.backend_log.write_text(
            "exec.012 emulator started pid=4242 marker=PC5-GUEST-BOOT-COMPLETE\n"
            f"exec.014 completion observed: {MARKER} nonce={self.nonces[0]} "
            f"bootid={self.boot_ids[0]}\n"
            "claim: a generic guest ran under qemu-ovmf; this is not PS5 execution\n",
            encoding="utf-8",
        )
        self.during = self.guest / "qemu-during.txt"
        self.during.write_text("  4242 ?  00:00:03 qemu-system-x86_64 -machine q35\n", encoding="utf-8")
        self.provisioning_log = self.guest / "provision.log"
        self.provisioning_log.write_text("installing with apt-get: qemu-system-x86 ovmf\n", encoding="utf-8")
        self.version = self.guest / "qemu-version.txt"
        self.version.write_text("QEMU emulator version 8.2.2 (Debian 1:8.2.2+ds-)\n", encoding="utf-8")
        self.shutdown = self.guest / "shutdown.log"
        self.shutdown.write_text("shutdown: emulator honoured its monitor and exited\n", encoding="utf-8")
        self.pgrep = self.guest / "qemu-after.txt"
        self.pgrep.write_text("", encoding="utf-8")

    def argv(self, **overrides: object) -> list[str]:
        values: dict[str, object] = {
            "guests": self.guests, "serials": self.serials, "nonces": self.nonces,
            "backend": self.backend_log, "provisioning": self.provisioning_log, "version": self.version,
            "shutdown": self.shutdown, "pgrep": self.pgrep, "pgrep_during": self.during,
        }
        values.update(overrides)
        argv: list[str] = []
        for guest, serial, nonce in zip(values["guests"], values["serials"], values["nonces"]):
            argv += ["--guest", str(guest), "--serial", str(serial), "--nonce", str(nonce)]
        for flag, key in (("--backend-log", "backend"), ("--provisioning-log", "provisioning"),
                          ("--emulator-version", "version"), ("--shutdown-log", "shutdown"),
                          ("--pgrep", "pgrep"), ("--pgrep-during", "pgrep_during")):
            if values[key] is not None:
                argv += [flag, str(values[key])]
        argv += ["--out", str(self.guest / "e2-record.json")]
        return argv

    def verdict(self, argv: list[str]) -> tuple[int, dict]:
        code = subprocess.run([sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *argv],
                              capture_output=True, text=True)
        record_path = self.guest / "e2-record.json"
        record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {}
        return code.returncode, record | {"_stdout": code.stdout, "_stderr": code.stderr}


class RealGuestEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    # ------------------------------------------------------------------ the positive case
    def test_a_complete_two_boot_record_earns_e2_and_says_what_it_is_not(self) -> None:
        fixture = Fixture(self.root)
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(0, code, record["_stdout"] + record["_stderr"])
        self.assertTrue(record["e2_earned"])
        self.assertEqual("generic-guest (E2)", record["earned_level"])
        self.assertEqual("application-builds (E1)", record["level_before"],
                         "the record has to show the level it came from, not only the one it reached")
        self.assertEqual(11, len(record["criteria"]),
                         "the decider has eleven criteria; a count that drifts means one was "
                         "dropped without the list of refusals being noticed")
        self.assertTrue(all(c["met"] for c in record["criteria"]))
        # the E2 sentence itself contains the words "not PS5 execution", so the check is on the claims, not
        # on the substring: the record may disclaim, and may not assert
        self.assertIn("this is not PS5 execution", record["backend"]["e2_sentence"])
        for claim in evidence.FORBIDDEN:
            self.assertNotIn(claim, json.dumps(record).lower(),
                             f"the verdict record asserts {claim!r}")
        self.assertTrue(any("PS5" in line for line in record["not_claimed"]),
                        "and it must disclaim it out loud")

    def test_the_e2_sentence_names_the_backend_that_ran(self) -> None:
        fixture = Fixture(self.root)
        _, record = fixture.verdict(fixture.argv())
        self.assertEqual("a generic guest ran under qemu-ovmf; this is not PS5 execution",
                         record["backend"]["e2_sentence"])

    # ------------------------------------------------------------------ false successes it must refuse
    def test_a_marker_the_host_could_have_written_is_refused(self) -> None:
        fixture = Fixture(self.root)
        # the guest's boot id is the host's own: nothing executed elsewhere
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], HOST_BOOT_ID), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("marker_originated_in_the_guest", unmet)
        self.assertFalse(record["e2_earned"])

    def test_a_boot_id_leaked_into_the_provisioning_log_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.provisioning_log.write_text(
            "installing qemu\nguest id " + fixture.boot_ids[0] + " prepared\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("marker_originated_in_the_guest",
                      [c["name"] for c in record["criteria"] if not c["met"]],
                      "a value the host already knew is not a value only a guest could print")

    def test_a_boot_that_cannot_be_attributed_to_the_built_image_is_refused(self) -> None:
        fixture = Fixture(self.root)
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], fixture.boot_ids[index],
                                        with_kernel_version=False), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("emulator_ran_this_guest", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_an_image_that_never_named_its_build_says_that_instead_of_naming_a_placeholder(self) -> None:
        """The hosted message that described the tool instead of the boot, and what the next reader needs.

        Run `46363632540` annotated `emulator_ran_this_guest unmet: serial logs; expected
        'unread-from-bzImage-header'`. The judgement was right — an image that cannot name its kernel build
        cannot have its boot attributed — but the sentence invited the wrong repair, because "expected
        <placeholder>" reads as a string-mismatch in the serial text when it is a fact about the image record.
        The shape test in `tools/real_guest_evidence.py` keeps this honest without importing the builder's
        spelling of "unknown", so the builder may reword its placeholder without silently changing a verdict.
        """
        fixture = Fixture(self.root)
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["kernel"]["version"] = "unread-from-bzImage-header"
            path.write_text(json.dumps(data), encoding="utf-8")
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], fixture.boot_ids[index],
                                        with_kernel_version=False), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        criterion = {c["name"]: c for c in record["criteria"]}["emulator_ran_this_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("names no kernel build", criterion["evidence"],
                      f"the evidence line has to say the image is what failed to name itself, not what the "
                      f"builder's placeholder was: {criterion['evidence']!r}")
        self.assertNotIn("unread-from-bzImage-header", criterion["evidence"])

    def test_a_log_left_by_an_earlier_run_is_refused(self) -> None:
        # no kernel version, no notice, only the marker bytes: exactly what a stale file looks like
        fixture = Fixture(self.root)
        for path in fixture.serials:
            path.write_text(f"{MARKER} nonce={fixture.nonces[0]} bootid={fixture.boot_ids[0]}\r\n",
                            encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("emulator_ran_this_guest", unmet)
        self.assertIn("guest_userspace_reached_the_payload", unmet)


    # ------------------------------------------------- ordinary output must not be able to complete a boot
    def test_the_notice_and_the_completion_marker_cannot_match_one_another(self) -> None:
        """The relation the whole completion rule rests on, asserted rather than trusted.

        `EmulatedGuestBackend.ScanForMarker` matched a line by *containment*, so a notice that contains the
        marker completes the boot: run `141641674685` logged
        `completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` and earned a completion from ordinary output.
        Both spellings are hard-coded on either side of this assertion — the literal above and the string in
        `tools/guest_init.c` — so the case fails if either is renamed to touch the other, which is the only
        guard that survives someone editing the constant and the fixture in the same breath.
        """
        source = (ROOT / "tools" / "guest_init.c").read_text(encoding="utf-8")
        literal = re.search(r'#define RUNNING_NOTICE "([^"]+)\\n"', source)
        self.assertIsNotNone(literal, "guest_init.c no longer defines its notice as one literal, so the "
                                      "completion rule's guard has nothing to compare it with")
        printed = literal.group(1)
        self.assertEqual(NOTICE, printed, f"the payload prints {printed!r} and the decider looks for "
                                          f"{NOTICE!r}; one of them is stale, and a stale notice string is how a "
                                          f"collision comes back")
        self.assertNotIn(MARKER, printed, "the notice contains the completion marker, so it satisfies the "
                                          "backend's containment match")
        self.assertNotIn(printed, MARKER, "the marker contains the notice, which is the same collision read "
                                          "from the other direction")

    def test_a_completion_line_that_quotes_the_notice_is_not_the_backend_observing_a_boot(self) -> None:
        """`exec.014` is emitted for *any* serial line that matches the awaited marker.

        Before the collision was fixed it was emitted for the notice, and the criterion that asks whether the
        production backend observed the boot was satisfied by the emulator's own log format. The decider now
        requires the quoted text to be a completion line carrying this image's nonce, so this fixture — a
        backend log whose `exec.014` quotes the notice, everything else intact — must refuse, and must say
        *which* line it refused to believe.
        """
        fixture = Fixture(self.root)
        fixture.backend_log.write_text(
            f"exec.012 emulator started pid=4242 marker={MARKER}\n"
            f"exec.014 completion observed: {NOTICE}\n"
            "claim: a generic guest ran under qemu-ovmf; this is not PS5 execution\n",
            encoding="utf-8",
        )
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        unmet = {c["name"]: c for c in record["criteria"] if not c["met"]}
        self.assertIn("production_backend_observed_it", unmet)
        self.assertIn("running notice", unmet["production_backend_observed_it"]["evidence"],
                      f"the refusal has to name what the backend actually quoted: "
                      f"{unmet['production_backend_observed_it']['evidence']}")

    def test_a_notice_that_arrives_after_the_marker_proves_no_ordering(self) -> None:
        """The criterion's claim is precedence, so precedence is what it has to check.

        Presence would be satisfied by a log that printed the completion first and mentioned the notice
        afterwards — which is what a payload that buffers, or a log copied from an earlier boot, looks like. The
        decider compares byte offsets, and this fixture swaps the two lines to prove it.
        """
        fixture = Fixture(self.root)
        for path in fixture.serials:
            lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line]
            notice_at = next(i for i, line in enumerate(lines) if line.startswith(NOTICE))
            completion_at = next(i for i, line in enumerate(lines) if line.startswith(MARKER + " nonce="))
            lines[notice_at], lines[completion_at] = lines[completion_at], lines[notice_at]
            path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        unmet = {c["name"]: c for c in record["criteria"] if not c["met"]}
        self.assertIn("guest_userspace_reached_the_payload", unmet,
                      "a notice that follows the completion line must not count as userspace proving itself "
                      "before the claim")
    def test_a_single_boot_is_not_a_mechanism(self) -> None:
        fixture = Fixture(self.root, boots=1)
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("reproducible", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_reusing_one_nonce_across_two_boots_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.serials[1].write_text(serial_text(fixture.nonces[0], fixture.boot_ids[1]), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        # both boots printed the same nonce, so the second boot is indistinguishable from the first, and the
        # second boot's own expected nonce was never echoed at all
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("reproducible", unmet)
        self.assertIn("guest_emitted_its_marker", unmet)

    def test_a_marker_that_appears_twice_in_one_boot_is_refused(self) -> None:
        fixture = Fixture(self.root)
        text = fixture.serials[0].read_text(encoding="utf-8")
        fixture.serials[0].write_text(text + text.splitlines()[-1] + "\r\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("guest_emitted_its_marker", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_an_emulator_started_by_a_shell_step_instead_of_the_backend_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.backend_log.write_text("QEMU emulator version 8.2.2\nboot attempted\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("production_backend_observed_it",
                      [c["name"] for c in record["criteria"] if not c["met"]],
                      "this is the §6a distinction enforced by exit code rather than by prose")

    def test_an_image_that_no_longer_matches_its_record_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.kernel.write_bytes(fixture.kernel.read_bytes() + b"mutated")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("image_identity_holds", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_a_run_that_never_recorded_its_emulator_is_not_earned(self) -> None:
        """`emulator_executed` is the one criterion whose refusal path this file had never scored.

        Every case here runs on a fixture that supplies `qemu-version.txt`, so the criterion was met in all of them
        and its absence was never exercised. That is not a defect in the hosted evidence — the bundles at
        `8fd7e8e52` and `902584db1` both carry QEMU's own version line — but it is a hole in the grantor, and the
        grantor is what an E2 decision would rest on: a job that forgot to record `--version` has to be refused,
        because a boot nobody can name the emulator for is a boot that cannot be attributed to infrastructure at
        all. The tool already has the sentence for it — "the job did not record the emulator's own `--version`
        output, so nothing here can name the infrastructure the guest ran under" — and this case is what makes that
        sentence an outcome rather than a comment.
        """
        fixture = Fixture(self.root)
        fixture.version.unlink()
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code, "a run that cannot name its emulator does not earn the level")
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("emulator_executed", unmet,
                      "the criterion has to be the one that fails, so the refusal is about the missing version "
                      "record and not about some collateral the fixture broke")
        self.assertFalse(record["e2_earned"],
                         "and the verdict follows the criterion: one unmet line is enough, because the level is "
                         "the conjunction and not the average")

    def test_a_surviving_emulator_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.pgrep.write_text("  4242 qemu-system-x86_64 -machine q35\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("shutdown_classified_and_clean", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_a_stop_that_was_not_classified_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.shutdown.write_text("stopping\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("shutdown_classified_and_clean", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_a_pc5_authored_workload_cannot_be_scored_as_a_generic_guest(self) -> None:
        fixture = Fixture(self.root)
        fixture.record["kernel"]["kind"] = "TestWorkload"
        for path in fixture.guests:
            path.write_text(json.dumps(fixture.record, indent=2), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("generic_guest_kind_recorded", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_a_record_that_claims_a_ps5_os_is_refused_however_clean_the_rest_is(self) -> None:
        fixture = Fixture(self.root)
        fixture.backend_log.write_text(
            fixture.backend_log.read_text(encoding="utf-8")
            + "the genuine PS5 operating system booted and PS5 OS is running\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("no_overstatement_in_the_record", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_with_no_artifacts_the_tool_reports_not_tested_rather_than_zero(self) -> None:
        argv = ["--guest", str(self.root / "absent.json"),
                "--serial", str(self.root / "absent-serial.log"), "--nonce", "aaaaaaaaaaaaaaaa",
                "--out", str(self.root / "o.json")]
        code = subprocess.run([sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *argv],
                              capture_output=True, text=True)
        self.assertEqual(3, code.returncode, code.stdout + code.stderr)
        self.assertIn("nothing to judge", code.stderr)
        self.assertFalse((self.root / "o.json").exists(), "a refusal must not leave a record behind")

    def test_mismatched_serial_and_nonce_counts_is_a_usage_error(self) -> None:
        fixture = Fixture(self.root)
        argv = ["--guest", str(fixture.guests[0]), "--guest", str(fixture.guests[1]),
                "--serial", str(fixture.serials[0]), "--nonce", fixture.nonces[0],
                "--out", str(self.root / "o.json")]
        code = subprocess.run([sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *argv],
                              capture_output=True, text=True)
        self.assertEqual(2, code.returncode)
        self.assertIn("2 --guest, 1 --serial and 1 --nonce", code.stderr)

    def test_a_backend_log_without_a_logged_pid_is_refused(self) -> None:
        """A completion line with no process behind it is a file that was already there."""
        fixture = Fixture(self.root)
        kept = [line for line in fixture.backend_log.read_text(encoding="utf-8").splitlines()
                if "emulator started" not in line]
        self.assertEqual(2, len(kept), "the fixture's backend log no longer has the shape this control edits")
        fixture.backend_log.write_text("\n".join(kept) + "\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("production_backend_observed_it",
                      [c["name"] for c in record["criteria"] if not c["met"]])

    def test_a_pid_the_runner_never_saw_running_is_refused(self) -> None:
        fixture = Fixture(self.root)
        fixture.during.write_text("   1 ?  00:00:00 systemd\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("production_backend_observed_it", unmet,
                      "the backend's own pid line, uncorroborated by the machine's process list, is not a "
                      "process — it is a string the backend printed")

    def test_a_process_list_that_was_never_captured_is_refused(self) -> None:
        fixture = Fixture(self.root)
        code, record = fixture.verdict(fixture.argv(pgrep_during=None))
        self.assertEqual(1, code)
        self.assertIn("production_backend_observed_it",
                      [c["name"] for c in record["criteria"] if not c["met"]])

    # ------------------------------------------------------------------ the cross-file couplings
    def test_the_deciders_marker_regex_matches_the_payloads_output(self) -> None:
        """`tools/guest_init.c` prints the line and this tool parses it; the two must be one format."""
        source = (ROOT / "tools" / "guest_init.c").read_text(encoding="utf-8")
        match = re.search(r'snprintf\(line, sizeof\(line\), "([^"]+)"', source)
        self.assertIsNotNone(match, "the payload's marker format is no longer a single printf")
        fmt = match.group(1)
        self.assertEqual("%s nonce=%s bootid=%s\\n", fmt,
                         "the payload changed the marker format without the decider's regex changing with it")
        rendered = f"{MARKER} nonce={'a' * 16} bootid={fixture_uuid()}"
        self.assertIsNotNone(evidence.MARKER_LINE.search(rendered.encode()),
                             "the decider cannot parse the line the payload prints")

    def test_the_payload_run_on_this_host_is_refused_because_it_is_the_host(self) -> None:
        """The strongest local control available: compile the real payload, run it *here*, feed its real
        output to the decider, and require a refusal — because the boot id it prints is this machine's.
        No emulator is involved, so nothing here may be read as a guest having run.
        """
        compiler = shutil.which("gcc")
        if compiler is None:  # pragma: no cover - recorded, not silently skipped
            self.skipTest("no C compiler on this host; the fixture above covers the parsing")
        nonce = hashlib.sha256(b"host-side-run").hexdigest()[:16]
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "init"
            subprocess.run([compiler, "-O2", "-static", f'-DPC5_GUEST_NONCE="{nonce}"', "-o", str(binary),
                            str(ROOT / "tools" / "guest_init.c")], check=True, capture_output=True)
            import guest_image

            # Bounded, because the payload prefers `/dev/ttyS0` and a host that has one would otherwise leave
            # this read waiting for a stdout that never comes: a gate that hangs is worse than a gate that
            # fails, and it is indistinguishable from one that passed at a glance at the runner.
            printed = "\n".join(guest_image.read_lines(str(binary), 2, timeout=8.0))

        self.assertIn(f"{MARKER} nonce={nonce} bootid=", printed, printed)
        host_id = Path("/proc/sys/kernel/random/boot_id")
        if not host_id.is_file():  # pragma: no cover
            self.skipTest("this host has no boot_id to compare against")
        fixture = Fixture(self.root, boots=1)
        # the fixture's recorded host id becomes the machine's real one, so the only thing separating this
        # case from a genuine guest run is that the printed value came from this kernel
        real_id = host_id.read_text(encoding="ascii").strip()
        fixture.record["host"]["boot_id"] = real_id
        for path in fixture.guests:
            path.write_text(json.dumps(fixture.record, indent=2), encoding="utf-8")
        path = fixture.serials[0]
        path.write_text(
            f"Linux version {KERNEL_VERSION}\r\n" + printed.replace(f"nonce={nonce}", f"nonce={fixture.nonces[0]}"),
            encoding="utf-8",
        )
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code, "a payload executed by the host's own kernel is not a guest boot")
        unmet = [c["name"] for c in record["criteria"] if not c["met"]]
        self.assertIn("marker_originated_in_the_guest", unmet,
                      f"the decider accepted a host-printed boot id as a guest's: {unmet}")


def fixture_uuid() -> str:
    return "abcd1234-5678-90ab-cdef-0123456789ab"


if __name__ == "__main__":
    unittest.main()
