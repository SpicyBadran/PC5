#!/usr/bin/env python3
"""EXP-BG: the guest image builder, tested at the boundary where its first hosted run died.

`tools/guest_image.py` is the thing that decides whether a kernel and an initramfs exist and are what the
record says they are, so its refusals matter more than its successes: a builder that builds the wrong image is
worse than one that refuses to build. The cases below are the ones the first `real-guest` run taught —
job `141610878696` provisioned a kernel, passed the job's own `ls /boot/vmlinuz-*` check, and died inside
`shutil.copyfile` because Ubuntu runners keep `/boot/vmlinuz-*` at mode 0600 root. `Path.is_file()` answers
*yes* about a file the caller cannot open, and a tool that reports "no kernel" for a kernel it cannot read
sends the reader to the wrong step.

Run: python3 -m unittest tests.test_guest_image
"""

from __future__ import annotations

import gzip
import hashlib
import shutil
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The tool is a module under `tools/`, and this file imports it directly for `read_lines` and the cpio helpers,
# so the path is stated here rather than inherited from whichever directory the runner happened to be in.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
TOOL = ROOT / "tools" / "guest_image.py"


def run_tool(*argv: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *argv], capture_output=True, text=True,
                          cwd=str(cwd or ROOT), env={**os.environ, **(env or {})})


def kernel_bytes(tag: str = "6.8.0-1003-generic", *, setup_sects: int = 31, ver_offset: int = 0x3800,
                 pointer: int | None = None, signature: bool = True, xloadflags: int = 0x003b,
                 protocol: int = 0x020f) -> bytes:
    """A file in the shape `Documentation/arch/x86/boot.rst` documents, for a reader that has to follow it.

    It is not a kernel and boots nothing, which is the point — the builder's job is packaging and identity, and a
    test of it must not depend on a real kernel being present, because the absence of one is the state this
    repository's sandbox is actually in. What the fixture *does* have to get right is the layout, because a
    fixture that encodes the same invention as the reader certifies nothing at all: the numbers here are the ones
    run `46495407219` measured in Alpine's `vmlinuz-virt` (`setup_sects` 31, protocol 0x020f, pointer 0x3800, so
    the string at 0x3a00 — far outside any fixed window), and 0x236 is filled with `xloadflags`, the field that
    actually lives there, so a reader that still went looking for a pointer at 0x236 would read 0x003b and name
    the wrong bytes.
    """
    setup_end = 0x200 + setup_sects * 512
    body = bytearray(b"\x00" * max(0x4000, setup_end + 0x100))
    body[0x1f1] = setup_sects
    if signature:
        body[0x202:0x206] = b"HdrS"
        body[0x206:0x208] = protocol.to_bytes(2, "little")
        body[0x236:0x238] = xloadflags.to_bytes(2, "little")
    version = tag.encode() + b"\x00"
    start = 0x200 + ver_offset
    body[start:start + len(version)] = version
    body[0x20e:0x210] = (ver_offset if pointer is None else pointer).to_bytes(2, "little")
    return bytes(body)


def kernel_bytes_legacy_window(tag: str = "5.15.0-25-generic") -> bytes:
    """The shape the tool used to assume: version text inside the header window, no signature, no pointer.

    Named by the fallback scan and labelled as such, which is the whole argument for keeping two sources — a file
    that reads as a version under the weak rule must not silently claim the strong rule's label, and must not stop
    being named either.
    """
    body = bytearray(b"\x00" * 0x400)
    version = tag.encode() + b"\x00"
    body[0x236:0x236 + len(version)] = version
    return bytes(body)


class GuestImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "guest"

    def write_kernel(self, name: str = "vmlinuz-6.8.0-test") -> Path:
        path = self.root / name
        path.write_bytes(kernel_bytes())
        return path

    # ------------------------------------------------------------------ the three answers about a kernel
    def test_a_kernel_that_cannot_be_read_is_not_reported_as_absent(self) -> None:
        kernel = self.write_kernel()
        os.chmod(kernel, 0o000)
        try:
            result = run_tool("--out", str(self.out), "--kernel", str(kernel))
        finally:
            os.chmod(kernel, 0o644)
        self.assertEqual(4, result.returncode, result.stdout + result.stderr)
        self.assertIn("cannot read it", result.stderr)
        self.assertIn("mode 000", result.stderr,
                      "the refusal must carry the mode the file actually had, or the reader has to go look")
        self.assertIn("--kernel", result.stderr, "and the way out, which is a privileged copy, not a chmod")
        self.assertNotIn("Traceback", result.stderr, "a refusal is a message; a traceback is the tool failing")

    def test_a_host_with_no_kernel_at_all_is_not_tested_rather_than_failed(self) -> None:
        empty = self.root / "empty-boot"
        empty.mkdir()
        # The tool globs /boot absolutely, so this case runs the explicit-absent path instead: a named file
        # that does not exist is the same answer for the same reason, and it is the path a caller can hit.
        result = run_tool("--out", str(self.out), "--kernel", str(empty / "vmlinuz-nothing"))
        self.assertEqual(3, result.returncode, result.stdout + result.stderr)
        self.assertIn("no guest kernel available", result.stderr + result.stdout)
        self.assertFalse(self.out.exists(),
                         "a refusal must not leave an output directory for `--check` to mistake for a build")

    def test_a_build_end_to_end_records_the_bytes_it_actually_wrapped(self) -> None:
        kernel = self.write_kernel()
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))

        self.assertEqual(hashlib.sha256((self.out / "guest-kernel").read_bytes()).hexdigest(),
                         record["kernel"]["sha256"], "the record must describe the copy that is booted")
        self.assertEqual((self.out / "guest-initramfs.cpio.gz").stat().st_size, record["initramfs"]["bytes"])
        self.assertEqual("6.8.0-1003-generic", record["kernel"]["version"],
                         "the version is read by following the header's own pointer, and the fixture hides the "
                         "string at 0x3a00, sixty-eight sectors' worth past the window a scan could reach, so a pass here proves the "
                         "reader went to the bytes `uname` could never describe and not to a lucky offset. "
                         "Equality, not "
                         "containment, is the assertion: the field is NUL-terminated, and a reader that "
                         "swallowed the padding recorded a string the guest's serial log can never contain")
        self.assertNotIn("\x00", record["kernel"]["version"])
        self.assertEqual("bzImage-header@0x20e", record["kernel"]["version_source"],
                         "and the record says where the number came from, because the fallback is weaker")
        self.assertNotIn(str(self.root), json.dumps(record["qemu"]["append"]),
                         "the nonce is compiled into the payload and must not also ride in on the command"
                         " line, where it would have a second possible source")
        names = [entry["name"] for entry in record["initramfs"]["entries"]]
        for required in ("init", "dev/ttyS0", "dev/console", "proc"):
            self.assertIn(required, names,
                          f"{required} missing: /proc has to exist as a directory or the payload's mount of"
                          " it fails, which is the difference between a guest that prints a boot id and one"
                          " that prints `missing`")
        self.assertTrue(record["not_claimed"], "and the record says what the image is not")

    def test_a_kernel_whose_header_lacks_the_field_falls_back_to_a_named_source(self) -> None:
        """A distribution kernel built without the version in its boot protocol header is not a build failure.

        It is the case the attribution criterion would have died on: the placeholder string is not in the
        guest's serial output, so a boot that happened would be called unattributable. Deriving the version
        from the file name is weaker evidence, so the record labels it `filename` and names the file, and a
        name that carries no version at all records `none` rather than inventing one.
        """
        plain = self.root / "vmlinuz-7.1.4-200-generic"
        plain.write_bytes(b"\x00" * 0x400)
        built = run_tool("--out", str(self.out), "--kernel", str(plain))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("7.1.4-200-generic", record["kernel"]["version"])
        self.assertEqual("filename", record["kernel"]["version_source"])
        self.assertEqual(str(plain), record["kernel"]["version_from"],
                         "the name is read from the file a reviewer can go and look at, not from the copy")

        hopeless = self.root / "guest-kernel-image"
        hopeless.write_bytes(b"\x00" * 0x400)
        second = run_tool("--out", str(self.root / "g2"), "--kernel", str(hopeless))
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        other = json.loads((self.root / "g2" / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("none", other["kernel"]["version_source"],
                         "no header string and no version in the name is reported as `none`, which is a "
                         "fact about the input rather than a guess dressed as one")

    def test_a_version_beyond_the_window_is_named_and_a_wild_pointer_is_not(self) -> None:
        """The two halves of following a pointer: it is trusted inside the section, refused outside it.

        The first case is the Alpine one that stopped run `46491203211`: a kernel built with an extended setup
        section — a signing key, an IMA policy, a sorted extable, any of which pushes the strings out — carries a
        perfectly good version the fixed-window reader never saw, and the only honest fix for that is to read the
        field where the protocol says it is. Refusing to *name* such a kernel is what made this job red when the
        bytes on disk were fine. The second case is the reason a pointer is not simply believed: a header that
        points outside its own setup section is a corrupt or truncated image, and whatever text sat at that offset
        in a 10 MB file would have been recorded as the version of a kernel that never said it.
        """
        extended = self.root / "vmlinuz-extended"
        extended.write_bytes(kernel_bytes("6.6.41-0-virt", setup_sects=31, ver_offset=0x3800))
        found = run_tool("--identify-kernel", "--kernel", str(extended))
        self.assertEqual(0, found.returncode, found.stdout + found.stderr)
        report = json.loads(found.stdout.strip().splitlines()[-1])
        self.assertEqual("6.6.41-0-virt", report["version"],
                          "the string sits 0x3800 bytes into a 31-sector setup section — 0x3a00, sixty-eight times "
                          "past the 0x280 the window scan reached, which is what run `46495407219` measured")
        self.assertEqual("bzImage-header@0x20e", report["identity_source"])
        self.assertEqual("bzImage", report["kind"], "and the signature is what makes it a bzImage, named or not")

        wild = self.root / "vmlinuz-wild-pointer"
        # setup_sects 4 bounds a legal pointer at 0x200*4 = 0x800; 0x7f00 is inside the *file* (10 MB of it,
        # here 16 KB) and outside the section, which is the case the documented bound is written for.
        wild.write_bytes(kernel_bytes("6.6.41-0-virt", setup_sects=4, ver_offset=0x7f00))
        refused = run_tool("--identify-kernel", "--kernel", str(wild))
        self.assertEqual(3, refused.returncode, refused.stdout + refused.stderr)
        denied = json.loads(refused.stdout.strip().splitlines()[-1])
        self.assertIsNone(denied["version"], "a pointer outside its section names nothing, and the text at the "
                                             "other end of it is not the kernel's version")
        self.assertEqual("bzImage", denied["kind"],
                          "and the file is still described correctly while it is refused: `kind` answers what "
                          "this is, `identity_source` answers what could be read from it")

        zeroed = self.root / "vmlinuz-no-pointer"
        # the string is where a real kernel keeps it, at 0x3a00, but the pointer field reads 0. The doc gives
        # that value a meaning — "if set to a nonzero value" — so the reader has to honour the absence instead of
        # going shopping for version-shaped bytes elsewhere in the header, which is how a jump instruction or a
        # segment table entry would end up recorded as a kernel's self-description.
        zeroed.write_bytes(kernel_bytes("6.6.41-0-virt", pointer=0))
        unnamed = run_tool("--identify-kernel", "--kernel", str(zeroed))
        self.assertEqual(3, unnamed.returncode, unnamed.stdout + unnamed.stderr)
        self.assertIsNone(json.loads(unnamed.stdout.strip().splitlines()[-1])["version"],
                          "a zero pointer names nothing, and the file is still described as what it is")

        legacy = self.root / "vmlinuz-legacy-window"
        legacy.write_bytes(kernel_bytes_legacy_window())
        scanned = run_tool("--identify-kernel", "--kernel", str(legacy))
        self.assertEqual(0, scanned.returncode, scanned.stdout + scanned.stderr)
        weak = json.loads(scanned.stdout.strip().splitlines()[-1])
        self.assertEqual("5.15.0-25-generic", weak["version"],
                         "the fallback still names what it always named, so a file named yesterday is not "
                         "unnamed today")
        self.assertEqual("bzImage-header-window-scan@0x200-0x280", weak["identity_source"],
                         "and it says which of the two reads it used, in the same field a reviewer weighs")


    def test_the_header_a_runner_actually_measured_is_named_without_inventing_its_bytes(self) -> None:
        """The regression test for the whole kernel blocker, built only from bytes a hosted job reported.

        The 95 bytes below are the boot-protocol window that run `46495407219` (job `142121201006`) quoted into
        its own refusal — the header of the Alpine `vmlinuz-virt` it fetched, as that job measured it, which is
        the only real-kernel header this repository can consult from a sandbox with no `/boot`, no
        `/usr/lib/modules` and no path to the CDN. The string it points at is *not* reproduced here (nothing in
        this repository has those bytes); the version is placed at the offset the header's own `0x20e` pointer
        claims, and the assertion is about the reader reaching that offset at all. That is the honest shape of
        this case: what was wrong was not knowledge of the string, it was looking at `0x236`, which the
        documentation calls `xloadflags`, and at a window that ends at `0x280` in an image whose setup section
        runs to `0x4000`.
        """
        window = bytes.fromhex(
            "1f010040580a000000ffff000055aaeb6a486472530f02000000000010003800010080000010000000000000000000"
            "000000000051000000000000ffffff7f0000000101153b00ff070000000000000000000000000000c4020000b2a4a400")
        measured = self.root / "vmlinuz-as-the-runner-saw-it"
        with measured.open("wb") as handle:
            handle.truncate(10863616)          # the size the step filed, sparse so nothing is invented in it
            handle.write(b"MZ" + b"\x00" * 14)  # the first 16 bytes the step filed, likewise
            handle.seek(0x1f1)
            handle.write(window)
            handle.seek(0x200 + 0x3800)
            # the exact 48 bytes run `46505574395` reported at its pointer's target, NUL-terminated as a real
            # kernel's field is: the version, a space, and the build host that follows it
            handle.write(b"6.6.134-0-virt (buildozer@build-3-20-x86_64) #1-\x00")
        self.assertEqual(window[0x202 - 0x1f1:0x206 - 0x1f1], b"HdrS", "the fixture's own anchor: HdrS at 0x202")
        self.assertEqual(int.from_bytes(window[0x236 - 0x1f1:0x238 - 0x1f1], "little"), 0x003b,
                         "and the field at 0x236 is 0x003b, which a reader mistaking it for a pointer would "
                         "follow into the header itself")
        result = run_tool("--identify-kernel", "--kernel", str(measured))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual("6.6.134-0-virt", report["version"],
                         "named by following the documented pointer and recording its leading token, which is "
                         "all of the version and none of the build host")
        self.assertEqual("bzImage-header@0x20e", report["identity_source"],
                         "and the record says which read produced it")
        self.assertEqual("bzImage", report["kind"])
        self.assertEqual(10863616, report["bytes"])

    def test_a_refusal_says_whether_the_resource_or_the_reader_arrived_empty(self) -> None:
        """The one diagnostic that decides where the next fix belongs, and it has to come from the builder.

        Two failures look identical from the workflow: a download whose body never arrived, and a file that arrived
        complete and is rejected by a reader whose pattern or offset is wrong. The first is fixed by pinning the
        resource, the second by fixing `tools/guest_image.py`, and a refusal that does not distinguish them sends the
        next cycle to the wrong file. So the distinction is computed where the layout is known — in the tool, in the
        same JSON line the step quotes — and this case pins it on three fixtures that differ only in what the header's
        pointer aims at: text, nothing, and something that is not a version.
        """
        window = bytes.fromhex(
            "1f010040580a000000ffff000055aaeb6a486472530f02000000000010003800010080000010000000000000000000"
            "000000000051000000000000ffffff7f0000000101153b00ff070000000000000000000000000000c4020000b2a4a400")

        def measured_file(name: str, *, at_target: bytes | None = None, elsewhere: bytes | None = None) -> Path:
            path = self.root / name
            with path.open("wb") as handle:
                handle.truncate(10863616)
                handle.write(b"MZ" + b"\x00" * 14)
                handle.seek(0x1f1)
                handle.write(window)
                if at_target is not None:
                    handle.seek(0x200 + 0x3800)
                    handle.write(at_target)
                if elsewhere is not None:
                    handle.seek(0x3000)
                    handle.write(elsewhere)
            return path

        named = run_tool("--identify-kernel", "--kernel",
                         str(measured_file("populated", at_target=b"6.6.41-0-virt\x00")))
        self.assertEqual(0, named.returncode, named.stdout + named.stderr)
        good = json.loads(named.stdout.strip().splitlines()[-1])
        self.assertEqual("6.6.41-0-virt", good["version"])
        self.assertEqual(14848, good["diagnostic"]["pointer_target"],
                         "and the line reports where it looked, not merely that it looked")

        hollow = run_tool("--identify-kernel", "--kernel", str(measured_file("hollow")))
        self.assertEqual(3, hollow.returncode, hollow.stdout + hollow.stderr)
        empty = json.loads(hollow.stdout.strip().splitlines()[-1])
        self.assertEqual(0, len(bytes.fromhex(empty["diagnostic"]["target_bytes"]).split(b"\x00", 1)[0]),
                         "the pointer's target is empty, which is what a resource that never arrived looks like")
        # 29 non-zero bytes in a 15,872-byte setup section is the header's own fields and nothing else: no body.
        self.assertLess(empty["diagnostic"]["nonzero_in_setup_section"], 64,
                        "and the section as a whole is empty, so the refusal can say the resource is at fault")
        self.assertIn("points into an empty body", hollow.stderr,
                      "the sentence a reader of the CI log needs, in the refusal itself")

        populated = run_tool("--identify-kernel", "--kernel",
                             str(measured_file("not-a-version", elsewhere=b"\xff" * 512)))
        self.assertEqual(3, populated.returncode, populated.stdout + populated.stderr)
        body = json.loads(populated.stdout.strip().splitlines()[-1])
        self.assertGreater(body["diagnostic"]["nonzero_in_setup_section"], 400,
                           "the file has a body, so a refusal here is the reader's problem and the record says so")
        self.assertIn("populated body our pattern rejected", populated.stderr)

    def test_a_distributions_full_banner_records_the_number_and_nothing_else(self) -> None:
        """What the version field actually contains on a real build, and why the recorded value has to be the token.

        Run `46505574395` read the bytes at the pointer Alpine's header names and reported them:
        `6.6.134-0-virt (buildozer@build-3-20-x86_64) #1-` — the documented "human-readable kernel version number
        string", which on a distribution build carries who built it and how. A reader that requires the whole field to
        be a version rejects that and files `none`, which is how this job lost its attempts to a kernel that was on
        disk and legible. A reader that recorded the *whole* field would be worse: E2's attribution criterion asks
        whether the recorded version appears in the guest's serial output, and a string carrying a truncated piece of
        somebody's build host never appears anywhere. So the rule is the leading token, and this case pins both
        directions of it — the recorded value equals the token, and the token is inside the banner a guest prints.
        """
        banner = b"6.6.134-0-virt (buildozer@build-3-20-x86_64) #1- SMP PREEMPT_DYNAMIC\x00"
        window = bytes.fromhex(
            "1f010040580a000000ffff000055aaeb6a486472530f02000000000010003800010080000010000000000000000000"
            "000000000051000000000000ffffff7f0000000101153b00ff070000000000000000000000000000c4020000b2a4a400")
        kernel = self.root / "vmlinuz-real-banner"
        with kernel.open("wb") as handle:
            handle.truncate(0x5000)
            handle.seek(0x1f1)
            handle.write(window)
            handle.seek(0x200 + 0x3800)
            handle.write(banner)
        result = run_tool("--identify-kernel", "--kernel", str(kernel))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual("6.6.134-0-virt", report["version"],
                         "the number, not the number with a build host glued to it")
        self.assertNotIn(" ", report["version"], "and no trailing fragment of the banner rides into the record")
        self.assertEqual("bzImage-header@0x20e", report["identity_source"])
        guest_would_print = ("Linux version 6.6.134-0-virt (buildozer@build-3-20-x86_64) #1- SMP PREEMPT_DYNAMIC "
                             "(alpine 6.6.134-r0)")
        self.assertIn(report["version"], guest_would_print,
                      "the attribution criterion compares this value against the guest's own serial line, so the "
                      "recorded token has to be inside it — which is what a shorter value passes and a longer one "
                      "fails")
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(record["kernel"]["version"], report["version"],
                         "and a build records the same token the step read, so nothing is renamed between them")
        self.assertEqual(record["kernel"]["version_source"], report["identity_source"])

    def test_identify_kernel_names_the_same_file_the_builder_names(self) -> None:
        """`--identify-kernel` exists so a CI step can ask *this tool* whether a file is a kernel, and run
        `46483729943` is the price of the alternative: the Windows guest job tested three bytes at 0x202 against
        the literal `HDR`, the boot protocol writes `HdrS` there, and a valid downloaded kernel was refused by a
        check the builder does not make. The mode must therefore report exactly what `build` would record -- which
        is only worth asserting because the digest and size come out of the file's own bytes and are recomputed
        here independently, rather than being quoted from the tool.
        """
        kernel = self.write_kernel()
        data = kernel_bytes()
        result = run_tool("--identify-kernel", "--kernel", str(kernel))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual("6.8.0-1003-generic", report["version"])
        self.assertEqual("bzImage-header@0x20e", report["identity_source"])
        self.assertEqual("bzImage", report["kind"])
        self.assertEqual(len(data), report["bytes"], "the size a reader can stat, not a size someone typed")
        self.assertEqual(hashlib.sha256(data).hexdigest(), report["sha256"],
                         "and the digest of these bytes, so a caller can tie the sentence to a file")
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        for field in ("version", "sha256"):
            self.assertEqual(record["kernel"][field], report[field],
                              f"the two readers must not disagree about {field}: a step that refused what the "
                              "builder would have filed is how this job lost a kernel it had already fetched")
        self.assertEqual(record["kernel"]["version_source"], report["identity_source"])

    def test_identify_kernel_refuses_only_where_a_build_would_record_nothing(self) -> None:
        """Three states, and the mode has to tell them apart, because the step's refusal is the only message a
        reviewer can read: no file at all is a usage error, a file present and unreadable is the fourth exit, and
        a file readable and unnameable is NOT TESTED -- the same answer `build` gives by recording `none` as the
        source, reached here without compiling a payload to find out.
        """
        missing = run_tool("--identify-kernel", "--kernel", str(self.root / "nope" / "vmlinuz-absent"))
        self.assertEqual(2, missing.returncode, missing.stdout + missing.stderr)
        self.assertIn("does not exist", missing.stderr)

        hopeless = self.root / "guest-kernel-image"
        hopeless.write_bytes(b"\x00" * 0x400)
        refused = run_tool("--identify-kernel", "--kernel", str(hopeless))
        self.assertEqual(3, refused.returncode, refused.stdout + refused.stderr)
        report = json.loads(refused.stdout.strip().splitlines()[-1])
        self.assertIsNone(report["version"], "a refusal says nothing was learned, not that something was learned")
        self.assertEqual("none", report["identity_source"])
        self.assertEqual(hashlib.sha256(hopeless.read_bytes()).hexdigest(), report["sha256"],
                         "and the file is still identified by digest, because the reader has to be able to "
                         "prove which bytes the refusal was about")
        self.assertIn("boot protocol header", refused.stderr)

        unreadable = self.write_kernel("vmlinuz-locked")
        os.chmod(unreadable, 0o000)
        try:
            locked = run_tool("--identify-kernel", "--kernel", str(unreadable))
        finally:
            os.chmod(unreadable, 0o644)
        self.assertEqual(4, locked.returncode, locked.stdout + locked.stderr)
        self.assertIn("could not be read", locked.stderr,
                      "present-and-unreadable is the distinction `find_kernel` already draws, and a mode that "
                      "flattened it would send a reader to install a kernel they already have")
        self.assertNotIn("Traceback", locked.stderr, "a refusal is a message; a traceback is the tool failing")

    def test_a_flavour_kernel_name_is_named_by_the_module_tree_holding_the_same_bytes(self) -> None:
        """The case neither the header nor the file name answers, and the hosted job kept running into it.

        GitHub's Ubuntu runners carry the distribution kernel as `/boot/vmlinuz-aws`: the flavour is the whole
        name, and the hosted header was a kernel whose version this tool's window scan could not reach at all (the
        real one has an `HdrS` header with the string past 0x280, which is the case §90 of `docs/TEST_RESULTS.md`
        records, and whose fixture stands in for the *unreadable* half of it here). The
        build before this one therefore recorded the placeholder, and run `46363632540` failed its attribution
        criterion on a boot that had happened. What the package manager leaves behind answers it:
        `modules/<version>/vmlinuz` is the copy the installer filed, so a byte-identical digest names the
        build without any name being trusted.

        Ambiguity is the other half of the case. Two module directories holding the same bytes is a tree that
        cannot say which build this is, and the answer has to be "none" — not the version that sorts first.
        """
        blob = b"\x00" * 0x400  # no version field, exactly as on the runner
        staged = self.root / "kernel-src"  # the name the CI job used to stage the copy under
        staged.write_bytes(blob)
        modules = self.root / "modules"
        (modules / "7.0.0-1018-aws" / "kernel").mkdir(parents=True)
        (modules / "7.0.0-1018-aws" / "vmlinuz").write_bytes(blob)

        built = run_tool("--out", str(self.out), "--kernel", str(staged),
                         env={"PC5_GUEST_MODULES": str(modules)})
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("7.0.0-1018-aws", record["kernel"]["version"])
        self.assertEqual("module-directory-digest", record["kernel"]["version_source"],
                         "the digest is a different claim from the version field, so it gets its own source "
                         "name rather than being recorded as if the kernel had said it")

        (modules / "7.0.0-999-generic").mkdir()
        (modules / "7.0.0-999-generic" / "vmlinuz").write_bytes(blob)
        second = run_tool("--out", str(self.root / "g3"), "--kernel", str(staged),
                          env={"PC5_GUEST_MODULES": str(modules)})
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        other = json.loads((self.root / "g3" / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("none", other["kernel"]["version_source"],
                         "two matching module directories is an ambiguity, and resolving it by whichever name "
                         "sorts first would be a guess with a digest's appearance of authority")

    def test_check_notices_a_kernel_that_changed_after_the_record_was_written(self) -> None:
        kernel = self.write_kernel()
        self.assertEqual(0, run_tool("--out", str(self.out), "--kernel", str(kernel)).returncode)
        self.assertEqual(0, run_tool("--out", str(self.out), "--check").returncode,
                         "a fresh build must verify against its own record before anything is blamed on drift")
        before = (self.out / "guest-kernel").stat().st_size
        (self.out / "guest-kernel").write_bytes((self.out / "guest-kernel").read_bytes() + b"appended")
        drift = run_tool("--out", str(self.out), "--check")
        self.assertNotEqual(0, drift.returncode)
        printed = drift.stderr + drift.stdout
        # named by field and by both numbers, not by a generic "mismatch": a reader of the CI log has to be
        # able to tell which of the two measurements moved without re-running anything. Both numbers are
        # measured here rather than typed, because the fixture's size is a property of the boot-protocol layout
        # and not of this assertion — pinning a literal made this case fail for a change in the other direction,
        # when a longer fixture is exactly what the pointer read needs to be exercised at all.
        self.assertIn(f"kernel.bytes: record says {before}, file is {before + len(b'appended')}", printed, printed)
        self.assertIn("kernel.sha256: the file no longer matches its record", printed, printed)


    def test_builder_refuses_a_nonce_the_runtime_cannot_bind_to_a_launch(self) -> None:
        kernel = self.write_kernel()
        invalid = run_tool("--out", str(self.out), "--kernel", str(kernel), "--nonce", "not-a-nonce")

        self.assertEqual(2, invalid.returncode, invalid.stdout + invalid.stderr)
        self.assertIn("exactly 16 hexadecimal characters", invalid.stderr)
        self.assertFalse((self.out / "guest-evidence.json").exists(),
                         "a refused nonce must not leave an apparently runnable record")

        uppercase_out = self.root / "uppercase-nonce"
        uppercase = run_tool("--out", str(uppercase_out), "--kernel", str(kernel),
                             "--nonce", "ABCDEF0123456789")
        self.assertEqual(0, uppercase.returncode, uppercase.stdout + uppercase.stderr)
        record = json.loads((uppercase_out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("abcdef0123456789", record["marker"]["nonce"],
                         "the decider's lowercase nonce grammar must agree with a supplied uppercase hex value")
        self.assertIn(b"abcdef0123456789", (uppercase_out / "init").read_bytes(),
                      "normalize the nonce before compiling it into the payload as well as recording it")

    def test_print_env_passes_a_digest_through_untouched_and_paths_as_absolute(self) -> None:
        """The first version absolutized *every* value, which quietly rewrote the nonce and the sha256 into
        nonexistent filenames. A builder whose environment printer corrupts the identifiers it is printing is
        a builder whose CI step cannot be attributed to an image, so both halves are asserted here.
        """
        kernel = self.write_kernel()
        self.assertEqual(0, run_tool("--out", str(self.out), "--kernel", str(kernel)).returncode)
        printed = run_tool("--out", str(self.out), "--print-env")
        self.assertEqual(0, printed.returncode, printed.stdout + printed.stderr)
        values = dict(re.findall(r"^export (PC5_\w+)='([^']*)'$", printed.stdout, re.M))
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))

        self.assertEqual(record["kernel"]["sha256"], values["PC5_GUEST_SHA256"])
        self.assertEqual(str(record["kernel"]["bytes"]), values["PC5_GUEST_KERNEL_BYTES"])
        self.assertEqual(record["marker"]["nonce"], values["PC5_GUEST_NONCE"])
        self.assertEqual(str(record["initramfs"]["bytes"]), values["PC5_GUEST_INITRD_BYTES"])
        self.assertEqual(record["initramfs"]["sha256"], values["PC5_GUEST_INITRD_SHA256"])
        self.assertEqual(record["qemu"]["append"], values["PC5_GUEST_APPEND"])
        self.assertEqual(record["qemu"]["machine"], values["PC5_GUEST_MACHINE"])
        self.assertEqual(record["qemu"]["accel"], values["PC5_GUEST_ACCEL"])
        self.assertEqual(record["qemu"]["cpu"], values["PC5_GUEST_CPU_MODEL"])
        for key in ("PC5_GUEST_KERNEL", "PC5_GUEST_INITRD", "PC5_GUEST_SERIAL", "PC5_GUEST_BACKEND_LOG"):
            self.assertTrue(values[key].startswith("/"), f"{key} must be absolute: `dotnet test` runs from"
                                                         " the test project's output directory, not the root")
        self.assertEqual("1", values["PC5_REAL_GUEST"], "and the gate the tests require is set here, by the"
                                                         " same tool that names the image they will boot")

    def test_the_tools_self_test_exercises_the_format_it_writes(self) -> None:
        """`--self-test` is what caught the reader bug and the missing newline, so it has to keep running on a
        host with no kernel — that is its whole purpose — and it has to fail loudly if either check stops.
        """
        result = run_tool("--self-test")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("self-test OK", result.stdout)
        self.assertIn("nonce-in-binary=yes", result.stdout)

    def test_the_compiled_payload_carries_the_nonce_and_three_separate_lines(self) -> None:
        """The payload format is checked natively, without pretending the host is the selected guest CPU.

        This host-side execution verifies the compiled nonce, the independent running notice, the CPUID report's
        fixed-width syntax, and the completion line's position/newline. Its register values are a host observation
        because the binary is being run outside QEMU; only a serial capture from the VM is a guest CPUID result.
        """
        kernel = self.write_kernel()
        self.assertEqual(0, run_tool("--out", str(self.out), "--kernel", str(kernel)).returncode)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        nonce = record["marker"]["nonce"]
        init = Path(record["initramfs"]["path"]).parent / "init"
        if not init.is_file():
            init = next(self.out.glob("init"))
        binary = init.read_bytes()
        self.assertIn(nonce.encode(), binary, "the nonce is compiled in; if it is not, the marker proves"
                                             " nothing about this image")
        self.assertLess(len(binary), 8 * 1024 * 1024, "a static init should be small; megabytes of it would"
                                                     " mean something other than the payload got packed in")

        gcc = os.environ.get("CC", "gcc")
        compiled = subprocess.run([gcc, "-O2", "-static", f'-DPC5_GUEST_NONCE="{nonce}"', "-o",
                                   str(self.root / "probe"), str(ROOT / "tools" / "guest_init.c")],
                                  capture_output=True, text=True)
        if compiled.returncode != 0:  # pragma: no cover - recorded, not silently skipped
            self.skipTest(f"no usable C compiler here: {compiled.stderr[:200]}")
        # A bounded read, not `readline()` twice: the payload prefers `/dev/ttyS0`, and on a host where that
        # device exists and accepts the write, stdout would never arrive and the gate would hang rather than
        # fail. `tools/guest_image.py` already owns the read-with-a-deadline-and-kill helper for exactly this.
        import guest_image

        lines = guest_image.read_lines(str(self.root / "probe"), 3, timeout=8.0)
        first = lines[0] + "\n" if len(lines) > 0 else ""
        cpuid_line = lines[1] if len(lines) > 1 else ""
        completion_line = lines[2] if len(lines) > 2 else ""
        self.assertEqual("PC5-GUEST-INIT-RUNNING\n", first,
                         "the notice must be its own line — the off-by-one that merged the two was the defect"
                         " that would have hidden a correct marker in a real guest's log — and it must be"
                         " spelled *independently* of the marker, because a notice that contains"
                         " `PC5-GUEST-BOOT-COMPLETE` satisfies the backend's containment match and completes the"
                         " boot before the completion line exists (run `141641674685`)")
        self.assertNotIn("PC5-GUEST-BOOT-COMPLETE", first,
                         "the first line the payload prints may not contain the completion marker")
        register = r"[0-9a-f]{8}"
        cpuid_match = re.fullmatch(
            r"PC5-GUEST-CPUID nonce=" + re.escape(nonce)
            + r" bootid=(\S+) vendor=[A-Za-z0-9_]{12} max_basic=" + register
            + r" leaf1_eax=" + register + r" leaf1_ecx=" + register + r" leaf1_edx=" + register
            + r" leaf7_eax=" + register + r" leaf7_ebx=" + register + r" leaf7_ecx=" + register
            + r" leaf7_edx=" + register + r" max_extended=" + register
            + r" ext1_eax=" + register + r" ext1_ecx=" + register + r" ext1_edx=" + register,
            cpuid_line)
        self.assertIsNotNone(cpuid_match,
                             f"the CPUID report must carry the image nonce, boot id, vendor and fixed-width raw "
                             f"registers in protocol order: {cpuid_line!r}")
        completion_match = re.fullmatch(
            re.escape("PC5-GUEST-BOOT-COMPLETE nonce=" + nonce + " bootid=") + r"(\S+)", completion_line)
        self.assertIsNotNone(completion_match, completion_line)
        self.assertEqual(cpuid_match.group(1), completion_match.group(1),
                         "the CPUID observation and completion event must name the same kernel boot id")
        self.assertEqual(3, len(lines), "the payload must print its notice, CPUID report and completion line, "
                                        "then stay alive so init does not panic the guest")

    # ------------------------------------------------------------------ the format, pinned from outside
    def test_the_archive_is_read_by_an_implementation_this_file_did_not_write(self) -> None:
        """The gate that the first three hosted runs needed and this repository did not have.

        `cpio_newc` and `read_cpio_newc` were written together, and a header that leaves one of newc's thirteen
        fields out (here, `rdevminor`) round-trips perfectly through a reader that omits the same one: the
        archive parses, the record matches, the self-test passes, and the *kernel* answers
        `VFS: Unable to mount root fs on unknown-block(0,0)` because it never unpacked anything. Three hosted
        runs died that way before the byte layout was checked against a reader with no shared author. BusyBox is
        that reader when the host has it; the byte arithmetic below is the same claim on a host that does not, so
        the case never becomes a skip.
        """
        kernel = self.write_kernel()
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        raw = gzip.decompress((self.out / "guest-initramfs.cpio.gz").read_bytes())

        # The spec's own field list, spelled out here so the constant cannot be re-derived from the writer.
        fields = ["ino", "mode", "uid", "gid", "nlink", "mtime", "filesize",
                  "devmajor", "devminor", "rdevmajor", "rdevminor", "namesize", "check"]
        self.assertEqual(13, len(fields), "newc has thirteen fields; a writer that counts twelve is the defect")
        header = 6 + 8 * len(fields)
        self.assertEqual(110, header, "the magic is 6 bytes and every field is 8 hexadecimal digits")

        seen, offset = [], 0
        while offset + header <= len(raw):
            self.assertEqual(b"070701", raw[offset:offset + 6],
                             f"bad newc magic at byte {offset}: the previous member's padding is wrong")
            values = {name: int(raw[offset + 6 + i * 8: offset + 14 + i * 8], 16) for i, name in enumerate(fields)}
            name = raw[offset + header: offset + header + values["namesize"] - 1].decode("ascii")
            seen.append((name, values["mode"], values["filesize"], values["rdevmajor"], values["rdevminor"]))
            after_name = offset + header + values["namesize"]
            offset = after_name + (-after_name % 4) + values["filesize"]
            offset += (-offset % 4)
            if name == "TRAILER!!!":
                break

        names = [entry[0] for entry in seen]
        self.assertIn("init", names, f"the payload is missing from the archive the kernel was handed: {names}")
        self.assertIn("dev/console", names, "without a console node the payload's first choice of fd fails and"
                                            " the marker depends on the kernel's default console alone")
        self.assertEqual("TRAILER!!!", names[-1], f"the trailer must end the archive, and nothing may follow it:"
                                                  f" {names}")
        self.assertEqual(len(raw), offset,
                         f"the walk consumed {offset} of {len(raw)} bytes: member padding disagrees with the"
                         f" archive's own length, which is what a reader less forgiving than this file's is"
                         f" going to refuse")
        init = next(entry for entry in seen if entry[0] == "init")
        self.assertEqual(0o100755, init[1], f"`init` must be a regular file that the kernel will exec as its"
                                            f" mode bits say; recorded {oct(init[1])}")
        console = next(entry for entry in seen if entry[0] == "dev/console")
        self.assertEqual(0o20666, console[1], f"`dev/console` must be a character node; recorded {oct(console[1])}")
        self.assertEqual((5, 1), (console[3], console[4]),
                         "a device node's numbers belong split across rdevmajor and rdevminor, not packed into"
                         " one field — packing them is how the minor number silently lands in the wrong slot")

        busybox = shutil.which("busybox")
        if busybox is None:
            return  # the arithmetic above is the claim; this half is a cross-check, not a gate of its own
        listing = subprocess.run([busybox, "cpio", "-itv"], input=raw, capture_output=True)
        # bytes in and out, on purpose: a member name is bytes in an archive, and decoding the whole listing as
        # text to compare it would fail on a host whose locale disagrees with the tool's.
        out = listing.stdout.decode("utf-8", "replace")
        self.assertEqual(0, listing.returncode,
                         f"busybox refused the archive this tool wrote: "
                         f"{listing.stderr.decode('utf-8', 'replace').strip()[:200]} — an archive that only its"
                         f" author's reader accepts boots nothing")
        for name in ("init", "dev/console", "dev/ttyS0"):
            self.assertIn(name, out, f"busybox listed {out.count(chr(10))} members and not {name!r}")



    # ------------------------------------------------ the notice must not be able to complete a boot
    def test_a_payload_that_could_fake_completion_is_refused_before_the_archive_is_written(self) -> None:
        """The builder refuses an image whose guest could print a second marker-shaped line.

        `EmulatedGuestBackend.ScanForMarker` matched completion by *containment*, which is the rule that made
        run `141641674685` complete on `PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING`: a pre-completion notice built by
        appending to the marker prefix contains the marker, so the boot was "observed" three seconds before the
        completion line existed. A naming convention in a comment would not survive that; this does, because it
        reads the compiled payload the archive is about to wrap. The compiler is swapped for a wrapper that
        builds a deliberately colliding payload, so the refusal is exercised end to end rather than only at the
        helper.
        """
        kernel = self.write_kernel()
        collide = self.root / "collide.c"
        collide.write_text(
            "#include <unistd.h>\n"
            "static const char notice[] = \"PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING\\n\";\n"
            "int main(void) { (void)!write(1, notice, sizeof(notice) - 1); for (;;) { pause(); } return 0; }\n",
            encoding="utf-8")
        wrapper = self.root / "fake-cc"
        wrapper.write_text("#!/bin/sh\n"
                           "out=\"\"; prev=\"\"\n"
                           "for arg in \"$@\"; do if [ \"$prev\" = -o ]; then out=\"$arg\"; fi; prev=\"$arg\"; done\n"
                           "[ -n \"$out\" ] || exit 9\n"
                           f"exec gcc -O2 -static -o \"$out\" \"{collide}\"\n", encoding="utf-8")
        wrapper.chmod(0o755)

        result = run_tool("--out", str(self.out), "--kernel", str(kernel), "--cc", str(wrapper))
        self.assertNotEqual(0, result.returncode,
                            "the builder wrote an image whose payload can fake its own completion: "
                            + result.stdout + result.stderr)
        self.assertIn("completion marker", result.stderr)
        self.assertIn("PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING", result.stderr,
                      "the refusal has to quote the string it objected to, or the reader has to guess which "
                      "line of the payload collided")
        self.assertNotIn("Traceback", result.stderr, "a refusal is an exit code and a sentence, not a frame")
        self.assertFalse((self.out / "guest-initramfs.cpio.gz").exists(),
                         "a refused build must not leave an initramfs for a later step to boot by accident")
        self.assertFalse((self.out / "guest-evidence.json").exists(),
                         "and no record, because `--check` on a record is how a refusal gets read as a build")

    def test_the_collision_rule_judges_the_artifact_and_not_a_naming_style(self) -> None:
        """What the guard ignores is as load-bearing as what it refuses.

        The completion line and the bare `MARKER_PREFIX` both live in the payload's `.rodata` and both are fine —
        the first is the event, the second is an argument to a `printf` that assembles the event at run time, and
        a bare marker without a nonce cannot satisfy the decider's anchored pattern or the test that reads the
        nonce back. A *longer* string holding the marker is the collision. Saying so explicitly is what keeps the
        next person from "fixing" this by rejecting every occurrence, which would refuse the payload it exists to
        protect.
        """
        sys.path.insert(0, str(ROOT / "tools"))
        import guest_image

        marker = "PC5-GUEST-BOOT-COMPLETE"
        payload = (b"PC5-GUEST-BOOT-COMPLETE\x00"                      # the bare prefix, printed by printf
                   b"PC5-GUEST-BOOT-COMPLETE nonce=abc0123456789 bootid=\x00"  # the completion line's shape
                   b"PC5-GUEST-INIT-RUNNING\x00"                        # the notice, spelled independently
                   b"Unpacking initramfs failed\x00")                  # unrelated output, no marker in it
        self.assertEqual([], guest_image.marker_collisions(payload, marker),
                          "a payload that prints only its completion line and an unrelated notice is the shape "
                          "this tool is supposed to accept")
        colliding = payload + b"PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING\x00"
        self.assertEqual(["PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING"],
                         guest_image.marker_collisions(colliding, marker))
        # The layout a *toolchain* chooses, not the layout the source suggests. The first version of the scanner
        # carried a too-short run across its separator, so three adjacent short literals — `/proc`, `missing`, and
        # the marker — reached the verdict as one string and hosted run `46361381311` refused a payload that was
        # fine: `'/procmissingPC5-GUEST-BOOT-COMPLETE'`. Every non-printable byte has to end a candidate, and this
        # fixture is that rule with the runner's bytes, because a fixture made of comfortably long strings is how
        # the bug survived its own test.
        self.assertEqual([], guest_image.marker_collisions(b"/proc\x00missing\x00" + marker.encode() + b"\x00",
                                                            marker),
                          "short literals before the marker may not be glued onto it")
        self.assertEqual([], guest_image.marker_collisions(b"ab\x00cd\x00ef\x00" + marker.encode(), marker),
                         "a pile of short runs is not one long printable string")
        # Short strings are not candidates: containment in a two-character fragment is not a printable line.
        self.assertEqual([], guest_image.marker_collisions(b"ok\x00no\x00", "PC5-GUEST"))

    def test_a_compiler_named_as_a_prefix_is_split_once_and_recorded_whole(self) -> None:
        """`--cc` may name a command rather than a program, because a Windows host has no Linux gcc.

        The Windows job passes `zig cc -target x86_64-linux-musl`: one *command* that produces a Linux ELF,
        where `--cc zig cc` would have become the single argv `zig cc` and failed with an error about a
        program named "zig cc". Two things are pinned here. The split has to happen at every call site — the
        compile and the version probe — or the record describes a command that never ran; and the record has
        to carry the whole prefix, because the toolchain a guest payload was built with is part of what makes
        the image reproducible.
        """
        stub = self.root / "stubcc"
        stub.write_text("#!/bin/sh\n"
                        "if [ \"$1\" = \"--version\" ] || [ \"$2\" = \"-target\" ]; then\n"
                        "  :\n"
                        "fi\n"
                        "prev=\"\"\n"
                        "for a in \"$@\"; do\n"
                        "  if [ \"$prev\" = \"-o\" ]; then printf 'stub-payload' > \"$a\"; chmod +x \"$a\"; fi\n"
                        "  prev=\"$a\"\n"
                        "done\n"
                        "echo \"stub-cc 1.0 (records the prefix, not just the program name)\"\n", encoding="utf-8")
        stub.chmod(0o755)
        kernel = self.write_kernel()
        spec = f"{stub} cc -target x86_64-linux-musl"
        built = run_tool("--out", str(self.out), "--kernel", str(kernel), "--cc", spec)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(spec, record["init"]["compiler"],
                         "the record files the command that ran, prefix and all; a record naming only "
                         "`/path/stubcc` would describe a program that cannot build a Linux payload alone")
        self.assertIn("stub-cc 1.0", record["init"]["compiler_version"],
                      "the version probe must be run with the same splitting, or it fails to find the program "
                      "and the record quietly loses the toolchain line")

        # A Windows QEMU or zig lives under a directory with a space *and* backslashes, so the splitter has
        # to survive both. `shlex.split(..., posix=True)` — the obvious choice — eats `\P` as an escape and
        # hands the caller a program named `Program Files`. A Linux file name may contain a backslash, so the
        # fixture below is that shape rather than an imitation of it.
        weird = self.root / "Program Files"
        weird.mkdir()
        spaced = weird / "stub\\cc"
        shutil.copyfile(stub, spaced)
        spaced.chmod(0o755)
        third = run_tool("--out", str(self.root / "g3"), "--kernel", str(kernel),
                         "--cc", f'\"{spaced}\" cc -target x86_64-linux-musl')
        self.assertEqual(0, third.returncode, third.stdout + third.stderr)
        third_record = json.loads((self.root / "g3" / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertIn("stub\\cc", third_record["init"]["compiler"],
                      "the backslash in the program's own name survived the split; the posix-mode version of "
                      "this line is a build that silently looks for a program named `Program Files`")

        # And the refusal path: a prefix whose program does not exist is reported, not guessed around.
        missing = run_tool("--out", str(self.root / "g2"), "--kernel", str(kernel),
                           "--cc", "no-such-cc -target anything")
        self.assertNotEqual(0, missing.returncode,
                            "a compiler that is not there must end the build with a message, not with a "
                            "half-written image whose payload came from somewhere else")

    def test_a_kernel_this_host_did_not_install_says_so_in_the_record(self) -> None:
        """`kernel.origin` is the sentence the window prints, so it may not be a constant.

        It used to be unconditional — "the host distribution's Linux kernel" — which was true of every image
        this tool ever built until a CI job on Windows downloaded one. Overriding it is the caller's job, and
        the default is kept, because a Linux build that says nothing still means the host's own kernel and the
        reader's `OriginOf` prefers whatever the builder wrote.
        """
        kernel = self.write_kernel()
        default = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, default.returncode, default.stdout + default.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual("the host distribution's Linux kernel, copied into build/guest by "
                         "tools/guest_image.py; not committed, not built by PC5, and not PS5 material",
                         record["kernel"]["origin"],
                         "the default sentence is what the hosted evidence and three documents quote; changing "
                         "it silently would make those quotations wrong rather than the code")

        override = ("Alpine netboot vmlinuz-virt, downloaded by the CI job, sha256 " + ("0" * 64)
                    + "; not committed, not built by PC5, and not PS5 material")
        provisioned = run_tool("--out", str(self.root / "g2"), "--kernel", str(kernel),
                               "--kernel-origin", override)
        self.assertEqual(0, provisioned.returncode, provisioned.stdout + provisioned.stderr)
        other = json.loads((self.root / "g2" / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(override, other["kernel"]["origin"],
                         "the override arrives verbatim: PC5 prints this sentence as the guest kernel's "
                         "provenance, so a paraphrase here is a false statement in a window there")

    def test_host_identity_names_the_instrument_that_produced_it(self) -> None:
        """`uname(1)` is not portable, and the fallback must not pretend to be it."""
        import importlib
        import shutil as _shutil
        guest_image = importlib.import_module("guest_image")
        value, source = guest_image.host_identity()
        self.assertTrue(value.strip(), "an empty host string is a field that reads as a measurement")
        if _shutil.which("uname"):
            self.assertEqual("uname(1)", source)
            self.assertIn(" ".join(subprocess.run(["uname", "-s", "-r", "-m"], capture_output=True,
                                                  text=True, check=False).stdout.split()), value)
        else:
            self.assertIn("platform.uname()", source)
        kernel = self.write_kernel()
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record = json.loads((self.out / "guest-evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(source, record["host"]["uname_source"],
                         "the record must agree with the function about which instrument spoke")

    def test_the_builder_assumes_no_unix_only_call_outside_a_guard(self) -> None:
        """Shape, not behaviour: this tool now runs on a host with no `os.getuid` and no `uname`.

        A `FileNotFoundError` from `uname` and an `AttributeError` from `os.getuid()` are the two ways a
        portability assumption shows up — not as a wrong verdict but as a crash that replaces one. Both are
        pinned textually because the sandbox that runs this gate has no Windows to crash on.
        """
        source = TOOL.read_text(encoding="utf-8")
        self.assertNotIn("os.getuid()", source,
                         "bare `os.getuid()` raises AttributeError where there is no getuid, and the call it "
                         "sat in was building an error message: the crash hid the refusal it was explaining")
        self.assertIn("getattr(os, 'getuid', lambda: -1)()", source)
        self.assertIn('if shutil.which("uname")', source,
                      "`uname` must be asked for, not assumed; `check=False` does not cover a program that "
                      "does not exist")
        self.assertIn("def compiler_command", source,
                      "one splitter, two call sites — the compile and the probe")


class GuestImageQemuProfileTests(unittest.TestCase):
    """Builder-profile regressions, kept distinct from the historical image-test ledger."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "guest"

    def write_kernel(self, name: str = "vmlinuz-6.8.0-test") -> Path:
        path = self.root / name
        path.write_bytes(kernel_bytes())
        return path

    def test_check_refuses_a_qemu_profile_that_drifted_from_the_builder_contract(self) -> None:
        kernel = self.write_kernel()
        built = run_tool("--out", str(self.out), "--kernel", str(kernel))
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        record_path = self.out / "guest-evidence.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["qemu"]["cpu"] = "host"
        record_path.write_text(json.dumps(record), encoding="utf-8")

        checked = run_tool("--out", str(self.out), "--check")

        self.assertNotEqual(0, checked.returncode, checked.stdout + checked.stderr)
        self.assertIn("qemu.cpu: expected the explicit generic profile 'EPYC-Rome'", checked.stderr)

if __name__ == "__main__":
    unittest.main()
