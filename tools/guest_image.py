#!/usr/bin/env python3
"""EXP-BG: build the *generic guest image* the production backend will run, and record what it is.

    python3 tools/guest_image.py                 # build into build/guest
    python3 tools/guest_image.py --self-test      # exercise this file's own logic, no emulator needed
    python3 tools/guest_image.py --check          # re-verify a build/guest against its own record

What "generic" means here, and why it is the only honest word for it
---------------------------------------------------------------------
The repository's promotion rule (`EmulatedGuestBackend.GetStatusAsync`) reaches
`EvidenceLevel.GenericGuest` only when the image being run was *recorded* as
``GuestKind.GenericGuest``; a PC5-authored workload that boots perfectly is a workload, and stays at E1.
So the guest in this experiment cannot be PC5's kernel, PC5's loader, or PC5's ISO — it has to be somebody
else's operating system. This tool therefore uses the **host distribution's Linux kernel** (by default the
newest ``/boot/vmlinuz-*``) as the guest: a real, third-party, x86-64 kernel, version recorded, copied not
committed, and hashed after the copy. PC5 supplies only an ``/init`` payload — the same relationship a program
has to the OS it runs on — and the payload prints a running notice, a guest-side CPUID snapshot, and a completion
line whose boot id the host cannot know in advance. QEMU is asked for a fixed `q35` + TCG + `EPYC-Rome` model;
that is an explicit generic test profile, not the PS5's custom APU and not a claim about Sony's unpublished CPU
requirements.

The marker's origin is the hard part, and it is handled by construction rather than by assertion:
``tools/guest_init.c`` bakes the run nonce in at compile time (so it is a property of the *image*, not of a
command line a nearby process could copy) and prints the *guest kernel's* boot id, which the building host
does not have. The CPUID line carries that same nonce and boot id and reads registers from the guest's virtual
CPU, not `HostCpuInventory`. ``tools/real_guest_evidence.py`` requires the printed boot id to differ from the
host's and checks the guest signature against the selected QEMU model's documented values; this is evidence about
the generic VM only, not PS5 compatibility.

What this tool never does
-------------------------
It does not claim a boot. It builds an image and records its identity; whether a guest ran is decided by the
serial log and by ``real_guest_evidence.py``. With no kernel available it exits 3 (NOT TESTED) and says so —
the same discipline ``tests/ovmf_boot.py`` uses, for the same reason: a green step that executed nothing is
the failure this repository exists to prevent.

Emulator binaries and third-party kernels are never committed to the tree; they are provisioned by the
environment and referenced by hash. See LICENSING.md.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUEST_DIR = ROOT / "build" / "guest"
SOURCE = ROOT / "tools" / "guest_init.c"

MARKER = "PC5-GUEST-BOOT-COMPLETE"
# A deterministic QEMU software-emulation profile for generic guest experiments. EPYC-Rome is QEMU's generic
# Zen-2-era server CPU model (not the PS5's custom APU); no guest requirement is inferred from this selection.
QEMU_MACHINE = "q35"
QEMU_ACCELERATOR = "tcg"
QEMU_CPU_MODEL = "EPYC-Rome"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_TESTED = 3
#: A kernel is present and *not readable*, which is a different fact from "there is no kernel" and needs a
#: different fix: the caller must copy it with whatever privilege the image grants, not install another one.
#: Ubuntu's runners keep `/boot/vmlinuz-*` at mode 0600 root, and `Path.is_file()` answers that happily.
EXIT_UNREADABLE = 4

# The initramfs layout. Modes and device numbers are explicit because `cpio` is not assumed to exist: this
# file writes the archive itself, byte for byte, so a runner with no distro tools still gets the same image.
DIR_MODE = 0o40755
FILE_MODE = 0o100755
CHR_MODE = 0o020666
DEVICES = {  # name -> (major, minor); 4:64 is the first 16550A serial, 5:1 is the kernel default console
    "dev/ttyS0": (4, 64),
    "dev/console": (5, 1),
}
DIRECTORIES = ["dev", "proc", "bin", "etc"]


def log(message: str) -> None:
    print(f"guest-image: {message}", flush=True)


def fail(message: str, code: int = EXIT_USAGE) -> "NoReturn":  # type: ignore[valid-type]
    print(f"guest-image: refusing: {message}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------- newc cpio, written and read here
# The format is 6 magic characters plus twelve 8-hexadecimal fields, then the name (its NUL counted), then
# padding so the payload begins on a 4-byte boundary. `HEADER_BYTES` and `FIELD_COUNT` are stated once and
# used by both directions of the round trip, because a member offset computed against the wrong header size
# is an archive that parses into nothing at all.
FIELD_COUNT = 13  # ino, mode, uid, gid, nlink, mtime, filesize, devmajor, devminor, rdevmajor, rdevminor,
                  # namesize, check — thirteen, not twelve. The field this file used to omit is `rdevminor`,
                  # and omitting it does not corrupt the archive in a way its own author can see: every header
                  # is 8 bytes short, so a reader written against the same mistake reads namesizes from the
                  # checksum slot and agrees with itself. What it costs is the guest: Linux answers a newc
                  # stream it cannot parse by not unpacking it, and boots to
                  # `VFS: Unable to mount root fs on unknown-block(0,0)`. BusyBox's `cpio -itv`, an
                  # independent implementation, says the same thing in one line — `unsupported cpio format,
                  # use newc or crc` — after reading the first entry's empty name, which is exactly the shape
                  # of a field-count error. Two implementations that share an author are one implementation.
def cpio_newc(entries: "list[tuple[str, int, bytes, int]]") -> bytes:
    """Serialize (name, mode, payload, rdev) entries into an uncompressed newc archive.

    Every member starts on a 4-byte boundary counted from the beginning of the archive, *including* the
    name's terminating NUL; the payload is padded the same way. Getting this wrong is not a warning, it is a
    kernel that unpacks nothing, which is why `read_cpio_newc` below exists and the self-test round-trips.
    """
    out = bytearray()

    def align() -> None:
        while len(out) % 4:
            out.append(0)

    for name, mode, payload, rdev in entries:
        # field order is part of the format: ino, mode, uid, gid, nlink, mtime, filesize, devmajor,
        # devminor, rdev, namesize, chksum. The self-test's round trip is what keeps that order honest,
        # because an archive with two fields swapped parses fine and boots nothing.
        align()
        name_bytes = name.encode("ascii") + b"\0"
        # `devmajor`/`devminor` are the device the *file lives on*; `rdevmajor`/`rdevminor` are what a node
        # *is*, so a char device's numbers belong split across the last two of those, not packed into one.
        # The masks undo this file's own `(major << 8) | (minor & 0xFF)` packing — a `& 0xFFF` on the minor
        # would hand the kernel the whole packed value again, which is the mistake this line had for a moment
        # after the field count was fixed, and which a round-trip test cannot see because both halves would
        # agree with each other. Linux combines them as `(major << 20) | minor` in `do_header()`.
        fields = [0, mode, 0, 0, 1, 0, len(payload), 0, 0, (rdev >> 8) & 0xFFF, rdev & 0xFF,
                  len(name_bytes), 0]
        out += b"070701" + b"".join(f"{value:08X}".encode("ascii") for value in fields)
        out += name_bytes
        align()
        out += payload
    align()
    trailer_name = b"TRAILER!!!\0"
    fields = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(trailer_name), 0]
    out += b"070701" + b"".join(f"{value:08X}".encode("ascii") for value in fields)
    out += trailer_name
    while len(out) % 4:
        out.append(0)
    return bytes(out)


HEADER_BYTES = 6 + 8 * FIELD_COUNT  # `070701` plus the 13 fixed-width hexadecimal fields: 110 bytes total


def read_cpio_newc(raw: bytes) -> "list[tuple[str, int, bytes, int]]":
    """Parse back what `cpio_newc` wrote — a second implementation on purpose, for the round-trip test."""
    entries: "list[tuple[str, int, bytes, int]]" = []
    offset = 0
    while offset + HEADER_BYTES <= len(raw):
        if raw[offset:offset + 6] != b"070701":
            raise ValueError(f"bad cpio magic at byte {offset}")
        fields = [int(raw[offset + 6 + i * 8: offset + 14 + i * 8], 16) for i in range(FIELD_COUNT)]
        (_ino, mode, _uid, _gid, _nlink, _mtime, size, _devmajor, _devminor, rdevmajor, rdevminor,
         namesize, _chksum) = fields
        rdev = (rdevmajor << 8) | (rdevminor & 0xFF)
        name_end = offset + HEADER_BYTES + namesize
        name = raw[offset + HEADER_BYTES: name_end - 1].decode("ascii")
        member_end = name_end + (-name_end % 4)  # the payload starts on a 4-byte boundary
        payload = raw[member_end:member_end + size]
        if name == "TRAILER!!!":
            break
        entries.append((name, mode, payload, rdev))
        offset = member_end + size + (-(member_end + size) % 4)
    return entries


# ---------------------------------------------------------------------------- the pieces of an image
def marker_collisions(payload: bytes, marker: str) -> "list[str]":
    """Printable strings in a compiled payload that the backend would read as a completion event.

    `EmulatedGuestBackend.ScanForMarker` (the type; `EmulatorGuestBackend.cs` is the file) once matched a line by
    *containment* of the awaited marker, so every string
    the guest can print that contains the marker is a candidate completion — including a notice, a debug line or
    an error message that someone built out of the marker prefix. The completion line is the one allowed
    candidate, and it is recognised by the shape the record itself promises: `marker` + `" nonce="`.

    Two strings are allowed to hold the marker. The completion line itself, recognised by the shape the record
    promises (`marker` + `" nonce="`), and the *bare* marker — a payload that assembles its line at run time from
    `printf("%s nonce=...", MARKER_PREFIX)` keeps the prefix alone in `.rodata`, and a bare marker with no nonce
    cannot satisfy the decider's anchored pattern or the test that reads the nonce back, so it is not a false
    completion. What cannot appear is a **longer** string that merely contains the marker: that is a printable
    line, it matches the backend's containment rule, and it is what a notice derived from the prefix becomes.

    Read from the artifact, not from the source: the point is what the guest can actually emit, and a check that
    re-reads `guest_init.c` would only prove the two files agree with each other.
    """
    needle = marker.encode()
    completion_shape = (marker + " nonce=").encode()
    strings, current = [], bytearray()

    def flush() -> None:
        if len(current) >= len(needle):
            strings.append(bytes(current))
        current.clear()

    for byte in payload:
        if 0x20 <= byte < 0x7F:
            current.append(byte)
        else:
            # Every non-printable byte ends a candidate, including the ones that end a *short* run. The first
            # version of this loop only cleared the accumulator when the run was long enough to matter, so
            # consecutive short literals were carried across their separators and arrived at the verdict glued
            # together: hosted run `46361381311` refused a perfectly good payload because `/proc` and `missing`
            # (each too short to be a marker candidate) survived into `PC5-GUEST-BOOT-COMPLETE` and were reported
            # as one printable string, `'/procmissingPC5-GUEST-BOOT-COMPLETE'`. A refusal that is a bug in the
            # reader is worse than no refusal, because it sends the next cycle to fix an image that is fine.
            flush()
    flush()
    return [found.decode("ascii", "replace") for found in strings
            if needle in found and found != needle and not found.startswith(completion_shape)]


def compiler_command(spec: str) -> "list[str]":
    """The compiler as a list, because on a host with no native Linux toolchain it is a *prefix*.

    `--cc gcc` is the case this tool was written for. `--cc "zig cc -target x86_64-linux-musl"` is the
    same case on a Windows runner, where there is no `gcc` that emits a Linux ELF and zig is one
    self-contained download away. Splitting once, here, keeps the two call sites below from disagreeing
    about what the compiler's name is — and the record files the split list, so what a reader checks is
    what actually ran.
    """
    # Not POSIX mode: a Windows path is full of backslashes, and POSIX `shlex` would consume them as
    # escapes and hand the compiler a mangled program name. Quotes are stripped by hand instead, which is
    # all the quoting a compiler prefix needs.
    return [part.strip('"') for part in shlex.split(spec, posix=False)]


def build_init(nonce: str, out_dir: Path, compiler: str) -> Path:
    """Compile `tools/guest_init.c` with the nonce baked in, and record the exact command."""
    binary = out_dir / "init"
    command = [
        *compiler_command(compiler), "-O2", "-static", f"-DPC5_GUEST_NONCE=\"{nonce}\"",
        "-o", str(binary), str(SOURCE),
    ]
    log("compiling the guest payload: " + " ".join(command))
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        fail(f"the guest payload did not compile (exit {result.returncode}):\n{result.stderr.strip()[:1500]}")
    if not binary.is_file():
        fail("the compiler exited 0 and produced no file, which is a failure and not a success")
    return binary


def initramfs_bytes(nonce: str, init_binary: Path) -> bytes:
    entries: "list[tuple[str, int, bytes, int]]" = []
    for name in DIRECTORIES:
        entries.append((name, DIR_MODE, b"", 0))
    for name, (major, minor) in DEVICES.items():
        entries.append((name, CHR_MODE, b"", (major << 8) | (minor & 0xFF)))
    entries.append(("init", FILE_MODE, init_binary.read_bytes(), 0))
    return cpio_newc(entries)


UNNAMED_VERSION = "unread-from-bzImage-header"
MODULES_ROOT = Path("/usr/lib/modules")


def kernel_identity(path: Path, name_source: "Path | None" = None,
                    modules_root: "Path | None" = None) -> "tuple[str, str]":
    """The version string and *where it came from*: `bzImage-header@0x20e`, `filename`, or
    `module-directory-digest`.

    The header is the better source and the filename the usable one, and the difference shows up only in the
    failure case: a kernel whose version sits outside the bytes a fixed read could reach would
    otherwise record the literal `unread-from-bzImage-header`, and the CI verdict's attribution criterion ("the
    version this image records appears in the guest's own serial output") would then be comparing the guest's
    real banner against a placeholder — failing a boot that happened. Deriving the string from the filename is
    weaker evidence, and the record says so, rather than preferring it silently or omitting it. The name is
    taken from `name_source` when given, because the copy in the build directory is called `guest-kernel` and
    carries nothing worth reading: the file a reader can go and look at is the one in `/boot`.

    A flavour name is the case neither rule reaches, and run `46363632540` is what it costs: the hosted
    runner's kernel is `/boot/vmlinuz-aws`, whose stem is `aws`. There the third rule applies, because the
    package manager leaves the *same bytes* under `modules/<version>/`, and a digest match names the build
    without reading a name. It is still recorded as its own source, since "byte-identical to the copy the
    installer filed under this version" is a different claim from "the version field said so".
    """
    found = kernel_version_and_source(path)
    if found:
        return found
    name = (name_source or path).name
    stem = name[len("vmlinuz-"):] if name.startswith("vmlinuz-") else name
    if re.match(r"^[0-9]+\.[0-9]+\.[0-9]+", stem):
        return stem, "filename"
    named = version_from_module_directory(path, modules_root or MODULES_ROOT)
    if named:
        return named, "module-directory-digest"
    return UNNAMED_VERSION, "none"


def version_from_module_directory(path: Path, modules_root: Path) -> "str | None":
    """Which build this file is, from the module tree that holds a byte-identical copy of it.

    Returns None rather than a near miss: one matching version directory, in the `N.N.N` shape the attribution
    criterion can compare against a banner, is a fact; two directories holding the same bytes is an ambiguity,
    and resolving it by whichever name sorts first would be a guess wearing the digest's authority.
    """
    try:
        wanted = sha256_file(path)
    except OSError:
        return None
    try:
        versions = sorted(p.name for p in modules_root.iterdir() if p.is_dir())
    except OSError:
        return None
    found = []
    for name in versions:
        for image in ("vmlinuz", "bzImage"):
            candidate = modules_root / name / image
            try:
                if candidate.is_file() and sha256_file(candidate) == wanted:
                    found.append(name)
                    break
            except OSError:
                continue  # a dangling `bzImage` symlink is common and says nothing
    if len(found) == 1 and re.match(r"^[0-9]+\.[0-9]+\.[0-9]+", found[0]):
        return found[0]
    return None


def identify_kernel(args) -> int:
    """Say what this file *is*, in one JSON line, for a caller that must not re-type the rule.

    The Windows guest job used to answer this question itself, in PowerShell, comparing three bytes at 0x202
    against the literal `HDR` -- and the boot protocol writes `HdrS` there, so run `46483729943` refused a
    downloaded kernel that the builder would have been glad of, and filed a red that said the runner had no
    kernel rather than that the check was wrong. Two implementations of one rule is not two checks: it is one
    check and one chance to disagree with it. So the question goes to the code that has to live with the
    answer -- `kernel_identity`, the same reader `build` uses to fill `kernel.version` and
    `kernel.version_source` -- and this mode reports its verdict and nothing else. The correspondence is exact
    and narrow: this mode refuses on precisely the condition under which a build would record the placeholder
    `unread-from-bzImage-header` with source `none`, and it *accepts* the two weaker cases the builder accepts
    (a version in the file name, a version from a module directory holding byte-identical bytes), because a
    file the builder can name is a file worth booting. It builds nothing, compiles nothing and boots nothing:
    it is the sentence the record would have carried, said two steps earlier, where a refusal can still name
    the URL that produced the bytes. `tests/test_guest_image.py` pins that correspondence, in both directions,
    against the same file.
    """
    if not args.kernel:
        fail("--identify-kernel needs --kernel: the point is to name one file, not to look for it")
    path = Path(args.kernel)
    if not path.exists():
        fail(f"{path} does not exist; there is no identity to report for a file that is not there", EXIT_USAGE)
    if not path.is_file():
        fail(f"{path} is not a regular file", EXIT_USAGE)
    try:
        size = path.stat().st_size
        digest = sha256_file(path)
    except OSError as exc:
        # present and unreadable is a different fact from absent, and it needs a different fix -- the same
        # distinction `find_kernel` draws for `/boot/vmlinuz-*` on a runner that keeps them at mode 0600
        fail(f"{path} exists and could not be read ({exc.__class__.__name__}: {exc}); a file this "
             "process cannot open cannot be handed to an emulator either", EXIT_UNREADABLE)
    version, source = kernel_identity(path, path)
    head = path.open("rb").read(4) if size >= 4 else b""
    with path.open("rb") as handle:
        diagnostic = kernel_header_diagnostic(handle.read(BOOT_HEADER_BASE + MAX_SETUP_SECTS * SECTOR))
    # `kind` describes the *file*, which the signature answers, and `identity_source` describes what could be
    # read out of it, which the pointer and the window answer separately. Collapsing the two is what made run
    # `46483729943`'s refusal unreadable: a file can be recognisably a bzImage and still have nothing nameable
    # in it, and saying "unknown" about that file is a smaller truth than saying "bzImage, unnamed".
    located = boot_protocol_header(head + path.read_bytes()[4:BOOT_HEADER_BASE + MAX_SETUP_SECTS * SECTOR])
    kind = "bzImage" if located is not None or source.startswith("bzImage-header") else (
        "elf" if head.startswith(b"\x7fELF") else "unknown")
    payload = {"kind": kind,
               "path": str(path), "bytes": size, "sha256": digest,
               "version": None if source == "none" else version, "identity_source": source,
               "diagnostic": diagnostic}
    print(json.dumps(payload, sort_keys=True), flush=True)
    if source == "none":
        # `unread-from-bzImage-header` with no filename to fall back on is the tool saying it cannot name this
        # file, which is the refusal the step wants -- and it is now the *builder's* refusal, not a newer one.
        where = ("the header decodes and points at "
                 f"{diagnostic.get('pointer_target', 'nowhere')}, inside a setup section holding "
                 f"{diagnostic.get('nonzero_in_setup_section', 'an unreadable')} non-zero byte(s)"
                 if diagnostic.get("signature") == "present" else "no boot protocol header was found at all")
        print(f"guest-image: {path} cannot be named as a kernel: {where}, and the name {path.name!r} carries "
              "no version either — a header that points into an empty body is a resource that arrived wrong, "
              "while a populated body our pattern rejected is a reader that has to be fixed here",
              file=sys.stderr, flush=True)
        return EXIT_NOT_TESTED
    return EXIT_OK


def find_kernel(explicit: str | None) -> Path | None:
    """The kernel to boot, or None when this host has none *the caller can use*.

    Readability is part of "has one", and the reason is the first hosted run of the `real-guest` job: it found
    `/boot/vmlinuz-*`, passed the job's own `ls` check, and died inside `shutil.copyfile` on a file the runner
    user cannot open. A tool that reports "no kernel" for a kernel it cannot read is wrong in a way that sends
    the reader to the wrong step, so the two states get different exit codes: 3 for absent, 4 for unreadable,
    and 4 says what to do about it.
    """
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            return None
        if not os.access(path, os.R_OK):
            fail(f"{path} exists but this user cannot read it (mode "
                 f"{path.stat().st_mode & 0o777:03o}, uid {path.stat().st_uid}). Copy it with whatever "
                 "privilege the image grants and pass that copy to --kernel; do not chmod a distribution "
                 "boot file to make a tool happy", EXIT_UNREADABLE)
        return path
    candidates = sorted(Path("/boot").glob("vmlinuz-*"), key=lambda p: p.name, reverse=True)
    for candidate in candidates:
        if os.access(candidate, os.R_OK):
            return candidate
    if candidates:
        fail(f"every kernel in /boot is unreadable to uid {getattr(os, 'getuid', lambda: -1)()}: "
             + ", ".join(c.name for c in candidates[:4])
             + "; copy one with sudo and pass it to --kernel (the CI job does exactly this)", EXIT_UNREADABLE)
    return None


# The 32-bit boot protocol layout, taken from the kernel's own documentation rather than from a reader's memory:
# `Documentation/arch/x86/boot.rst` upstream (blob `dca3875a24351e5bebc1622ce3aaf7576e1bec77` of
# `torvalds/linux@master`, read through the GitHub blob API on 2026-11-30), field table quoted below. The offsets
# are load-bearing evidence and not decoration: a kernel this reader cannot name is a kernel that cannot be
# attributed to the guest's own serial banner, and every one of them was misbelieved here at some point — run
# `46483729943` invented a signature test at 0x202, and run `46495407219` followed a pointer at 0x236, which the
# table says is `xloadflags`. What the table says about the version is quoted verbatim in
# `version_from_setup_header`, because the sentence, not the number, is what makes the read correct.
BOOT_HEADER_BASE = 0x200          # the header block begins after the 512-byte boot sector
OFFSET_SETUP_SECTS = 0x1f1        # u8: "The size of the setup in sectors"; a zero means four, per legacy encoding
OFFSET_HEADER_SIGNATURE = 0x202   # 4 bytes: Magic signature "HdrS"
OFFSET_PROTOCOL_VERSION = 0x206   # u16: "Boot protocol version supported"
OFFSET_KERNEL_VERSION = 0x20e     # u16: "Pointer to kernel version string"
OFFSET_LOADFLAGS = 0x211          # u8: boot protocol option flags (0x236 is xloadflags — NOT a pointer)
MAX_SETUP_SECTS = 63              # a setup section of 1..63 sectors; the header itself is 4 sectors at minimum
SECTOR = 512

# Which of the two reads produced the number, recorded so a reader can weigh it. Following the documented pointer
# is the strong read; finding version-shaped text inside the header window is the weaker one, because that window
# also holds numbers that merely look like versions.
HEADER_POINTER_SOURCE = "bzImage-header@0x20e"
HEADER_WINDOW_SOURCE = "bzImage-header-window-scan@0x200-0x280"


def boot_protocol_header(data: bytes) -> "tuple[int, int] | None":
    """Locate the setup header: the size of the section its strings live in, and where it ends.

    `None` means "this does not look like the documented layout", which is *not* the same claim as "this is not a
    kernel": ELF-format `vmlinuz` files carry no such header at all, and a kernel image truncated mid-boot-sector
    carries none either. So the signature is used as a locator and never as a verdict — the mistake run
    `46483729943` made was the opposite one, refusing a good kernel because a hand-typed three-byte test disagreed
    with what the builder's own reader would have said about the same bytes.
    """
    if len(data) < OFFSET_HEADER_SIGNATURE + 4:
        return None
    if data[OFFSET_HEADER_SIGNATURE:OFFSET_HEADER_SIGNATURE + 4] != b"HdrS":
        return None
    sectors = data[OFFSET_SETUP_SECTS] or 4
    sectors = min(max(sectors, 1), MAX_SETUP_SECTS)
    return sectors, BOOT_HEADER_BASE + sectors * SECTOR


def version_from_setup_header(data: bytes) -> "str | None":
    """The version string the header points at, following `kernel_version` at 0x20e.

    The documentation's own words, which are the whole rule and are quoted because the number alone is not
    enough to get it right: *"Field name: kernel_version · Type: read · Offset/size: 0x20e/2 · Protocol: 2.00+ —
    If set to a nonzero value, contains a pointer to a NUL-terminated human-readable kernel version number
    string, less 0x200. … This value should be less than (0x200 \* setup_sects)."* So the value is an offset
    measured from 0x200, the string is NUL-terminated, and the setup section bounds it.

    Following the pointer is what makes a header read available at all on a modern distribution kernel. A build
    with an extended setup section — a signing key blob, an IMA policy, a sorted extable, any of which pushes the
    strings out — keeps its version far beyond the header's own 0x80 bytes, and run `46495407219` measured the
    case exactly: Alpine's `vmlinuz-virt` declared `setup_sects` 31 (a 15,872-byte setup section) with a pointer
    of 0x3800, so its string sat at 0x3a00, sixty-eight times past the end of the window this tool used to scan.
    The harness's own E2 bundle at `docs/evidence/real-guest/981a2733f` had already recorded
    `/boot/vmlinuz-7.0.0-1020-azure` with `version_source: filename`, which is the same fact seen from a runner
    that happened to have a readable name to fall back on. Trusting the offset is the documented read; the window
    scan below survives as the fallback it deserves to be — used, labelled, and not passed off as the pointer.
    """
    located = boot_protocol_header(data)
    if located is None:
        return None
    sectors, setup_end = located
    if len(data) < OFFSET_KERNEL_VERSION + 2:
        return None
    offset = int.from_bytes(data[OFFSET_KERNEL_VERSION:OFFSET_KERNEL_VERSION + 2], "little")
    # The documented validity test, applied literally: zero means "no pointer", and anything at or beyond
    # 0x200 * setup_sects is not a version string but a wild number — reading whatever sat at the other end of
    # it in a 10 MB file and recording that as the version of a kernel that never said it is the failure this
    # bound exists to prevent, and it is what E2's attribution criterion would have to catch three steps later.
    if offset == 0 or offset >= BOOT_HEADER_BASE * sectors:
        return None
    start = BOOT_HEADER_BASE + offset
    if start >= min(setup_end, len(data)):
        return None
    # The documented field is a *human-readable* string, and a distribution's build of it carries its own build
    # host and SMP banner after the number: run `46505574395` read `6.6.134-0-virt (buildozer@build-3-20-x86_64)
    # #1-…` at the pointer Alpine's header names, and the previous revision of this line rejected it because the
    # whole field had spaces in it. Taking the first whitespace-delimited token is the honest reading — it is the
    # part that is a version, it is the part the guest's `Linux version …` banner contains, and E2's attribution
    # criterion compares the recorded value against that serial text, so a shorter faithful value can only ever
    # help and a longer one would only ever fail. Cutting at the space is not trimming to taste: the remainder is
    # description of who built it, not part of what it is.
    field = data[start:min(setup_end, len(data))].split(b"\x00", 1)[0]
    value = field.split(b" ", 1)[0].strip(b"\t\r\n")
    if re.fullmatch(rb"[0-9]+\.[0-9]+\.[0-9]+[\w.+~-]{0,32}", value):
        return value.decode("ascii", "replace")
    return None


def version_from_header_window(data: bytes) -> "str | None":
    """The first version-shaped string inside the header window: the reader this tool had before the pointer.

    Kept because it works on the images that were built to be read this way, and because dropping it would turn a
    file named yesterday into a file named nothing today — but it is a scan for text, so `kernel_identity`
    records which of the two produced the answer.
    """
    # The field is NUL-terminated, and the bytes after it are whatever the builder left: `[^ ]{0,32}` happily
    # swallowed the padding, so a *real* bzImage recorded a version string ending in NUL bytes. The CI verdict
    # asks whether the recorded version appears in the guest's serial output, and a string carrying NULs never
    # appears anywhere — the boot would have been called unattributable while printing its own banner
    # correctly. Cut at the NUL, then insist the remainder still looks like a version.
    match = re.search(rb"([0-9]+\.[0-9]+\.[0-9]+[^ \x00]{0,32})", data[BOOT_HEADER_BASE:0x280])
    if match:
        value = match.group(1).split(b"\x00", 1)[0].strip()
        if re.fullmatch(rb"[0-9]+\.[0-9]+\.[0-9]+[\w.+~-]{0,32}", value):
            return value.decode("ascii", "replace")
    return None


def kernel_header_diagnostic(data: bytes) -> dict:
    """What the header asked for and what the file answered, for a refusal that has to be checkable.

    The rule stays the reader's and the verdict stays the reader's — this reports the *observation* the verdict was
    reached on, in the same JSON line, so a reviewer can tell "a valid pointer into a body of zeros" (the resource
    is wrong) from "a populated region our pattern rejected" (the reader is wrong) without re-downloading a 10 MB
    file or trusting this repository's arithmetic. Both are refusals; only one is fixed here.
    """
    located = boot_protocol_header(data)
    out: dict = {"bytes_read": len(data), "signature": "present" if located else "absent"}
    if located is None:
        return out
    sectors, setup_end = located
    out["setup_sects"] = sectors
    out["setup_end"] = setup_end
    if len(data) >= OFFSET_KERNEL_VERSION + 2:
        pointer = int.from_bytes(data[OFFSET_KERNEL_VERSION:OFFSET_KERNEL_VERSION + 2], "little")
        out["pointer_at_0x20e"] = pointer
        target = BOOT_HEADER_BASE + pointer
        out["pointer_target"] = target
        if 0 <= target < len(data):
            out["target_bytes"] = data[target:min(target + 48, len(data))].hex()
    # A download that lost its body looks exactly like this: a header that decodes perfectly and a setup section
    # that is empty. Counting non-zero bytes in the region the strings live in distinguishes it from a populated
    # file whose text merely failed the version pattern, and it costs one pass over 16 KB.
    region = data[BOOT_HEADER_BASE:min(setup_end, len(data))]
    out["nonzero_in_setup_section"] = sum(1 for byte in region if byte)
    return out


def kernel_version_and_source(path: Path) -> "tuple[str, str] | None":
    """The kernel's own version string and the read that produced it, or `None`.

    A plain `uname -r` would describe the *host*, which is exactly the confusion this experiment has to avoid —
    the number recorded is the one inside the file being run, fetched from the documented pointer first and from
    the header window second, and read from enough of the file to cover a 63-sector setup section — Alpine's
    pointer at 0x3800 is not inside the first kilobyte, which is the entire point of reading a pointer.
    """
    try:
        with path.open("rb") as handle:
            data = handle.read(BOOT_HEADER_BASE + MAX_SETUP_SECTS * SECTOR)
    except OSError:
        # Only ever reached through a path the caller was allowed to read, so a failure here is a race with a
        # mount or a permission change rather than a mistake in the record; say which, and let the digest
        # check carry the refusal if the file is really gone. `None` and not the placeholder: this function
        # reports what the header says, and a header that could not be opened says nothing — `kernel_identity`
        # is where the fallbacks live, and returning a string here would let a failed read claim a header.
        return None
    pointed = version_from_setup_header(data)
    if pointed:
        return pointed, HEADER_POINTER_SOURCE
    scanned = version_from_header_window(data)
    if scanned:
        return scanned, HEADER_WINDOW_SOURCE
    return None


def kernel_version(path: Path) -> "str | None":
    """The version string alone, for a caller that does not care which header read produced it."""
    found = kernel_version_and_source(path)
    return found[0] if found else None


def host_identity() -> "tuple[str, str]":
    """`uname -s -r -m`, or the nearest honest equivalent — and which one was used.

    `uname(1)` is a Unix binary, and this tool now builds images on a Windows runner too. The fallback is
    `platform.uname()`, which reports the *Windows* version rather than anything a guest would say, so the
    record carries which of the two produced the string: a reader comparing two builds must know that one
    host description came from the kernel and the other from a Win32 API call. Silently synthesising the
    missing one and labelling it the same is how a provenance field becomes decoration.
    """
    if shutil.which("uname"):
        result = subprocess.run(["uname", "-s", "-r", "-m"], capture_output=True, text=True, check=False)
        words = " ".join(result.stdout.split())
        if words:
            return words, "uname(1)"
    info = platform.uname()
    return f"{info.system} {info.release} {info.machine}", "platform.uname() (no uname(1) on this host)"


def host_boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except OSError:
        return "unread"



def read_lines(command: str, count: int, timeout: float = 8.0) -> "list[str]":
    """Read `count` output lines from a program that is expected to keep running, then stop it.

    Returns fewer lines than asked for when the program exits early, which is itself the answer the caller
    wants: a payload that dies before printing is the failure mode the boot rule is built around.
    """
    import subprocess as _subprocess

    process = _subprocess.Popen(
        [command], stdout=_subprocess.PIPE, stderr=_subprocess.STDOUT, text=True
    )
    collected: list[str] = []
    deadline = time.monotonic() + timeout

    def pump() -> None:
        assert process.stdout is not None
        for _ in range(count):
            line = process.stdout.readline()
            if not line:
                return
            collected.append(line.rstrip("\n"))

    import threading

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    reader.join(max(0.1, deadline - time.monotonic()))
    alive = process.poll() is None
    if alive:
        process.kill()
        process.wait(timeout=5)
    elif not collected:
        process.wait(timeout=5)
    if alive and len(collected) < count:
        # still-alive and only partially read: give the pump a moment to have filled in
        reader.join(1.0)
    # Closed here rather than left to the garbage collector: the host-run controls call this on a payload that
    # is *meant* to still be alive, and an unclosed pipe surfaces as a ResourceWarning inside the suite — noise
    # that a reader has to diff against a real defect.
    if process.stdout is not None:
        process.stdout.close()
    return collected


def build(args: argparse.Namespace) -> int:
    out = Path(args.out)
    if args.nonce is not None and re.fullmatch(r"[0-9A-Fa-f]{16}", args.nonce) is None:
        fail("a supplied guest nonce must be exactly 16 hexadecimal characters", EXIT_USAGE)

    kernel = find_kernel(args.kernel)
    if kernel is None:
        # NOT TESTED, and the reason is printed rather than inferred: no image, no guest, no evidence.
        log(f"no guest kernel available (looked for {args.kernel or '/boot/vmlinuz-*'})")
        log("this is the measured state of this host, not a failure of the experiment; the dedicated CI job")
        log("provisions a distribution kernel and re-runs this tool there")
        return EXIT_NOT_TESTED

    # Created only once there is something to put in it: a refusal that leaves an output directory behind is a
    # refusal a later `--check` could be mistaken for a build.
    out.mkdir(parents=True, exist_ok=True)

    copied = out / "guest-kernel"
    try:
        shutil.copyfile(kernel, copied)
    except OSError as exc:
        # The traceback version of this line is what run `46346799555`'s job annotated, and a reader had to
        # infer the cause from a frame. The tool's rule is that it names its own failure.
        fail(f"the guest kernel {kernel} could not be copied into {copied}: {exc.__class__.__name__}: {exc}",
             EXIT_UNREADABLE if isinstance(exc, PermissionError) else EXIT_USAGE)
    if sha256_file(copied) != sha256_file(kernel):
        fail("the copied kernel does not match its source byte for byte; nothing here is runnable from that")

    # `os.urandom` first: a nonce derived from the clock and the pid alone is guessable by anything that
    # knows when the job ran, and its whole job is to be unguessable outside the image.
    nonce = (args.nonce.lower() if args.nonce is not None else
             hashlib.sha256(os.urandom(16) + f"{time.time()}{os.getpid()}".encode()).hexdigest()[:16])
    init_binary = build_init(nonce, out, args.cc)

    raw = initramfs_bytes(nonce, init_binary)
    parsed = read_cpio_newc(raw)
    names = [entry[0] for entry in parsed]
    for required in ("init", "dev/ttyS0", "dev/console", "proc"):
        if required not in names:
            fail(f"the initramfs this tool just wrote does not contain `{required}` (found {names})")
    if [entry[2] for entry in parsed if entry[0] == "init"][0] != init_binary.read_bytes():
        fail("the `/init` payload in the archive is not the binary that was compiled")

    # A payload that can print a second marker-shaped string makes the *backend's* completion rule fire on
    # something other than completion, and the run looks like a boot. Refusing here is the difference between a
    # naming mistake caught in a build log and one caught by a green-ish test three layers away.
    collisions = marker_collisions(init_binary.read_bytes(), MARKER)
    if collisions:
        fail("the compiled payload can print a string that the backend would read as the completion marker, "
             "and the boot it produced would be a false one: " + "; ".join(repr(c) for c in collisions[:3])
             + " — the completion line is the only string allowed to contain `" + MARKER + "`, and a running "
             "notice must be spelled independently of it")

    archive = out / "guest-initramfs.cpio"
    archive.write_bytes(raw)
    gzipped = out / "guest-initramfs.cpio.gz"
    gzipped.write_bytes(gzip.compress(raw, mtime=0))

    # Once, not once per field: the digest fallback reads a whole kernel image, and a record whose version and
    # version source came from two calls could disagree with each other if the tree moved between them.
    # `PC5_GUEST_MODULES` names the module tree to look in, which is how `tests/test_guest_image.py` exercises
    # the fallback without a distribution kernel and is the same seam the CI job would use on an image whose
    # modules live elsewhere; an empty value means the default, not a refusal to look.
    modules = Path(os.environ.get("PC5_GUEST_MODULES") or MODULES_ROOT)
    identity = kernel_identity(copied, kernel, modules)

    evidence = {
        "experiment": "EXP-BG",
        "purpose": "the generic guest image the production emulator backend runs, and its identity",
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "marker": {
            "prefix": MARKER,
            "nonce": nonce,
            "expected_line": f"{MARKER} nonce={nonce} bootid=",
            "policy": "the nonce is compiled into the payload; the boot id is produced by the running kernel",
        },
        "kernel": {
            "source_path": str(kernel),
            "path": str(copied),
            "bytes": copied.stat().st_size,
            "sha256": sha256_file(copied),
            "version": identity[0],
            "version_source": identity[1],
            "version_from": str(kernel),
            "kind": "GenericGuest",
            # The sentence this record's `Origin` becomes, and the one the window's claim line and the backend's
            # status detail print. It used to be unconditional, which was true while the only kernel was the
            # host's; a kernel this job downloaded would have been described as the distribution's, and a
            # provenance field that is wrong is worse than one that is missing.
            "origin": args.kernel_origin or (
                "the host distribution's Linux kernel, copied into build/guest by tools/guest_image.py; not "
                "committed, not built by PC5, and not PS5 material"
            ),
        },
        "initramfs": {
            "path": str(gzipped),
            "bytes": gzipped.stat().st_size,
            "sha256": sha256_file(gzipped),
            "entries": [{"name": name, "mode": oct(mode), "bytes": len(payload)} for name, mode, payload, _ in parsed],
        },
        "init": {
            "source": str(SOURCE.relative_to(ROOT)),
            "source_sha256": sha256_file(SOURCE),
            "binary_sha256": sha256_file(init_binary),
            "binary_bytes": init_binary.stat().st_size,
            "compiler": " ".join(compiler_command(args.cc)),
            "compiler_version": (
                subprocess.run(compiler_command(args.cc) + ["--version"], capture_output=True, text=True,
                               check=False).stdout.splitlines()[0]
                if shutil.which(compiler_command(args.cc)[0]) else "unavailable"
            ),
        },
        "host": {
            "boot_id": host_boot_id(),
            "uname": host_identity()[0],
            "uname_source": host_identity()[1],
        },
        "qemu": {
            # Fixed explicitly instead of inheriting QEMU's host/version-dependent default. This is a generic
            # software-emulation profile only: its EPYC-Rome signature is not the PS5 APU's contract and cannot
            # reveal the genuine guest's unpublished requirements.
            "machine": QEMU_MACHINE,
            "accel": QEMU_ACCELERATOR,
            "cpu": QEMU_CPU_MODEL,
            "kernel": str(copied),
            "initrd": str(gzipped),
            # No nonce on the kernel command line. The first version put it there as well, which meant the
            # value the guest printed had two possible sources and only one of them was the image; the
            # compiled-in constant is now the only one, so a marker that matches proves the *binary* ran.
            "append": "console=ttyS0 8250.nr_uarts=1 panic=-1 rdinit=/init",
            "serial": str(out / "serial.log"),
        },
        "not_claimed": [
            "no boot is claimed by this file: an image that exists is not a guest that ran",
            "the kernel is a generic guest, not a PS5 component; nothing in this image is Sony material",
        ],
    }
    (out / "guest-evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    log(f"kernel {copied} {evidence['kernel']['bytes']} B sha256 {evidence['kernel']['sha256'][:16]}…")
    log(f"initramfs {gzipped} {evidence['initramfs']['bytes']} B sha256 {evidence['initramfs']['sha256'][:16]}…")
    log(f"expected marker line: {evidence['marker']['expected_line']}<guest boot id>")
    log(f"host boot id (must NOT be the one printed by the guest): {evidence['host']['boot_id']}")
    return EXIT_OK


def check(args: argparse.Namespace) -> int:
    out = Path(args.out)
    record = out / "guest-evidence.json"
    if not record.is_file():
        fail(f"{record} does not exist; there is nothing to verify", EXIT_NOT_TESTED)
    data = json.loads(record.read_text(encoding="utf-8"))
    problems = []
    qemu = data.get("qemu", {})
    if not isinstance(qemu, dict):
        problems.append("qemu: record value is not an object")
    else:
        for key, expected in (("machine", QEMU_MACHINE), ("accel", QEMU_ACCELERATOR), ("cpu", QEMU_CPU_MODEL)):
            if qemu.get(key) != expected:
                problems.append(f"qemu.{key}: expected the explicit generic profile {expected!r}")
    for field in ("path", "bytes", "sha256"):
        for part in ("kernel", "initramfs"):
            item = data[part]
            path = Path(item["path"])
            if not path.is_file():
                problems.append(f"{part}.{field}: {path} is missing")
                continue
            if field == "bytes" and path.stat().st_size != item["bytes"]:
                problems.append(f"{part}.bytes: record says {item['bytes']}, file is {path.stat().st_size}")
            if field == "sha256" and sha256_file(path) != item["sha256"]:
                problems.append(f"{part}.sha256: the file no longer matches its record")
    if problems:
        for problem in problems:
            print(f"guest-image: {problem}", file=sys.stderr)
        fail("the built image and its evidence disagree; rebuild rather than editing the record")
    log(f"guest image verified: {data['kernel']['bytes']} B kernel, "
        f"{data['initramfs']['bytes']} B initramfs, nonce {data['marker']['nonce']}")
    return EXIT_OK


def self_test(args: argparse.Namespace) -> int:
    """Run this tool's own logic without a kernel or an emulator, so it is testable anywhere.

    A tool that builds an image no host here can boot still owes a check of its own bytes, and the checks
    worth having are the ones that catch a silently-wrong archive: field order, 4-byte alignment, the device
    number for the serial node, the payload surviving gzip, and the nonce actually present in the compiled
    payload. The binary is executed natively only to check line format; any CPUID values from this self-test
    describe the build host, not a QEMU guest, and are never filed as guest evidence.
    """
    failures: list[str] = []
    payload = b"\x7fELF fake binary\n" * 3
    entries = [
        ("dev", DIR_MODE, b"", 0),
        ("dev/ttyS0", CHR_MODE, b"", (4 << 8) | 64),
        ("init", FILE_MODE, payload, 0),
    ]
    raw = cpio_newc(entries)
    try:
        parsed = read_cpio_newc(raw)
    except ValueError as exc:
        parsed = []
        failures.append(f"the archive this file wrote does not parse back: {exc}")
    if [entry[0] for entry in parsed] != ["dev", "dev/ttyS0", "init"]:
        failures.append(f"names came back as {[e[0] for e in parsed]}")
    if [entry[2] for entry in parsed][2] != payload:
        failures.append("the payload came back altered")
    if [entry[1] for entry in parsed][0] != DIR_MODE:
        failures.append(f"the directory mode came back as {oct([e[1] for e in parsed][0])}")
    if [entry[3] for entry in parsed][1] != ((4 << 8) | 64):
        failures.append("the device number for /dev/ttyS0 came back wrong")
    if len(raw) % 4:
        failures.append(f"the archive is {len(raw)} bytes, which is not 4-byte aligned")
    if b"070701" not in raw[:6]:
        failures.append("the archive does not start with the newc magic")

    # the gzip step is where an initramfs usually dies: the kernel only accepts the uncompressed or
    # gzip form, so the round trip has to survive both layers
    packed = gzip.compress(raw, mtime=0)
    if gzip.decompress(packed) != raw:
        failures.append("gzip did not round-trip")

    # the nonce has to reach the *binary*, not only the record: that is the whole marker-provenance argument
    compiled = None
    if shutil.which(compiler_command(args.cc)[0]) and SOURCE.is_file():
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            binary = build_init("selftest00000000", Path(tmp), args.cc)
            blob = binary.read_bytes()
            compiled = b"selftest00000000" in blob
            if not compiled:
                failures.append("the compiled payload does not contain its own nonce, so the marker "
                                "would not be a property of the image")
            # The payload is *meant* to stay alive — an init that exits makes the kernel panic, which would
            # turn a good boot into a crash — so this reads its three lines and then checks the process is
            # still there, rather than waiting for an exit that must not come.
            lines = read_lines(str(binary), 3, timeout=8.0)
            if len(lines) < 3:
                failures.append(f"the compiled payload printed {len(lines)} line(s), expected 3: {lines}")
            elif not lines[1].startswith("PC5-GUEST-CPUID nonce=selftest00000000 bootid="):
                failures.append(f"the second line is not the guest CPUID report: {lines[1]!r}")
            elif not re.search(r" vendor=[A-Za-z0-9_]{12} max_basic=[0-9a-f]{8} "
                               r"leaf1_eax=[0-9a-f]{8}", lines[1]):
                failures.append(f"the guest CPUID report is missing bounded, fixed-width register fields: {lines[1]!r}")
            elif not lines[2].startswith(f"{MARKER} nonce=selftest00000000 bootid="):
                failures.append(f"the third line is not the marker the backend looks for: {lines[2]!r}")
            elif MARKER in lines[0]:
                failures.append(f"the first line contains the completion marker, so it would complete the "
                                f"boot before the completion line exists: {lines[0]!r}")
            else:
                cpu_boot_id = re.search(r"bootid=([^ ]+)", lines[1])
                completion_boot_id = re.search(r"bootid=([^ ]+)", lines[2])
                if (cpu_boot_id is None or completion_boot_id is None
                        or cpu_boot_id.group(1) != completion_boot_id.group(1)):
                    failures.append("the guest CPUID and completion lines do not name the same kernel boot id")
    else:
        print("guest-image: self-test note: no compiler here, so the payload half was not exercised "
              "(recorded, not skipped silently)")

    if failures:
        for failure in failures:
            print(f"guest-image: self-test: {failure}", file=sys.stderr)
        return 1
    log(f"self-test OK: cpio round-trip {len(raw)} B, gzip round-trip {len(packed)} B, "
        f"nonce-in-binary={'yes' if compiled else 'not exercised'}")
    return EXIT_OK


def print_env(args: argparse.Namespace) -> int:
    """Emit shell assignments for the values a CI step needs, read out of the image's own record.

    Printed rather than re-derived by the workflow: the second place a path or a digest is written down is
    the second place it can disagree with the first, and this experiment has already had a run cancelled by
    a mismatch of that kind. The values come from `guest-evidence.json`, so what the backend is told and
    what the evidence tool judges are the same numbers by construction.
    """
    record = Path(args.out) / "guest-evidence.json"
    if not record.is_file():
        fail(f"{record} does not exist; build the image first", EXIT_NOT_TESTED)
    data = json.loads(record.read_text(encoding="utf-8"))
    emulator = os.environ.get("PC5_GUEST_QEMU", "qemu-system-x86_64")
    values = {
        "PC5_REAL_GUEST": "1",
        "PC5_GUEST_QEMU": emulator,
        "PC5_GUEST_KERNEL": data["kernel"]["path"],
        "PC5_GUEST_KERNEL_BYTES": data["kernel"]["bytes"],
        "PC5_GUEST_INITRD": data["initramfs"]["path"],
        "PC5_GUEST_INITRD_BYTES": data["initramfs"]["bytes"],
        "PC5_GUEST_INITRD_SHA256": data["initramfs"]["sha256"],
        "PC5_GUEST_APPEND": data["qemu"]["append"],
        "PC5_GUEST_MACHINE": data["qemu"]["machine"],
        "PC5_GUEST_ACCEL": data["qemu"]["accel"],
        "PC5_GUEST_CPU_MODEL": data["qemu"]["cpu"],
        "PC5_GUEST_SERIAL": data["qemu"]["serial"],
        "PC5_GUEST_NONCE": data["marker"]["nonce"],
        "PC5_GUEST_SHA256": data["kernel"]["sha256"],
        "PC5_GUEST_BACKEND_LOG": str(Path(args.out) / "backend.log"),
    }
    # only these are paths. The first version absolutized every value that did not start with `/`, which
    # silently rewrote the nonce and the digest into nonexistent filenames — a bug a test found by printing
    # the whole env block rather than by asserting one field of it.
    path_keys = {"PC5_GUEST_KERNEL", "PC5_GUEST_INITRD", "PC5_GUEST_SERIAL", "PC5_GUEST_BACKEND_LOG"}
    for name, value in values.items():
        # absolute, because the consumer is `dotnet test`, whose working directory is the test project's
        # output directory and not the repository root
        if name in path_keys and not str(value).startswith("/"):
            value = str((ROOT / str(value)).resolve())
        quoted = "'" + str(value).replace("'", "'\\''") + "'"
        print(f"export {name}={quoted}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(GUEST_DIR))
    parser.add_argument("--kernel", default=None, help="path to a distribution kernel (bzImage or ELF)")
    parser.add_argument("--nonce", default=None, help="16-hex run nonce; generated when omitted")
    parser.add_argument("--cc", default=os.environ.get("CC", "gcc"),
                        help="the compiler command; may be a prefix, e.g. \"zig cc -target …\"")
    parser.add_argument("--kernel-origin", default=None,
                        help="replace the record's kernel.origin sentence, for a kernel that this host did "
                             "not have installed (a CI job that downloaded one must say so)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true", help="the default action")
    mode.add_argument("--check", action="store_true", help="verify a previously built image against its record")
    mode.add_argument("--self-test", action="store_true", help="exercise this file's logic without a kernel")
    mode.add_argument("--identify-kernel", action="store_true",
                        help="print one JSON line naming the file given to --kernel, and exit 3 when "
                             "the builder itself could not name it")
    mode.add_argument("--print-env", action="store_true", help="print shell assignments for a built image")
    args = parser.parse_args(argv)

    if args.print_env:
        return print_env(args)
    if args.identify_kernel:
        return identify_kernel(args)
    if args.self_test:
        return self_test(args)
    if args.check:
        return check(args)
    return build(args)


if __name__ == "__main__":
    raise SystemExit(main())
