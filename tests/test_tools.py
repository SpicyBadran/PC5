"""Unit tests for the PC5 host tools (no emulator required)."""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
# And the tests directory itself: `mbr_fixture` is a sibling module, and `unittest discover -s tests`
# puts `tests/` on sys.path while `python3 -m unittest tests.test_tools` — the form
# `tools/ci_triage.py` uses when it walks the files one at a time — does not. Without this line the
# module raises ModuleNotFoundError in the walk, the walk reports the file as broken, and the ~30
# cases here never run in the per-file pass that exists to attribute a red to a file. Discovered runs
# hid it; the aggregate run hid it; only the attribution pass showed it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import firmware  # noqa: E402
import mbr_fixture  # noqa: E402
import mkiso  # noqa: E402
import verify_iso  # noqa: E402


class MkIsoTests(unittest.TestCase):
    def make_boot_image(self):
        image = bytearray(4096)
        image[0:3] = b"\xfa\xeb\xfe"
        image[0xE00:0xE08] = b"PC5BOOT1"
        return bytes(image)

    def build(self, files=None):
        builder = mkiso.IsoBuilder(volume_id="PC5TEST")
        builder.set_bios_boot_image(self.make_boot_image(), desc_offset=0xE00)
        builder.set_mbr_code(mbr_fixture.synthetic())
        for name, data in (files or {"KERNEL.BIN": b"\xeb\x05PC5K\x01" + bytes(2048)}).items():
            builder.add_file(name, data)
        return builder.build()

    def test_layout_is_deterministic(self):
        a, info_a = self.build()
        b, info_b = self.build()
        self.assertEqual(info_a["sha256"], info_b["sha256"])
        self.assertEqual(len(a) % 2048, 0)

    def test_source_date_epoch_makes_builds_byte_identical(self):
        """The image must not embed the wall clock when SOURCE_DATE_EPOCH is set."""
        old = os.environ.get("SOURCE_DATE_EPOCH")
        os.environ["SOURCE_DATE_EPOCH"] = "1700000000"
        try:
            a, _ = self.build()
            import time

            time.sleep(1.1)  # a different wall-clock second
            b, _ = self.build()
        finally:
            if old is None:
                os.environ.pop("SOURCE_DATE_EPOCH", None)
            else:
                os.environ["SOURCE_DATE_EPOCH"] = old
        self.assertEqual(a, b)

    def test_volume_descriptors(self):
        image, info = self.build()
        pvd = image[16 * 2048:17 * 2048]
        self.assertEqual(pvd[0], 1)
        self.assertEqual(pvd[1:6], b"CD001")
        self.assertEqual(pvd[40:72].rstrip(), b"PC5TEST")
        self.assertEqual(struct.unpack_from("<H", pvd, 128)[0], 2048)
        self.assertEqual(struct.unpack_from("<I", pvd, 80)[0], len(image) // 2048)
        brvd = image[17 * 2048:18 * 2048]
        self.assertEqual(brvd[0], 0)
        self.assertEqual(brvd[7:30], b"EL TORITO SPECIFICATION")

    def test_boot_catalog_checksum(self):
        image, info = self.build()
        lba = info["layout"]["boot_catalog_lba"]
        cat = image[lba * 2048:(lba + 1) * 2048]
        self.assertEqual(cat[0], 0x01)
        self.assertEqual(cat[30:32], b"\x55\xaa")
        self.assertEqual(sum(struct.unpack("<16H", cat[0:32])) % 0x10000, 0)
        # the initial/default entry sits at offset 32 (a BIOS reads it there)
        # and the virtual sector count must be in 512-byte units
        self.assertEqual(cat[32], 0x88)
        self.assertEqual(cat[33], 0x00)
        self.assertEqual(struct.unpack_from("<H", cat, 32 + 6)[0], 8)

    def test_boot_descriptor_is_patched(self):
        image, info = self.build()
        lba = info["layout"]["bios_boot_image_lba"]
        desc = image[lba * 2048 + 0xE00: lba * 2048 + 0xE00 + 64]
        self.assertEqual(desc[0:8], b"PC5BOOT1")
        self.assertEqual(struct.unpack_from("<I", desc, 8)[0], info["kernel"]["lba"])
        self.assertEqual(struct.unpack_from("<I", desc, 12)[0], info["kernel"]["bytes"])
        self.assertEqual(struct.unpack_from("<I", desc, 60)[0], zlib.crc32(desc[0:60]) & 0xFFFFFFFF)

    def test_verifier_accepts_good_image(self):
        image, info = self.build()
        with tempfile.NamedTemporaryFile(suffix=".iso", delete=False) as img:
            img.write(image)
            path = img.name
        try:
            rep = verify_iso.verify(path)
            self.assertTrue(rep.ok, [c for c in rep.checks if not c["ok"]])
        finally:
            os.unlink(path)

    def test_verifier_rejects_broken_catalog(self):
        image, info = self.build()
        image = bytearray(image)
        lba = info["layout"]["boot_catalog_lba"]
        image[lba * 2048 + 30] ^= 0xFF  # corrupt the 55AA signature
        with tempfile.NamedTemporaryFile(suffix=".iso", delete=False) as img:
            img.write(image)
            path = img.name
        try:
            rep = verify_iso.verify(path)
            self.assertFalse(rep.ok)
        finally:
            os.unlink(path)


class FirmwareToolTests(unittest.TestCase):
    def analyze_bytes(self, data):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(data)
            path = fh.name
        try:
            return firmware.analyze(path)
        finally:
            os.unlink(path)

    def test_identifies_slb2_container(self):
        data = b"SLB2" + bytes(60) + b"\x00PS5UPDATE1.PUP\x00" + bytes(4096)
        report = self.analyze_bytes(data)
        self.assertIn("SLB2", report["kind"])
        self.assertTrue(any("PS5UPDATE1.PUP" in f["detail"] for f in report["findings"]))
        self.assertEqual(len(report["sha256"]), 64)

    def test_identifies_finalised_package(self):
        data = bytearray(0x2000)
        data[0:4] = b"\x7fFIH"
        struct.pack_into("<Q", data, 0x10, 0x10000)
        report = self.analyze_bytes(bytes(data))
        self.assertIn("FIH", report["kind"])
        self.assertTrue(any("PFS image offset" == f["probe"] for f in report["findings"]))

    def test_unidentified_is_reported_honestly(self):
        report = self.analyze_bytes(b"not a firmware at all" * 100)
        self.assertEqual(report["kind"], "unidentified")
        self.assertTrue(report["notes"])

    def test_manifest_round_trip(self):
        data = b"SLB2" + bytes(4096)
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(data)
            fw_path = fh.name
        manifest_path = tempfile.mktemp(suffix=".json")
        c_path = tempfile.mktemp(suffix=".c")
        try:
            report = firmware.analyze(fw_path)
            firmware.write_manifest(report, manifest_path)
            with open(manifest_path, encoding="utf-8") as fh:
                manifest = json.load(fh)
            self.assertEqual(manifest["schema"], "pc5.firmware-manifest/1")
            firmware.manifest_to_c(manifest, c_path)
            with open(c_path, encoding="utf-8") as fh:
                src = fh.read()
            self.assertIn("pc5_fw_manifest", src)
            self.assertIn(report["sha256"][:16], src)
        finally:
            for p in (fw_path, manifest_path, c_path):
                if os.path.exists(p):
                    os.unlink(p)


class KernelUnitTests(unittest.TestCase):
    def test_kernel_unit_binary(self):
        out = os.path.join(tempfile.gettempdir(), "pc5-kunit")
        cc = os.environ.get("CC", "gcc")
        cmd = [cc, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Wno-unused-parameter",
               "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-DPC5_HOST_TEST",
               "-I", os.path.join(ROOT, "kernel", "include"), "-o", out,
               os.path.join(ROOT, "tests", "kernel_unit.c"),
               os.path.join(ROOT, "kernel", "lib.c"),
               os.path.join(ROOT, "kernel", "mem.c"),
               os.path.join(ROOT, "kernel", "chain.c"),
               os.path.join(ROOT, "kernel", "block.c"),
               os.path.join(ROOT, "kernel", "sha256.c"),
               os.path.join(ROOT, "kernel", "part.c"),
               os.path.join(ROOT, "kernel", "fat32.c")]
        build = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr[-2000:])
        run = subprocess.run([out], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


class ReproducibilityTests(unittest.TestCase):
    def test_command_line_epoch_pins_the_build_date(self):
        """A make command-line variable is not exported to the shell; the build
        must still honour `make SOURCE_DATE_EPOCH=...` when computing the date."""
        out = subprocess.run(["make", "-s", "info", "SOURCE_DATE_EPOCH=1700000000"],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertIn("2023-11-14T22:13:20Z", out.stdout)


class BuiltImageTests(unittest.TestCase):
    """Only runs when build/pc5.iso exists."""

    def test_built_iso_verifies(self):
        iso = os.path.join(ROOT, "build", "pc5.iso")
        info = os.path.join(ROOT, "build", "build-info.json")
        if not os.path.exists(iso):
            self.skipTest("build/pc5.iso not built")
        rep = verify_iso.verify(iso, info if os.path.exists(info) else None)
        self.assertTrue(rep.ok, [c for c in rep.checks if not c["ok"]])
        with open(info, encoding="utf-8") as fh:
            build_info = json.load(fh)
        self.assertEqual(build_info["sha256"], rep.data["sha256"])

class BuildMetaTests(unittest.TestCase):
    """tools/buildmeta.py adds provenance without touching the image."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pc5-meta-")
        self.iso = os.path.join(self.tmp, "pc5.iso")
        with open(self.iso, "wb") as fh:
            fh.write(b"\xeb\x05PC5K" + bytes(2048))
        import hashlib

        self.sha = hashlib.sha256(open(self.iso, "rb").read()).hexdigest()
        self.info = os.path.join(self.tmp, "build-info.json")
        with open(self.info, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "volume_id": "PC5",
                    "iso_bytes": 2053,
                    "iso_sectors": 2,
                    "sha256": self.sha,
                    "layout": {},
                    "kernel": {"lba": 1, "bytes": 2053},
                    "files": [],
                },
                fh,
            )

    def report(self, failures=0):
        path = os.path.join(self.tmp, "verify.json")
        checks = [{"name": "ok", "ok": True} for _ in range(3)]
        checks += [{"name": f"bad{i}", "ok": False} for i in range(failures)]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"ok": not failures, "checks": checks}, fh)
        return path

    def run_meta(self, *extra):
        cmd = [
            sys.executable,
            os.path.join(ROOT, "tools", "buildmeta.py"),
            "--info", self.info,
            "--iso", self.iso,
            "--version", "9.9.9",
            "--commit", "0" * 40,
            "--build-id", "deadbeef",
            "--source-date-epoch", "1700000000",
            *extra,
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_adds_metadata_and_rechecks_hash(self):
        run = self.run_meta("--verify-report", self.report())
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(self.info, encoding="utf-8") as fh:
            info = json.load(fh)
        build = info["build"]
        self.assertEqual(build["schema"], "pc5.build-metadata/1")
        self.assertEqual(build["version"], "9.9.9")
        self.assertEqual(build["source_date_epoch"], 1700000000)
        self.assertEqual(build["artifact"]["sha256_rechecked"], self.sha)
        self.assertEqual(build["verification"]["verdict"], "PASS")
        # the structural record mkiso wrote is preserved for the verifier
        self.assertEqual(info["sha256"], self.sha)
        self.assertIn("files", info)

    def test_refuses_a_failing_verification(self):
        run = self.run_meta("--verify-report", self.report(failures=2))
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("FAILED iso_structure", run.stderr)

    def test_refuses_an_image_that_does_not_match_the_record(self):
        with open(self.iso, "ab") as fh:
            fh.write(b"tampered")
        run = self.run_meta()
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("does not match the build record", run.stderr)


    def _firmware_report(self, iso_sha=None, passed=True, failures=0, not_tested=1):
        """A stand-in for `build/ovmf-report.json`, shaped as `tests/ovmf_boot.py` writes it.

        `data.environment.iso_sha256` is the field that binds a boot verdict to the
        bytes that were booted, so it is the field these tests move around.
        """
        checks = [{"name": "the ISO embeds the release ESP the build produced",
                   "state": "pass", "detail": ""}]
        checks += [{"name": "the boot profile can be read from the medium",
                    "state": "pass", "detail": ""}]
        checks += [{"name": "loader refuses a corrupted header", "state": "skip",
                    "detail": "no header field to corrupt yet"}] * not_tested
        checks += [{"name": f"genuine firmware stage {i}", "state": "fail", "detail": "x"}
                   for i in range(failures)]
        checks += [{"name": f"genuine firmware stage ok {i}", "state": "pass", "detail": ""}
                   for i in range(4)]
        report = {
            "checks": checks,
            "passed": passed,
            "exit_code": 0 if passed else 2,
            "not_applicable": not_tested,
            "data": {
                "status": "passed" if passed else "failed",
                "environment": {
                    "iso": "pc5.iso",
                    "iso_sha256": self.sha if iso_sha is None else iso_sha,
                    "efi_image_sha256": "e" * 64,
                    "profile": {"key": "x64", "kernel": "KERNEL64.BIN"},
                    "qemu_version": "QEMU emulator version 11.0.2",
                    "ovmf_code": "/tmp/edk2-x86_64-code.fd",
                    "buildinfo": {"build": "abc1234", "commit": "0" * 40,
                                  "uefi-path": "64", "esp-loader": "9" * 16},
                },
                "cold": {"stopped_on": "PC5-64-DONE", "seconds": 4.5, "returncode": 124},
                "warm": {"stopped_on": "PC5-64-DONE", "seconds": 4.1, "returncode": 124},
                "matrix": ([{"state": "verified"}] * 6
                           + [{"state": "external"}] * 2
                           + [{"state": "not-tested"}] * not_tested),
            },
        }
        path = os.path.join(self.tmp, "ovmf-report.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(report, fh)
        return path

    def test_it_records_the_firmware_boot_and_its_untested_paths(self):
        run = self.run_meta("--ovmf-evidence", self._firmware_report())
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(self.info, encoding="utf-8") as fh:
            build = json.load(fh)["build"]
        entry = next(v for v in build["verification"]["checks"]
                     if v["name"] == "firmware_boot")
        self.assertEqual(entry["failures"], 0)
        self.assertEqual(entry["not_tested"], 1)
        self.assertEqual(entry["not_tested_names"], ["loader refuses a corrupted header"])
        self.assertEqual(entry["matrix"], {"rows": 9, "verified": 6, "external": 2,
                                           "not-tested": 1})
        self.assertEqual(entry["profile"], {"key": "x64", "kernel": "KERNEL64.BIN"})
        self.assertEqual(entry["boots"]["cold"]["stopped_on"], "PC5-64-DONE")
        # The identity the release record is supposed to carry: which image, named by
        # what commit, booting on which firmware.
        self.assertEqual(entry["artifact"]["iso_sha256"], self.sha)
        self.assertEqual(entry["artifact"]["buildinfo"]["commit"], "0" * 40)
        self.assertEqual(entry["environment"]["qemu_version"],
                         "QEMU emulator version 11.0.2")
        self.assertEqual(build["verification"]["verdict"], "PASS")

    def test_it_refuses_a_firmware_report_about_a_different_image(self):
        """A stale gate report is not evidence about this artifact.

        `make ovmf-test` and `make iso` are separate steps, so this is the ordinary
        way to end up publishing someone else's boot: the report left in `build/`
        from the previous image.  Refusing is the only honest option.
        """
        run = self.run_meta("--ovmf-evidence", self._firmware_report(iso_sha="f" * 64))
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("describes a different artifact", run.stderr)
        self.assertIn("Re-run `make ovmf-test`", run.stderr)

    def test_a_failing_firmware_gate_fails_the_record(self):
        run = self.run_meta("--ovmf-evidence",
                            self._firmware_report(passed=False, failures=2))
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("FAILED firmware_boot", run.stderr)

    def test_the_recorded_architecture_follows_the_uefi_path(self):
        """A 64-bit release must not publish an i386 record.

        The field used to be hardcoded, so `make PC5_UEFI=64 release-assets`
        described the other boot path -- and a reader sorting releases by
        architecture filed them wrongly.
        """
        run = self.run_meta("--ovmf-evidence", self._firmware_report(),
                            "--uefi-path", "64")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(self.info, encoding="utf-8") as fh:
            build = json.load(fh)["build"]
        self.assertEqual(build["architecture"]["uefi_path"], "64")
        self.assertIn("x86_64", build["architecture"]["kernel"])
        # The architecture field and the boot record have to agree, or the release
        # says one thing about the image and quotes evidence about another.
        entry = next(v for v in build["verification"]["checks"]
                     if v["name"] == "firmware_boot")
        self.assertEqual(entry["artifact"]["buildinfo"]["uefi-path"],
                         build["architecture"]["uefi_path"])

    def test_the_default_record_still_describes_the_32bit_path(self):
        run = self.run_meta()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(self.info, encoding="utf-8") as fh:
            build = json.load(fh)["build"]
        self.assertEqual(build["architecture"]["uefi_path"], "32")
        self.assertIn("i386", build["architecture"]["kernel"])
        self.assertNotIn("firmware_boot",
                        [v["name"] for v in build["verification"]["checks"]])


class WorkflowTests(unittest.TestCase):
    """Static checks on the CI pipeline; no network, no PyYAML."""

    PATH = os.path.join(ROOT, ".github", "workflows", "build.yml")
    FALLBACK = os.path.join(ROOT, "ci", "build.yml")

    def setUp(self):
        path = self.PATH if os.path.exists(self.PATH) else self.FALLBACK
        if not os.path.exists(path):
            self.skipTest("no workflow")
        with open(path, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_actions_are_pinned_to_commit_shas(self):
        import re

        uses = re.findall(r"uses:\s*([^\s#]+)", self.text)
        self.assertTrue(uses, "workflow uses no actions")
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", f"action not pinned: {ref}")

    def test_never_uses_pull_request_target(self):
        self.assertNotIn("pull_request_target", self.text)

    def test_only_the_release_and_evidence_jobs_can_write(self):
        """Least privilege, per job, with the list of writers closed by name.

        Two jobs in this workflow may write to the repository, each for a reason stated in the file: `release`
        publishes assets on a tag, and `file-guest-evidence` commits the text evidence a `real-guest` run
        produced — the answer to a reader whose network cannot reach an artifact host. The top level stays
        `contents: read`, so a fork's pull-request run gets a read-only token by default and the two writers ask
        for write *for themselves*, which is the shape that keeps the request auditable.

        The check is positional rather than textual: the original version counted `contents:` lines and then
        re-searched the file for the *string* `contents: write`, which found the first writer for both grants. Two
        identical strings have one first occurrence, so the assertion that "the write comes after `release:`"
        silently described whichever job was written second. Positions of the lines, mapped back to the job that
        contains them, cannot drift that way.
        """
        lines = self.text.splitlines()
        grants = [(index, line.strip()) for index, line in enumerate(lines)
                  if line.strip().startswith("contents:")]
        # The value of each grant, with a trailing `#` comment stripped: the release job's own line carries a
        # sentence about publishing, and comparing whole lines would make this case depend on prose.
        values = [text.split("#")[0].strip() for _, text in grants]
        self.assertEqual(values, ["contents: read", "contents: write", "contents: write"], grants)

        def job_at(index: int):
            """The job a line belongs to, by the two-space key above it -- or None, for a workflow-level line.

            Started one line *before* the grant, because a `contents: read` line is itself indented two spaces and
            would otherwise be read as the key that owns it. A key match therefore requires the line to be nothing
            but `name:`, which is the shape of a job key and not of a grant.
            """
            if index < lines.index("jobs:"):
                # Everything before the `jobs:` key is workflow-level, and the two-space indentation there means
                # something else (`on:`'s triggers, `concurrency:`'s keys). Reading `workflow_dispatch:` as a job
                # name is what a purely textual backward search does, so the boundary is stated instead.
                return None
            for scan in range(index - 1, -1, -1):
                found = re.match(r"^  ([A-Za-z][\w-]*):\s*$", lines[scan])
                if found:
                    return found.group(1)
            return None

        writers = [job_at(index) for (index, _), text in zip(grants, values) if text == "contents: write"]
        self.assertEqual(sorted(writers), ["file-guest-evidence", "release"], writers)
        self.assertIsNone(job_at(grants[0][0]),
                          "the first grant is the workflow's own, above `jobs:` -- the search stops at that line "
                          "rather than finding `workflow_dispatch:` in the trigger block and reading it as a job")
        self.assertEqual(values.count("contents: read"), 1,
                         "one read-only default, and every writer asks for itself")
        filing = self.text[self.text.index("  file-guest-evidence:"):self.text.index("  release:")]
        for required in ("if: github.event_name == 'push' && !cancelled()",
                         "tools/progress_record.py guard",
                         "evidence_bundle.py verify",
                         "continue-on-error: true"):
            self.assertIn(required, filing, f"an evidence writer without `{required}` could write unverified "
                                            "bytes, or write on an event whose branch it does not own")
        self.assertNotIn("force", filing, "no automated writer in this repository may force")
        self.assertIn("SAFE_CHECKOUT_TOKEN: ${{ github.token }}", filing,
                      "the evidence writer needs an explicit token for its push, but checkout must remain "
                      "filtered and must not use actions/checkout's full materialisation")
        self.assertIn('bash "$bootstrap"', filing,
                      "the evidence writer must bootstrap the fail-closed sparse partial checkout by exact SHA")
        self.assertIn("tools/safe_checkout.sh", filing,
                      "the evidence writer must fetch only the safe checkout policy script before sparse checkout")

    def test_release_is_restricted_to_tags(self):
        self.assertIn("startsWith(github.ref, 'refs/tags/')", self.text)

    def test_publishes_the_three_assets_idempotently(self):
        for asset in ("pc5.iso", "pc5.iso.sha256", "build-info.json"):
            self.assertIn(asset, self.text)
        # the publishing logic lives in tools/publish_release.sh so it can be
        # tested without network access
        self.assertIn("tools/publish_release.sh", self.text)
        script = open(os.path.join(ROOT, "tools", "publish_release.sh"), encoding="utf-8").read()
        self.assertIn("--clobber", script)
        self.assertIn("gh release view", script)  # update instead of duplicate

    def test_checksums_are_verified_before_publishing(self):
        self.assertIn("sha256sum -c pc5.iso.sha256", self.text)

    def test_no_secrets_are_referenced(self):
        self.assertNotIn("secrets.", self.text)

    def test_reproducibility_is_enforced(self):
        self.assertIn("the two builds differ", self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
