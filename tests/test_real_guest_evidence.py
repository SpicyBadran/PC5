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
QEMU_MACHINE = "q35"
QEMU_ACCELERATOR = "tcg"
QEMU_CPU_MODEL = "EPYC-Rome"
CPUID_VENDOR = "AuthenticAMD"
CPUID_SIGNATURE = "00830f10"  # QEMU EPYC-Rome: AMD display family 23, model 49


def cpuid_line(nonce: str, boot_id: str, *, vendor: str = CPUID_VENDOR,
               max_basic: str = "0000000d", signature: str = CPUID_SIGNATURE) -> str:
    return (
        f"PC5-GUEST-CPUID nonce={nonce} bootid={boot_id} vendor={vendor} max_basic={max_basic} "
        f"leaf1_eax={signature} leaf1_ecx=00000000 leaf1_edx=00000000 "
        "leaf7_eax=00000000 leaf7_ebx=00000000 leaf7_ecx=00000000 leaf7_edx=00000000 "
        "max_extended=80000008 ext1_eax=00000000 ext1_ecx=00000000 ext1_edx=00000000"
    )


def serial_text(
    nonce: str,
    boot_id: str,
    *,
    with_kernel_version: bool = True,
    printk_timestamp: bool = False,
) -> str:
    lines = []
    if with_kernel_version:
        banner = f"Linux version {KERNEL_VERSION} (builder@runner) #1 SMP"
        lines.append(f"[    0.000000] {banner}" if printk_timestamp else banner)
    lines.append(NOTICE)
    lines.append(cpuid_line(nonce, boot_id))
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
            "experiment": "EXP-BG",
            "built_at": "2026-11-16T00:00:00Z",
            "marker": {
                "prefix": MARKER,
                "nonce": self.nonces[0],
                "expected_line": f"{MARKER} nonce={self.nonces[0]} bootid=",
            },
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
            "qemu": {"machine": QEMU_MACHINE, "accel": QEMU_ACCELERATOR, "cpu": QEMU_CPU_MODEL,
                     "kernel": str(self.kernel), "initrd": str(self.initrd),
                     "append": "console=ttyS0 rdinit=/init",
                     "serial": str(self.guest / "recorded-serial.log")},
        }
        # one record per boot: the fixture reuses the same kernel and initramfs files, which is enough to
        # exercise the pairing, and a real run rebuilds the image so its two records differ in their digests
        self.guests = []
        for index in range(boots):
            path = self.guest / f"guest-evidence-{index + 1}.json"
            boot_record = json.loads(json.dumps(self.record))
            boot_record["marker"]["nonce"] = self.nonces[index]
            boot_record["marker"]["expected_line"] = f"{MARKER} nonce={self.nonces[index]} bootid="
            boot_record["qemu"]["serial"] = str(self.guest / f"recorded-serial-{index + 1}.log")
            path.write_text(json.dumps(boot_record, indent=2), encoding="utf-8")
            self.guests.append(path)
        self.guest_json = self.guests[0]

        self.backend_logs = []
        self.durings = []
        self.pgreps = []
        for index in range(boots):
            pid = str(4242 + index)
            log_path = self.guest / f"backend-{index + 1}.log"
            log_path.write_text(
                f"2026-11-16T00:00:00+00:00 INFO  [exec.011] initialized backend=qemu-generic-guest factory_backend=qemu-generic-guest "
                f"implementation=Pc5.Core.Execution.EmulatedGuestBackend "
                f"label=EXP-BG real guest {self.nonces[index]} kind=GenericGuest\n"
                "2026-11-16T00:00:00+00:00 INFO  [exec.018] "
                f"launch platform machine={QEMU_MACHINE} accel={QEMU_ACCELERATOR} cpu={QEMU_CPU_MODEL}\n"
                f"2026-11-16T00:00:01+00:00 INFO  [exec.012] emulator started pid={pid} "
                "marker=PC5-GUEST-BOOT-COMPLETE\n"
                f"2026-11-16T00:00:02+00:00 INFO  [exec.014] completion observed: {MARKER} "
                f"nonce={self.nonces[index]} bootid={self.boot_ids[index]}\n"
                "2026-11-16T00:00:03+00:00 INFO  [harness.claim] "
                "a generic guest ran under qemu-generic-guest; this is not PS5 execution\n"
                f"2026-11-16T00:00:04+00:00 INFO  [exec.015] "
                f"guest process {pid} ended=True graceful=True stillAlive=False\n"
                "2026-11-16T00:00:05+00:00 INFO  [harness.shutdown] "
                "emulator QEMU; shutdown: emulator honoured its monitor and exited\n",
                encoding="utf-8",
            )
            self.backend_logs.append(log_path)
            during = self.guest / f"qemu-during-{index + 1}.txt"
            during.write_text(f"{pid} /usr/bin/qemu-system-x86_64 -machine q35\n", encoding="utf-8")
            self.durings.append(during)
            pgrep = self.guest / f"qemu-after-{index + 1}.txt"
            pgrep.write_text("PC5_QEMU_PGREP_EXIT=1\n", encoding="utf-8")
            self.pgreps.append(pgrep)
        self.backend_log = self.backend_logs[0]
        self.during = self.durings[0]
        self.provisioning_log = self.guest / "provision.log"
        self.provisioning_log.write_text(
            f"boot_id: {HOST_BOOT_ID}\ninstalling with apt-get: qemu-system-x86 ovmf\n", encoding="utf-8")
        self.version = self.guest / "qemu-version.txt"
        self.version.write_text("QEMU emulator version 8.2.2 (Debian 1:8.2.2+ds-)\n", encoding="utf-8")
        # Each boot has one production log for its launch, completion, claim and stop, just as the workflow does.
        self.shutdowns = self.backend_logs
        self.shutdown = self.backend_log
        self.pgrep = self.pgreps[0]

    def argv(self, **overrides: object) -> list[str]:
        values: dict[str, object] = {
            "guests": self.guests, "serials": self.serials, "nonces": self.nonces,
            "backend": self.backend_logs, "provisioning": self.provisioning_log, "version": self.version,
            "shutdown": self.shutdowns, "pgrep": self.pgreps, "pgrep_during": self.durings,
            "backend_id": "qemu-generic-guest",
        }
        values.update(overrides)
        argv: list[str] = []
        for index, (guest, serial, nonce) in enumerate(zip(values["guests"], values["serials"], values["nonces"])):
            argv += ["--guest", str(guest), "--serial", str(serial), "--nonce", str(nonce)]
            for flag, key in (("--backend-log", "backend"), ("--shutdown-log", "shutdown"),
                              ("--pgrep", "pgrep"), ("--pgrep-during", "pgrep_during")):
                items = values[key]
                if items is None:
                    continue
                item = items[index] if isinstance(items, (list, tuple)) else items
                if item is not None:
                    argv += [flag, str(item)]
        for flag, key in (("--provisioning-log", "provisioning"), ("--emulator-version", "version")):
            if values[key] is not None:
                argv += [flag, str(values[key])]
        if values["backend_id"] is not None:
            argv += ["--backend-id", str(values["backend_id"])]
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
        self.assertEqual(12, len(record["criteria"]),
                         "the decider has twelve criteria, including a nonce/boot-id-bound generic CPUID snapshot; "
                         "a count that drifts means one was "
                         "dropped without the list of refusals being noticed")
        self.assertTrue(all(c["met"] for c in record["criteria"]))
        self.assertTrue(all(boot["cpuid_report_count"] == 1 and boot["cpuid_binding_ok"]
                            and boot["cpuid_profile_matches"] for boot in record["boots"]))
        first_cpuid = record["boots"][0]["cpuid"]
        self.assertEqual(CPUID_VENDOR, first_cpuid["vendor"])
        self.assertEqual("0000000d", first_cpuid["max_basic"])
        self.assertEqual({"family": 23, "model": 49, "stepping": 0}, first_cpuid["identity"])
        self.assertEqual({"machine": QEMU_MACHINE, "accel": QEMU_ACCELERATOR, "cpu": QEMU_CPU_MODEL},
                         first_cpuid["recorded_qemu_profile"])
        self.assertTrue(all(run["qemu_profile_ok"] for run in record["backend"]["per_boot"]))
        # the E2 sentence itself contains the words "not PS5 execution", so the check is on the claims, not
        # on the substring: the record may disclaim, and may not assert
        self.assertIn("this is not PS5 execution", record["backend"]["e2_sentence"])
        self.assertEqual(["qemu-generic-guest", "qemu-generic-guest"],
                         [boot["backend_id"] for boot in record["backend"]["per_boot"]])
        self.assertTrue(all(not boot["record_backend_id_present"] and boot["record_backend_id_ok"]
                            and boot["requested_backend_id_ok"] and boot["runtime_identity_ok"]
                            and boot["reported_backend_id"] == boot["factory_backend_id"]
                            and boot["implementation"] == evidence.RUNTIME_BACKEND_IMPLEMENTATION
                            for boot in record["backend"]["per_boot"]))
        for claim in evidence.FORBIDDEN:
            self.assertNotIn(claim, json.dumps(record).lower(),
                             f"the verdict record asserts {claim!r}")
        self.assertTrue(any("PS5" in line for line in record["not_claimed"]),
                        "and it must disclaim it out loud")

    def test_the_e2_sentence_names_the_backend_that_ran(self) -> None:
        fixture = Fixture(self.root)
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(0, code)
        self.assertEqual("a generic guest ran under qemu-generic-guest; this is not PS5 execution",
                         record["backend"]["e2_sentence"])

        code, mismatch = fixture.verdict(fixture.argv(backend_id="not-qemu-generic-guest"))
        self.assertEqual(1, code)
        unmet = {item["name"] for item in mismatch["criteria"] if not item["met"]}
        self.assertIn("production_backend_observed_it", unmet,
                      "a valid backend log cannot overrule the identity the workflow actually configured")
        self.assertIn("generic_guest_kind_recorded", unmet)

        # Neither the record nor --backend-id may talk the judge into a runtime identity that the production
        # backend did not emit from its fixed factory id and concrete implementation type.
        for label, old, new in (
            ("reported", "backend=qemu-generic-guest", "backend=qemu-ovmf"),
            ("factory", "factory_backend=qemu-generic-guest", "factory_backend=qemu-ovmf"),
            ("implementation", "implementation=Pc5.Core.Execution.EmulatedGuestBackend",
             "implementation=Example.FakeBackend"),
        ):
            with self.subTest(identity=label):
                forged = Fixture(self.root / label)
                for backend_log in forged.backend_logs:
                    content = backend_log.read_text(encoding="utf-8")
                    self.assertIn(old, content)
                    backend_log.write_text(content.replace(old, new), encoding="utf-8")
                code, rejected = forged.verdict(forged.argv())
                self.assertEqual(1, code, rejected["_stdout"] + rejected["_stderr"])
                unmet = {item["name"] for item in rejected["criteria"] if not item["met"]}
                self.assertIn("production_backend_observed_it", unmet)
                self.assertIn("generic_guest_kind_recorded", unmet)
                self.assertTrue(all(not boot["runtime_identity_ok"]
                                    for boot in rejected["backend"]["per_boot"]))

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

    def test_a_hex_word_that_is_not_a_canonical_boot_id_cannot_earn_e2(self) -> None:
        fixture = Fixture(self.root)
        # The previous 8..64 hex-or-hyphen judge pattern accepted `deadbeef`; the application requires a D-format
        # UUID and refused to count that line. Keep the backend log untouched too, so this reproduces the former
        # false-green case rather than only testing a parse helper in isolation.
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], "deadbeef"), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        self.assertFalse(record["e2_earned"])
        unmet = {criterion["name"] for criterion in record["criteria"] if not criterion["met"]}
        self.assertIn("guest_emitted_its_marker", unmet)
        self.assertIn("marker_originated_in_the_guest", unmet)

    def test_marker_nonce_must_have_the_builders_exact_16_character_width(self) -> None:
        fixture = Fixture(self.root)
        fixture.nonces[:] = ["abcdef12", "fedcba98"]
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], fixture.boot_ids[index]), encoding="utf-8")
        for index, path in enumerate(fixture.guests):
            data = json.loads(path.read_text(encoding="utf-8"))
            data["marker"]["nonce"] = fixture.nonces[index]
            path.write_text(json.dumps(data), encoding="utf-8")
        fixture.backend_log.write_text(
            f"INFO  [exec.012] emulator started pid=4242 marker={MARKER}\n"
            f"INFO  [exec.014] completion observed: {MARKER} nonce={fixture.nonces[0]} "
            f"bootid={fixture.boot_ids[0]}\n"
            "INFO  [harness.claim] a generic guest ran under qemu-generic-guest; this is not PS5 execution\n",
            encoding="utf-8",
        )

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        self.assertFalse(record["e2_earned"])
        self.assertIn("guest_emitted_its_marker", {
            criterion["name"] for criterion in record["criteria"] if not criterion["met"]
        })


    def test_cli_nonce_cannot_override_the_nonce_in_the_guest_image_record(self) -> None:
        fixture = Fixture(self.root)
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["marker"]["nonce"] = "aaaaaaaaaaaaaaaa"
            path.write_text(json.dumps(data), encoding="utf-8")

        # The serial and backend quote still agree with the command-line expectation. The record's nonce is the
        # builder's commitment, however, so a caller-supplied override must not replace that source of truth.
        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        self.assertFalse(record["e2_earned"])
        criterion = {item["name"]: item for item in record["criteria"]}["guest_emitted_its_marker"]
        self.assertFalse(criterion["met"])
        self.assertIn('"record_nonce": "aaaaaaaaaaaaaaaa"', criterion["evidence"])

    def test_a_record_the_application_reader_would_refuse_is_not_e2_evidence(self) -> None:
        def missing_expected_line(record: dict) -> None:
            record["marker"].pop("expected_line")

        def mismatched_expected_line(record: dict) -> None:
            record["marker"]["expected_line"] = f"{MARKER} nonce=ffffffffffffffff bootid="

        def wrong_marker_prefix(record: dict) -> None:
            record["marker"]["prefix"] = "OTHER-GUEST-MARKER"

        def missing_experiment(record: dict) -> None:
            record.pop("experiment")

        def empty_built_at(record: dict) -> None:
            record["built_at"] = ""

        def missing_append(record: dict) -> None:
            record["qemu"].pop("append")

        def missing_serial_path(record: dict) -> None:
            record["qemu"].pop("serial")

        def missing_machine(record: dict) -> None:
            record["qemu"].pop("machine")

        def wrong_acceleration(record: dict) -> None:
            record["qemu"]["accel"] = "kvm"

        def wrong_cpu_model(record: dict) -> None:
            record["qemu"]["cpu"] = "host"

        def float_kernel_size(record: dict) -> None:
            record["kernel"]["bytes"] = float(record["kernel"]["bytes"])

        def float_initramfs_size(record: dict) -> None:
            record["initramfs"]["bytes"] = float(record["initramfs"]["bytes"])

        mutations = (
            ("missing-expected-line", missing_expected_line, "guest_emitted_its_marker"),
            ("mismatched-expected-line", mismatched_expected_line, "guest_emitted_its_marker"),
            ("wrong-marker-prefix", wrong_marker_prefix, "guest_emitted_its_marker"),
            ("missing-experiment", missing_experiment, "image_identity_holds"),
            ("empty-built-at", empty_built_at, "image_identity_holds"),
            ("missing-append", missing_append, "image_identity_holds"),
            ("missing-serial-path", missing_serial_path, "image_identity_holds"),
            ("missing-machine", missing_machine, "image_identity_holds"),
            ("wrong-acceleration", wrong_acceleration, "image_identity_holds"),
            ("wrong-cpu-model", wrong_cpu_model, "image_identity_holds"),
            ("float-kernel-size", float_kernel_size, "image_identity_holds"),
            ("float-initramfs-size", float_initramfs_size, "image_identity_holds"),
        )
        for label, mutate, criterion_name in mutations:
            with self.subTest(record_mutation=label):
                fixture = Fixture(self.root / label)
                for path in fixture.guests:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    mutate(data)
                    path.write_text(json.dumps(data), encoding="utf-8")

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                criterion = {item["name"]: item for item in record["criteria"]}[criterion_name]
                self.assertFalse(criterion["met"], criterion["evidence"])

    def test_empty_kernel_version_in_the_first_record_cannot_attribute_any_boot(self) -> None:
        fixture = Fixture(self.root)
        data = json.loads(fixture.guests[0].read_text(encoding="utf-8"))
        data["kernel"]["version"] = ""
        fixture.guests[0].write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["emulator_ran_this_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("names no kernel build", criterion["evidence"])

    def test_each_boot_must_use_its_own_recorded_kernel_version(self) -> None:
        fixture = Fixture(self.root)
        data = json.loads(fixture.guests[1].read_text(encoding="utf-8"))
        del data["kernel"]["version"]
        fixture.guests[1].write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["emulator_ran_this_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("log 2: image names no kernel build", criterion["evidence"])

    def test_every_boot_must_be_recorded_as_a_generic_guest(self) -> None:
        fixture = Fixture(self.root)
        data = json.loads(fixture.guests[1].read_text(encoding="utf-8"))
        data["kernel"]["kind"] = "TestWorkload"
        fixture.guests[1].write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["generic_guest_kind_recorded"]
        self.assertFalse(criterion["met"])
        self.assertIn("TestWorkload", criterion["evidence"])

    def test_all_boot_records_must_agree_on_the_backend_id(self) -> None:
        fixture = Fixture(self.root)
        for index, path in enumerate(fixture.guests):
            data = json.loads(path.read_text(encoding="utf-8"))
            data["backend_id"] = "qemu-generic-guest" if index == 0 else "other-emulator"
            path.write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["generic_guest_kind_recorded"]
        self.assertFalse(criterion["met"])
        self.assertIn("backend ids", criterion["evidence"])

    def test_rehashed_files_must_be_the_files_named_for_qemu_to_load(self) -> None:
        for artifact, qemu_key in (("kernel", "kernel"), ("initramfs", "initrd")):
            with self.subTest(artifact=artifact):
                fixture = Fixture(self.root / artifact)
                decoy = fixture.guest / f"different-{artifact}"
                decoy.write_bytes(f"a different {artifact}".encode())
                for path in fixture.guests:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    data["qemu"][qemu_key] = str(decoy)
                    path.write_text(json.dumps(data), encoding="utf-8")

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                criterion = {item["name"]: item for item in record["criteria"]}["image_identity_holds"]
                self.assertFalse(criterion["met"])
                self.assertIn("qemu", criterion["evidence"])

    def test_a_malformed_extra_tagged_backend_event_is_not_ignored(self) -> None:
        for event_id in ("exec.012", "exec.014", "exec.018"):
            with self.subTest(event_id=event_id):
                fixture = Fixture(self.root / event_id.replace(".", "-"))
                fixture.backend_log.write_text(
                    fixture.backend_log.read_text(encoding="utf-8")
                    + f"2026-11-16T00:00:05+00:00 INFO  [{event_id}] not a valid event\n",
                    encoding="utf-8",
                )

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                self.assertIn("production_backend_observed_it",
                              [item["name"] for item in record["criteria"] if not item["met"]])


    def test_a_tagged_event_with_an_unknown_log_level_is_not_ignored(self) -> None:
        fixture = Fixture(self.root)
        fixture.backend_log.write_text(
            fixture.backend_log.read_text(encoding="utf-8")
            + "2026-11-16T00:00:05+00:00 FATAL [exec.012] emulator started pid=9999 "
              "marker=PC5-GUEST-BOOT-COMPLETE\n",
            encoding="utf-8",
        )

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("2 tagged start events", criterion["evidence"])

    def test_malformed_json_objects_and_nested_types_refuse_without_a_traceback(self) -> None:
        for index, value in enumerate(("[]", "null", "{not-json")):
            with self.subTest(record=value):
                fixture = Fixture(self.root / f"malformed-{index}")
                fixture.guests[0].write_text(value, encoding="utf-8")
                code, record = fixture.verdict(fixture.argv())
                self.assertEqual(1, code, record.get("_stdout", "") + record.get("_stderr", ""))
                self.assertNotIn("Traceback", record.get("_stderr", ""))
                self.assertIn("image_identity_holds", {
                    item["name"] for item in record.get("criteria", []) if not item["met"]
                })

        fixture = Fixture(self.root / "nested")
        data = json.loads(fixture.guests[0].read_text(encoding="utf-8"))
        data["kernel"] = ["not", "an", "object"]
        fixture.guests[0].write_text(json.dumps(data), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code, record.get("_stdout", "") + record.get("_stderr", ""))
        self.assertNotIn("Traceback", record.get("_stderr", ""))
        self.assertFalse({item["name"]: item for item in record["criteria"]}["image_identity_holds"]["met"])

    def test_non_string_backend_id_cannot_name_a_fictional_e2_backend(self) -> None:
        fixture = Fixture(self.root)
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["backend_id"] = {"not": "a backend id"}
            path.write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        self.assertFalse(record["e2_earned"])
        criterion = {item["name"]: item for item in record["criteria"]}["generic_guest_kind_recorded"]
        self.assertFalse(criterion["met"])
        self.assertIn("backend ids", criterion["evidence"])

    def test_backend_event_order_must_match_start_completion_and_claim(self) -> None:
        fixture = Fixture(self.root)
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        init_index = next(i for i, line in enumerate(lines) if "[exec.011]" in line)
        start_index = next(i for i, line in enumerate(lines) if "[exec.012]" in line)
        lines[init_index], lines[start_index] = lines[start_index], lines[init_index]
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("event order", criterion["evidence"])

    def test_shutdown_must_follow_the_claim_in_the_single_ordered_backend_log(self) -> None:
        fixture = Fixture(self.root)
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        claim = next(i for i, line in enumerate(lines) if "[harness.claim]" in line)
        stop = next(i for i, line in enumerate(lines) if "[exec.015]" in line)
        lines[claim], lines[stop] = lines[stop], lines[claim]
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["shutdown_classified_and_clean"]
        self.assertFalse(criterion["met"])
        self.assertIn("event order", criterion["evidence"])

    def test_host_boot_id_must_agree_with_the_independent_host_facts_log(self) -> None:
        fixture = Fixture(self.root)
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["host"]["boot_id"] = "abcdefab-cdef-abcd-efab-cdefabcdefab"
            path.write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["marker_originated_in_the_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("host facts log", criterion["evidence"])

    def test_missing_provisioning_log_cannot_establish_guest_origin(self) -> None:
        fixture = Fixture(self.root)

        code, record = fixture.verdict(fixture.argv(provisioning=None))

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["marker_originated_in_the_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("provisioning log", criterion["evidence"])

    def test_guest_pid_must_match_a_process_id_field_not_a_substring(self) -> None:
        fixture = Fixture(self.root)
        fixture.during.write_text("14242 /usr/bin/qemu-system-x86_64 -machine q35\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("did not see pid 4242", criterion["evidence"])

    def test_missing_after_shutdown_process_capture_is_not_an_empty_clean_capture(self) -> None:
        fixture = Fixture(self.root)

        code, record = fixture.verdict(fixture.argv(pgrep=None))

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["shutdown_classified_and_clean"]
        self.assertFalse(criterion["met"])
        self.assertIn("process capture missing", criterion["evidence"])

    def test_backend_stop_events_must_bind_the_pid_and_report_a_completed_classified_stop(self) -> None:
        fixture = Fixture(self.root)
        fixture.shutdown.write_text(
            "2026-11-16T00:00:03+00:00 INFO  [exec.015] "
            "guest process 9999 ended=False graceful=False stillAlive=True\n"
            "2026-11-16T00:00:04+00:00 INFO  [harness.shutdown] "
            "emulator QEMU; shutdown: pid 9999 still alive after Kill, orphan suspected\n",
            encoding="utf-8",
        )

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["shutdown_classified_and_clean"]
        self.assertFalse(criterion["met"])
        self.assertIn("stop event", criterion["evidence"])

    def test_forbidden_ps5_claim_inside_a_guest_record_is_not_hidden_from_the_judge(self) -> None:
        fixture = Fixture(self.root)
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["kernel"]["origin"] = "the genuine PS5 operating system booted"
            path.write_text(json.dumps(data), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["no_overstatement_in_the_record"]
        self.assertFalse(criterion["met"])
        self.assertIn("genuine ps5 operating system booted", criterion["evidence"])

    def test_running_notice_must_be_its_own_serial_line(self) -> None:
        fixture = Fixture(self.root)
        for index, path in enumerate(fixture.serials):
            lines = [
                f"Linux version {KERNEL_VERSION} (builder@runner) #1 SMP",
                f"kernel parameter {NOTICE} was ignored",
                f"{MARKER} nonce={fixture.nonces[index]} bootid={fixture.boot_ids[index]}",
            ]
            path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["guest_userspace_reached_the_payload"]
        self.assertFalse(criterion["met"])

    def test_backend_completion_quote_must_match_a_canonical_serial_line(self) -> None:
        bad_ids = (
            "deadbeef",  # the old judge accepted any 8..64 hex/hyphen characters
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",  # canonical shape, but not this boot's serial line
        )
        for index, boot_id in enumerate(bad_ids):
            with self.subTest(boot_id=boot_id):
                fixture = Fixture(self.root / f"backend-quote-{index}")
                fixture.backend_log.write_text(
                    f"INFO  [exec.012] emulator started pid=4242 marker={MARKER}\n"
                    f"INFO  [exec.014] completion observed: {MARKER} nonce={fixture.nonces[0]} bootid={boot_id}\n"
                    "INFO  [harness.claim] a generic guest ran under qemu-generic-guest; this is not PS5 execution\n",
                    encoding="utf-8",
                )

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                self.assertFalse(record["e2_earned"])
                unmet = {criterion["name"] for criterion in record["criteria"] if not criterion["met"]}
                self.assertIn("production_backend_observed_it", unmet)

    def test_backend_completion_quote_is_bound_to_boot_one_not_any_serial_log(self) -> None:
        fixture = Fixture(self.root)
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        completion_index = next(i for i, line in enumerate(lines) if "[exec.014]" in line)
        lines[completion_index] = (f"INFO  [exec.014] completion observed: {MARKER} nonce={fixture.nonces[1]} "
                                  f"bootid={fixture.boot_ids[1]}")
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("later boot, not boot 1", criterion["evidence"])

    def test_untagged_completion_text_is_not_a_backend_quote(self) -> None:
        fixture = Fixture(self.root)
        fixture.backend_log.write_text(
            f"INFO  [exec.012] emulator started pid=4242 marker={MARKER}\n"
            f"untrusted completion observed: {MARKER} nonce={fixture.nonces[0]} "
            f"bootid={fixture.boot_ids[0]}\n"
            "INFO  [harness.claim] a generic guest ran under qemu-generic-guest; this is not PS5 execution\n",
            encoding="utf-8",
        )

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("without an `exec.014` event tag", criterion["evidence"])

    def test_duplicate_backend_completion_quotes_are_ambiguous(self) -> None:
        fixture = Fixture(self.root)
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        completion_index = next(i for i, line in enumerate(lines) if "[exec.014]" in line)
        lines.insert(completion_index + 1, lines[completion_index])
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("2 tagged completion quotes are ambiguous", criterion["evidence"])

    def test_backend_claim_must_equal_the_judges_exact_e2_sentence(self) -> None:
        fixture = Fixture(self.root)
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        claim_index = next(i for i, line in enumerate(lines) if "[harness.claim]" in line)
        lines[claim_index] = "INFO  [harness.claim] a generic guest ran under qemu-generic-guest; generic execution"
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("expected 'a generic guest ran under qemu-generic-guest; this is not PS5 execution'",
                      criterion["evidence"])

    def test_missing_unread_or_malformed_host_boot_id_cannot_establish_guest_origin(self) -> None:
        for invalid in ("missing", "unread", "deadbeef"):
            with self.subTest(host_boot_id=invalid):
                fixture = Fixture(self.root / f"host-boot-id-{invalid}")
                for path in fixture.guests:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if invalid == "missing":
                        del data["host"]["boot_id"]
                    else:
                        data["host"]["boot_id"] = invalid
                    path.write_text(json.dumps(data), encoding="utf-8")

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                criterion = {item["name"]: item for item in record["criteria"]}["marker_originated_in_the_guest"]
                self.assertFalse(criterion["met"])
                self.assertIn("canonical UUID", criterion["evidence"])

    def test_host_boot_id_comparison_is_case_insensitive_for_uuid_text(self) -> None:
        fixture = Fixture(self.root)
        host_id = "abcdefab-cdef-abcd-efab-cdefabcdefab"
        for path in fixture.guests:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["host"]["boot_id"] = host_id
            path.write_text(json.dumps(data), encoding="utf-8")
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], host_id.upper()), encoding="utf-8")
        lines = fixture.backend_log.read_text(encoding="utf-8").splitlines()
        completion_index = next(i for i, line in enumerate(lines) if "[exec.014]" in line)
        lines[completion_index] = (f"INFO  [exec.014] completion observed: {MARKER} nonce={fixture.nonces[0]} "
                                  f"bootid={host_id.upper()}")
        fixture.backend_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["marker_originated_in_the_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("building host's own", criterion["evidence"])

    def test_boot_id_in_provisioning_log_is_compared_case_insensitively(self) -> None:
        fixture = Fixture(self.root)
        fixture.provisioning_log.write_text(
            f"provisioning recorded boot id {fixture.boot_ids[0].upper()}\n", encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["marker_originated_in_the_guest"]
        self.assertFalse(criterion["met"])
        self.assertIn("already present in the provisioning log", criterion["evidence"])

    def test_a_boot_that_cannot_be_attributed_to_the_built_image_is_refused(self) -> None:
        fixture = Fixture(self.root)
        for index, path in enumerate(fixture.serials):
            path.write_text(serial_text(fixture.nonces[index], fixture.boot_ids[index],
                                        with_kernel_version=False), encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("emulator_ran_this_guest", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_kernel_printk_timestamp_prefix_does_not_hide_the_recorded_banner(self) -> None:
        fixture = Fixture(self.root)
        for index, path in enumerate(fixture.serials):
            path.write_text(
                serial_text(fixture.nonces[index], fixture.boot_ids[index], printk_timestamp=True),
                encoding="utf-8",
            )

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(0, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["emulator_ran_this_guest"]
        self.assertTrue(criterion["met"], criterion["evidence"])
        self.assertEqual("each boot's recorded kernel version appears in its own Linux version banner",
                         criterion["evidence"])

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
        requires the exact canonical completion line to match the serial artifact, so this fixture — a
        backend log whose `exec.014` quotes the notice, everything else intact — must refuse, and must say
        *which* line it refused to believe.
        """
        fixture = Fixture(self.root)
        fixture.backend_log.write_text(
            f"INFO  [exec.012] emulator started pid=4242 marker={MARKER}\n"
            f"INFO  [exec.014] completion observed: {NOTICE}\n"
            "INFO  [harness.claim] a generic guest ran under qemu-generic-guest; this is not PS5 execution\n",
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
        fixture.pgrep.write_text(
            "4242 /usr/bin/qemu-system-x86_64 -machine q35\nPC5_QEMU_PGREP_EXIT=0\n", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        self.assertIn("shutdown_classified_and_clean", [c["name"] for c in record["criteria"] if not c["met"]])

    def test_an_empty_precreated_pgrep_file_is_not_a_clean_process_capture(self) -> None:
        fixture = Fixture(self.root)
        fixture.pgrep.write_text("", encoding="utf-8")
        code, record = fixture.verdict(fixture.argv())
        self.assertEqual(1, code)
        criterion = {c["name"]: c for c in record["criteria"]}["shutdown_classified_and_clean"]
        self.assertFalse(criterion["met"])
        self.assertIn("explicit pgrep status", criterion["evidence"])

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
                "--backend-id", "qemu-generic-guest", "--out", str(self.root / "o.json")]
        code = subprocess.run([sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *argv],
                              capture_output=True, text=True)
        self.assertEqual(3, code.returncode, code.stdout + code.stderr)
        self.assertIn("nothing to judge", code.stderr)
        self.assertFalse((self.root / "o.json").exists(), "a refusal must not leave a record behind")

    def test_mismatched_serial_and_nonce_counts_is_a_usage_error(self) -> None:
        fixture = Fixture(self.root)
        argv = ["--guest", str(fixture.guests[0]), "--guest", str(fixture.guests[1]),
                "--serial", str(fixture.serials[0]), "--nonce", fixture.nonces[0],
                "--backend-id", "qemu-generic-guest", "--out", str(self.root / "o.json")]
        code = subprocess.run([sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *argv],
                              capture_output=True, text=True)
        self.assertEqual(2, code.returncode)
        self.assertIn("2 --guest, 1 --serial and 1 --nonce", code.stderr)

        mismatched_capture = fixture.argv()
        pgrep_indexes = [i for i, value in enumerate(mismatched_capture) if value == "--pgrep"]
        del mismatched_capture[pgrep_indexes[-1]:pgrep_indexes[-1] + 2]
        capture_code, capture_record = fixture.verdict(mismatched_capture)
        self.assertEqual(2, capture_code, capture_record.get("_stderr", ""))
        self.assertIn("--pgrep=1", capture_record["_stderr"],
                      "one boot's post-stop capture must not be silently borrowed for both boots")

        missing_expected_id = fixture.argv()
        backend_id_index = missing_expected_id.index("--backend-id")
        del missing_expected_id[backend_id_index:backend_id_index + 2]
        missing_id = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "real_guest_evidence.py"), *missing_expected_id],
            capture_output=True, text=True,
        )
        self.assertEqual(2, missing_id.returncode)
        self.assertIn("--backend-id", missing_id.stderr,
                      "the expected factory/runtime id is mandatory, not a silent optional cross-check")

    def test_a_backend_log_without_a_logged_pid_is_refused(self) -> None:
        """A completion line with no process behind it is a file that was already there."""
        fixture = Fixture(self.root)
        kept = [line for line in fixture.backend_log.read_text(encoding="utf-8").splitlines()
                if "emulator started" not in line]
        self.assertEqual(6, len(kept), "the fixture's per-boot backend log no longer has the shape this control edits")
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
            payload_lines = guest_image.read_lines(str(binary), 3, timeout=8.0)
            self.assertEqual(3, len(payload_lines), payload_lines)
            self.assertTrue(payload_lines[1].startswith(f"PC5-GUEST-CPUID nonce={nonce} bootid="), payload_lines[1])
            printed = "\n".join(payload_lines)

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


class GenericGuestCpuEvidenceTests(unittest.TestCase):
    """Focused E2 controls for the recorded generic CPU profile, without changing historical test ledgers."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_generic_guest_cpuid_report_is_required_once_and_bound_to_its_image_boot_and_model(self) -> None:
        mutations = (
            ("missing", lambda line, nonce, boot_id: None),
            ("malformed-only", lambda line, nonce, boot_id: "PC5-GUEST-CPUID truncated"),
            ("duplicate", lambda line, nonce, boot_id: line + "\n" + line),
            ("valid-plus-malformed", lambda line, nonce, boot_id: line + "\nPC5-GUEST-CPUID truncated"),
            ("wrong-nonce", lambda line, nonce, boot_id: line.replace(f"nonce={nonce}", "nonce=ffffffffffffffff", 1)),
            ("wrong-boot-id", lambda line, nonce, boot_id: line.replace(boot_id, "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", 1)),
            ("wrong-vendor", lambda line, nonce, boot_id: line.replace(CPUID_VENDOR, "GenuineIntel", 1)),
            ("wrong-family-model", lambda line, nonce, boot_id: line.replace(CPUID_SIGNATURE, "000906f2", 1)),
            ("wrong-max-leaf", lambda line, nonce, boot_id: line.replace("max_basic=0000000d", "max_basic=00000007", 1)),
        )
        for label, mutate in mutations:
            with self.subTest(cpuid_mutation=label):
                fixture = Fixture(self.root / label)
                for index, path in enumerate(fixture.serials):
                    lines = path.read_text(encoding="utf-8").splitlines()
                    cpuid_index = next(i for i, line in enumerate(lines) if line.startswith("PC5-GUEST-CPUID "))
                    original = lines[cpuid_index]
                    changed = mutate(original, fixture.nonces[index], fixture.boot_ids[index])
                    if changed is None:
                        lines.pop(cpuid_index)
                    else:
                        lines[cpuid_index:cpuid_index + 1] = changed.splitlines()
                    path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")

                code, record = fixture.verdict(fixture.argv())

                self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
                if label == "valid-plus-malformed":
                    self.assertTrue(all(boot["cpuid_report_count"] == 2 for boot in record["boots"]),
                                    "the count must include malformed tagged reports, not only valid matches")
                criterion = {item["name"]: item for item in record["criteria"]}[
                    "generic_guest_cpuid_matches_recorded_profile"]
                self.assertFalse(criterion["met"], criterion["evidence"])
                self.assertFalse(record["e2_earned"])

    def test_production_backend_must_log_the_recorded_generic_qemu_profile(self) -> None:
        fixture = Fixture(self.root)
        for path in fixture.backend_logs:
            text = path.read_text(encoding="utf-8")
            self.assertIn(f"cpu={QEMU_CPU_MODEL}", text)
            path.write_text(text.replace(f"cpu={QEMU_CPU_MODEL}", "cpu=host"), encoding="utf-8")

        code, record = fixture.verdict(fixture.argv())

        self.assertEqual(1, code, record["_stdout"] + record["_stderr"])
        criterion = {item["name"]: item for item in record["criteria"]}["production_backend_observed_it"]
        self.assertFalse(criterion["met"])
        self.assertIn("QEMU profile=mismatched", criterion["evidence"])


def fixture_uuid() -> str:
    return "abcd1234-5678-90ab-cdef-0123456789ab"


if __name__ == "__main__":
    unittest.main()
