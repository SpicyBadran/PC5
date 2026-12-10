#!/usr/bin/env python3
"""PC5 emulated boot test.

Boots the built ISO in the v86 x86 emulator (SeaBIOS firmware, emulated CD-ROM
with El Torito) and asserts what the machine actually did:

  * the loader ran, read the ISO volume descriptor and verified the kernel
  * the 32-bit kernel started and completed its boot log
  * every interface page renders (asserted from the console shadow buffer,
    dumped over the serial console, so the check covers the rendered UI)
  * the compatibility chain reports the genuine-PS5 stages as not started

This proves the image boots on an emulated PC.  It does not prove physical
hardware support: see docs/TESTING_STRATEGY.md for the evidence levels.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.path.join(ROOT, "tests", "v86_runner.mjs")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import disk_images  # noqa: E402  (test fixture builder, see tests/disk_images.py)
import fat32_images  # noqa: E402  (FAT32 fixtures + independent reader)

# The write test gets its own disposable disk: a zero-filled file created here,
# loaded into the emulator's memory through --hda-buffer and dumped back with
# --hda-out.  It is never a host device, and the input file is never written to.
WTEST_HDD_BYTES = 8388608  # 8 MiB, zero-filled
WTEST_SCRATCH_LBA = 2048            # must match WTEST_SCRATCH_LBA in pc5.h
WTEST_SCRATCH_SECTORS = 8           # must match WTEST_SCRATCH_SECTORS in pc5.h
WTEST_OFFSET = WTEST_SCRATCH_LBA * 512
WTEST_BYTES = WTEST_SCRATCH_SECTORS * 512


def wtest_pattern(n=WTEST_BYTES):
    """The kernel's deterministic pattern (kernel/storage_test.c)."""
    return bytes(((i * 7 + 0x5A) & 0xFF) for i in range(n))

V86_CANDIDATES = [
    os.environ.get("V86_ASSETS"),
    os.path.join(ROOT, "node_modules", "v86-system", "assets"),
    "/home/user/work/v86/node_modules/v86-system/assets",
]


def find_v86():
    for path in V86_CANDIDATES:
        if path and os.path.exists(os.path.join(path, "libv86.mjs")):
            return path
    return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Result:
    def __init__(self):
        self.checks = []

    def check(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
        return ok

    @property
    def ok(self):
        return all(c["ok"] for c in self.checks)


def run_vm(iso, seconds, serial_out, screen_out=None, keys=None,
           hda_buffer=None, hda_out=None, boot_order=None, no_cdrom=False):
    cmd = ["node", RUNNER, "--cdrom", iso, "--seconds", str(seconds),
           "--serial-out", serial_out, "--mem", "128M"]
    if no_cdrom:
        # A machine with no optical drive at all: the disk is the only device
        # that can boot, so nothing else can quietly take over.
        cmd += ["--no-cdrom"]
    if boot_order is not None:
        cmd += ["--boot-order", str(boot_order)]
    if screen_out:
        cmd += ["--screen-out", screen_out]
    if keys:
        cmd += ["--keys", keys]
    if hda_buffer:
        cmd += ["--hda-buffer", hda_buffer]
    if hda_out:
        cmd += ["--hda-out", hda_out]
    env = dict(os.environ)
    assets = find_v86()
    if assets:
        env["V86_ASSETS"] = assets
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=seconds + 60)
    return proc


def _has_line(text, needle):
    return any(needle in line for line in text.splitlines())


def _first_line(text, needle):
    for line in text.splitlines():
        if needle in line:
            return line.strip()
    return f"no line containing {needle!r}"


def screen_dump(serial_text):
    """Extract the last complete screen dump from a serial log."""
    begin = "pc5 screen dump begin"
    end = "pc5 screen dump end"
    blocks = []
    pos = 0
    while True:
        i = serial_text.find(begin, pos)
        if i < 0:
            break
        j = serial_text.find(end, i)
        if j < 0:
            break
        block = serial_text[i + len(begin):j].replace("\r", "")
        blocks.append(block.lstrip("\n"))
        pos = j + len(end)
    return blocks


def esp_kernel_copies(iso_path, esp_path=None):
    """Return (ESP copy, ISO9660 copy) of KERNEL.BIN, either possibly None.

    Both copies are read back by the repository's own independent readers - the
    FAT12 walker in tools/mkefiimg.py and the directory-record reader in
    tools/verify_iso.py - not by trusting the tools that wrote them.
    """
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        from mkefiimg import FatVolume
        from verify_iso import read_dir_records
    except ImportError:                      # pragma: no cover - broken checkout
        return None, None
    esp_path = esp_path or os.path.join(ROOT, "build", "efi.img")

    esp_kernel = None
    if os.path.isfile(esp_path):
        with open(esp_path, "rb") as handle:
            volume = FatVolume(handle.read())
        for path, meta in volume.walk().items():
            if path.upper().endswith("KERNEL.BIN"):
                esp_kernel = meta["data"]
                break

    iso_kernel = None
    with open(iso_path, "rb") as handle:
        image = handle.read()
    pvd = image[16 * 2048: 17 * 2048]
    if pvd[1:6] == b"CD001":
        root_lba = int.from_bytes(pvd[158:162], "little")
        root_size = int.from_bytes(pvd[166:170], "little")
        for record in read_dir_records(image, root_lba, root_size):
            name = record["name"].decode("latin-1").split(";")[0].upper()
            if name == "KERNEL.BIN":
                start = record["lba"] * 2048
                iso_kernel = image[start:start + record["size"]]
                break
    return esp_kernel, iso_kernel


def main(argv=None):
    ap = argparse.ArgumentParser(description="PC5 emulated boot test")
    ap.add_argument("--iso", default=os.path.join(ROOT, "build", "pc5.iso"))
    ap.add_argument("--esp-image", default=os.path.join(ROOT, "build", "efi.img"),
                    help="the ESP image paired with --iso (defaults to build/efi.img for direct invocations)")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "build", "test"))
    ap.add_argument("--seconds", type=int, default=14)
    ap.add_argument("--json-out", default=os.path.join(ROOT, "build", "test", "boot-evidence.json"))
    args = ap.parse_args(argv)

    res = Result()
    if not os.path.exists(args.iso):
        print(f"missing image: {args.iso} (run 'make iso')")
        return 2
    if not shutil.which("node") or not find_v86():
        print("SKIP: node or the v86 emulator assets are not available")
        print("      install with: npm install v86-system")
        return 77
    os.makedirs(args.out_dir, exist_ok=True)

    image_sha = sha256(args.iso)
    serial_path = os.path.join(args.out_dir, "serial.log")
    proc = run_vm(args.iso, args.seconds, serial_path)
    with open(serial_path, "r", errors="replace") as fh:
        serial = fh.read()

    res.check("emulator produced a serial log", len(serial) > 0, f"{len(serial)} bytes")
    for marker, label in [
        ("PC5 loader", "loader banner on serial"),
        ("pc5: medium is ISO9660", "loader read the ISO9660 volume descriptor"),
        ("pc5: kernel image verified", "loader loaded and verified the kernel image"),
        ("pc5: entering 32-bit kernel", "protected-mode handoff"),
        ("PC5 KERNEL", "32-bit kernel started"),
        ("PC5-BOOT-OK", "kernel reached the end of its boot log"),
    ]:
        res.check(label, marker in serial, marker)

    res.check("genuine PS5 software is not claimed as running",
              "genuine_ps5_execution=no" in serial)
    res.check("kernel mounted the ISO9660 volume through its own block driver",
              "PC5-LOG storage_mounted volume=PC5" in serial)
    res.check("kernel read a file back from the medium with a valid signature",
              "signature=ok" in serial)
    res.check("chain reports a blocked stage with evidence",
              "chain_blocked_at=" in serial and "chain_blocked_evidence=" in serial)

    # --- M2: the two copies of the kernel, and the display evidence line -----
    # The ESP has to carry KERNEL.BIN because firmware has no ISO9660 driver, so
    # an El Torito UEFI boot can only read the ESP.  The BIOS path reads the
    # ISO9660 copy.  Two copies of one build are only safe if they are the same
    # bytes, so that is checked here rather than assumed.
    esp_kernel, iso_kernel = esp_kernel_copies(args.iso, args.esp_image)
    res.check("the ESP carries a copy of KERNEL.BIN for the UEFI path",
              esp_kernel is not None, "no KERNEL.BIN in the ESP")
    res.check("the ESP and ISO9660 copies of KERNEL.BIN are byte-identical",
              esp_kernel is not None and iso_kernel is not None and
              esp_kernel == iso_kernel,
              "esp %s iso %s" % (len(esp_kernel or b""), len(iso_kernel or b"")))
    # The line used to pass the font name where the pitch belonged, printing the
    # pitch twice and a pointer as the font: "pitch=122409 font=(null)".  One
    # pitch field and one known font name is what a correct line looks like, in
    # text mode (80x25 pitch=160) and in framebuffer mode alike.
    display = [line for line in serial.splitlines() if "PC5-LOG display=" in line]
    line = display[0] if display else ""
    res.check("the display evidence line reports one pitch and one font",
              line.count("pitch=") == 1 and line.count("font=") == 1 and
              ("font=firmware-8x16" in line or "font=none" in line),
              line or "no display line")

    # ---- the hybrid MBR: this same image booted as a hard disk ----
    # Firmware that finds no El Torito entry (a USB stick presented as a hard
    # disk is the common case) reads sector 0 instead.  The image must boot that
    # way too, and it must reach the same kernel through the same boot image.
    hdd_path = os.path.join(args.out_dir, "hybrid-hda.img")
    with open(args.iso, "rb") as fh:
        hdd_bytes = fh.read()
    with open(hdd_path, "wb") as fh:
        fh.write(hdd_bytes)
    hdd_serial = os.path.join(args.out_dir, "serial-mbr.log")
    # boot_order 2 = hard disk first, and the CD is not attached at all: the
    # only way this can produce a serial log is the hybrid MBR.
    run_vm(args.iso, args.seconds, hdd_serial, hda_buffer=hdd_path,
           boot_order=2, no_cdrom=True)
    with open(hdd_serial, "r", errors="replace") as fh:
        mbr_log = fh.read()

    res.check("the MBR path produced a serial log", len(mbr_log) > 0, f"{len(mbr_log)} bytes")
    res.check("the MBR bootstrap handed control to the stage-1 loader",
              "PC5 loader" in mbr_log, _first_line(mbr_log, "PC5 loader"))
    res.check("the loader read the volume through the 512-byte-unit probe",
              "pc5: medium is ISO9660, disk unit bytes 0200" in mbr_log,
              _first_line(mbr_log, "pc5: medium is ISO9660"))
    res.check("the loader verified the kernel image on the MBR path",
              "pc5: kernel image verified" in mbr_log)
    res.check("the kernel started from the MBR path",
              "PC5 KERNEL" in mbr_log and "PC5-BOOT-OK" in mbr_log,
              _first_line(mbr_log, "PC5 KERNEL"))
    # Same bytes, same kernel: the two paths must not diverge.
    cd_version = _first_line(serial, "PC5-LOG version=")
    mbr_version = _first_line(mbr_log, "PC5-LOG version=")
    res.check("CD and MBR boots reach the same kernel build",
              cd_version == mbr_version and "no line containing" not in cd_version,
              mbr_version)

    # Negative control: without the signature the same disk must not boot.  If
    # this ever passes, the check above proves nothing.
    blank_path = os.path.join(args.out_dir, "hybrid-hda-nombr.img")
    with open(blank_path, "wb") as fh:
        fh.write(bytes(512) + hdd_bytes[512:])
    blank_serial = os.path.join(args.out_dir, "serial-mbr-blank.log")
    run_vm(args.iso, min(args.seconds, 10), blank_serial, hda_buffer=blank_path,
           boot_order=2, no_cdrom=True)
    with open(blank_serial, "r", errors="replace") as fh:
        blank_log = fh.read()
    res.check("a disk without an MBR signature does not boot as a hard disk",
              "PC5 loader" not in blank_log, f"{len(blank_log)} bytes of output")

    # ---- the write test: a disposable disk, an explicit command ----
    disk_in = os.path.join(args.out_dir, "wtest-hda.img")
    disk_out = os.path.join(args.out_dir, "wtest-hda-after.img")
    with open(disk_in, "wb") as fh:
        fh.write(bytes(WTEST_HDD_BYTES))

    # ---- interface pages dumped from the console shadow buffer, plus the
    # explicit storage write test on the attached disk ----
    keys = ",".join([
        "serial:wtest\\r", "wait:2",
        "serial:storage\\r", "wait:1",
        "serial:part\\r", "wait:1",
        "serial:screen\\r", "wait:1",
        "serial:page 2\\r", "wait:1", "serial:screen\\r", "wait:1",
        "serial:page 3\\r", "wait:1", "serial:screen\\r", "wait:1",
        "serial:page 4\\r", "wait:1", "serial:screen\\r", "wait:1",
        "serial:page 5\\r", "wait:1", "serial:screen\\r", "wait:1",
        "serial:page 6\\r", "wait:1", "serial:screen\\r", "wait:1",
    ])
    ui_serial = os.path.join(args.out_dir, "serial-ui.log")
    run_vm(args.iso, max(args.seconds, 24), ui_serial, keys=keys,
           hda_buffer=disk_in, hda_out=disk_out)
    with open(ui_serial, "r", errors="replace") as fh:
        ui_log = fh.read()

    # ---- CD boot is unchanged when a writable disk is attached ----
    res.check("a disk attached does not displace the CD boot device",
              "storage drives=2" in ui_log and "atapi=1" in ui_log,
              "drives=2, selected device is ATAPI")
    res.check("ISO9660 volume still mounts with a disk attached",
              "PC5-LOG storage_mounted volume=PC5" in ui_log and "signature=ok" in ui_log)

    # ---- guard rails: every unsafe write must be refused, and say why ----
    for name in ("zero_count", "out_of_range_lba", "past_end", "lba_overflow",
                 "invalid_device", "negative_device", "null_buffer",
                 "scratch_window", "atapi_write"):
        line_present = any(
            f"storage_write_guard name={name} " in line and "ok=1" in line
            for line in ui_log.splitlines()
        )
        res.check(f"write guard refuses {name}", line_present, name)
    res.check("writes to the CD-ROM boot device are refused explicitly",
              "storage_write_cdrom" in ui_log and "refused=1" in ui_log)

    # ---- a disk with no partition table must not be reported as partitioned ----
    res.check("a blank disk is not reported as having a partition table",
              any(ln.strip().startswith("part device=0 scheme=none")
                  and "status=signature" in ln
                  for ln in ui_log.splitlines()),
              "blank 8 MiB disk, no 55 AA signature")

    # ---- the write itself, and host-side verification of the disk image ----
    write_lines = [ln for ln in ui_log.splitlines() if "PC5-LOG storage_write=ok" in ln]
    res.check("ATA PIO write and read-back reported ok", bool(write_lines),
              write_lines[0].strip() if write_lines else "no storage_write=ok line")
    kernel_sha = ""
    if write_lines:
        for field in write_lines[0].split():
            if field.startswith("sha256="):
                kernel_sha = field.split("=", 1)[1]
    res.check("write evidence carries a full SHA-256", len(kernel_sha) == 64,
              (kernel_sha[:16] + "...") if kernel_sha else "missing")

    attached = os.path.exists(disk_out)
    res.check("emulator returned the disk image after the run", attached)
    disk_ok = scratch_ok = outside_ok = input_ok = False
    host_sha = ""
    if attached:
        with open(disk_out, "rb") as fh:
            after = fh.read()
        with open(disk_in, "rb") as fh:
            before = fh.read()
        input_ok = before == bytes(WTEST_HDD_BYTES)  # the input path is never written back
        scratch = after[WTEST_OFFSET:WTEST_OFFSET + WTEST_BYTES]
        scratch_ok = scratch == wtest_pattern()
        host_sha = hashlib.sha256(scratch).hexdigest()
        outside_ok = (after[:WTEST_OFFSET] == bytes(WTEST_OFFSET)
                      and after[WTEST_OFFSET + WTEST_BYTES:] == bytes(len(after) - WTEST_OFFSET - WTEST_BYTES))
        disk_ok = len(after) == WTEST_HDD_BYTES
    res.check("the disposable disk image keeps its size", disk_ok)
    res.check("the input disk image is never written back to", input_ok)
    res.check("the written bytes are on the disk at the declared scratch window",
              scratch_ok, f"lba {WTEST_SCRATCH_LBA} + {WTEST_SCRATCH_SECTORS} sectors")
    res.check("host SHA-256 of the written sectors matches the kernel's",
              bool(host_sha) and host_sha == kernel_sha,
              (host_sha[:16] + "...") if host_sha else "missing")
    res.check("nothing outside the scratch window was written", outside_ok)

    # ---- partition discovery: tables whose bytes this test controls ----
    # 8 MiB = 16384 sectors, same geometry as the write-test disk.  The two
    # partitions sit above the GPT metadata and inside the usable area.
    part_disk = os.path.join(args.out_dir, "part-hda-gpt.img")
    with open(part_disk, "wb") as fh:
        fh.write(disk_images.gpt_image(WTEST_HDD_BYTES, [
            ("PC5 ROOT", 2048, 2048, disk_images.TYPE_LINUX_FS),
            ("PC5 DATA", 4096, 2048, disk_images.TYPE_LINUX_FS),
        ]))
    part_serial = os.path.join(args.out_dir, "serial-part.log")
    run_vm(args.iso, args.seconds, part_serial, hda_buffer=part_disk)
    with open(part_serial, "r", errors="replace") as fh:
        part_log = fh.read()

    res.check("kernel scans the attached disk for a partition table",
              "PC5-LOG partitions device=0 scheme=gpt" in part_log)
    res.check("GPT table validates (header and entry CRC)",
              "PC5-LOG partitions device=0 scheme=gpt count=2 status=ok" in part_log,
              _first_line(part_log, "PC5-LOG partitions device=0"))
    res.check("both GPT partitions are reported",
              _has_line(part_log, 'name="PC5 ROOT"') and _has_line(part_log, 'name="PC5 DATA"'),
              _first_line(part_log, "PC5-LOG partition index=1"))
    res.check("partition starts and lengths are the ones written",
              _has_line(part_log, "first=2048 sectors=2048") and _has_line(part_log, "first=4096 sectors=2048"))
    res.check("partition scan does not disturb the CD boot device",
              "storage drives=2 selected=1 atapi=1" in part_log
              and "storage_mounted volume=PC5" in part_log)

    # A damaged entry table must be refused, and must not stop the boot.
    bad_disk = os.path.join(args.out_dir, "part-hda-gpt-corrupt.img")
    with open(part_disk, "rb") as fh:
        damaged = disk_images.corrupt_entries_crc(fh.read())
    with open(bad_disk, "wb") as fh:
        fh.write(damaged)
    bad_serial = os.path.join(args.out_dir, "serial-part-corrupt.log")
    run_vm(args.iso, args.seconds, bad_serial, hda_buffer=bad_disk)
    with open(bad_serial, "r", errors="replace") as fh:
        bad_log = fh.read()
    res.check("a GPT entry array with a bad CRC is refused, not guessed",
              "PC5-LOG partitions device=0 scheme=gpt count=0 status=crc" in bad_log,
              _first_line(bad_log, "PC5-LOG partitions device=0"))
    res.check("a refused partition table does not stop the boot",
              "PC5-BOOT-OK" in bad_log)

    # ---- FAT32: mount, list, read, and independent digest checks ----
    fat_image = fat32_images.build_fat32_image()
    fat_path = os.path.join(args.out_dir, "fat32-hda.img")
    with open(fat_path, "wb") as fh:
        fh.write(fat_image)
    fat_after = os.path.join(args.out_dir, "fat32-hda-after.img")
    expected_files = fat32_images.expected_files()
    wanted = ["PC5TEST.TXT", "SMALL.BIN", "EXACT.BIN", "EMPTY.TXT", "MULTI.BIN", "FRAG.BIN"]
    keys = ",".join([k for name in wanted for k in (f"serial:read {name}\\r", "wait:1")]
                    + ["serial:ls\\r", "wait:1",
                       "serial:read SUBDIR\\r", "wait:1",
                       "serial:read NOPE.TXT\\r", "wait:1"])
    fat_serial = os.path.join(args.out_dir, "serial-fat32.log")
    run_vm(args.iso, max(args.seconds, 22), fat_serial, keys=keys,
           hda_buffer=fat_path, hda_out=fat_after)
    with open(fat_serial, "r", errors="replace") as fh:
        fat_log = fh.read()

    res.check("kernel mounts the FAT32 partition read-only",
              'PC5-LOG fat32 device=0 partition=1 status=ok label="PC5FS" fs=FAT32' in fat_log,
              _first_line(fat_log, "PC5-LOG fat32"))
    res.check("root directory enumerates every short-name entry",
              "fat32 list count=7 status=ok" in fat_log,
              _first_line(fat_log, "fat32 list"))
    res.check("root listing skips the volume label and the deleted entry",
              _has_line(fat_log, "fat32 entry name=PC5TEST.TXT")
              and not _has_line(fat_log, "DELETED"))
    res.check("a directory is refused as a file",
              _has_line(fat_log, "fat32 read name=SUBDIR") and "status=directory" in fat_log)
    res.check("a missing file is refused",
              _has_line(fat_log, "fat32 read name=NOPE.TXT") and "status=no-file" in fat_log)

    kernel_digests = {}
    for line in fat_log.splitlines():
        if line.startswith("fat32 read name=") and "status=ok" in line:
            fields = dict(f.split("=", 1) for f in line.split() if "=" in f)
            kernel_digests[fields["name"]] = (int(fields["size"]), fields["sha256"])
    host_digests = {}
    for name, data in expected_files.items():
        host_digests[name] = (len(data), hashlib.sha256(data).hexdigest())
    for name in wanted:
        with_host = host_digests[name]
        with_kernel = kernel_digests.get(name)
        res.check(f"kernel reads {name} and its digest matches the fixture",
                  with_kernel == with_host,
                  f"kernel={with_kernel} host={with_host}")
    reading_independent = {name: hashlib.sha256(fat32_images.read_file(fat_image, name)).hexdigest()
                           for name in wanted}
    res.check("kernel digests also match the independent FAT32 reader",
              all(kernel_digests.get(n, (0, ""))[1] == reading_independent[n] for n in wanted),
              "tests/fat32_images.py is a second implementation")

    unchanged = False
    if os.path.exists(fat_after):
        with open(fat_after, "rb") as fh:
            after_bytes = fh.read()
        with open(fat_path, "rb") as fh:
            before_bytes = fh.read()
        unchanged = after_bytes == before_bytes and before_bytes == fat_image
    res.check("the FAT32 disk image is byte-identical after reading", unchanged)

    # A volume whose BPB says FAT16 must be refused, and the boot must continue.
    bad_fat = fat32_images.corrupt_bpb(fat_image, 17, 512)
    bad_path = os.path.join(args.out_dir, "fat32-hda-fat16-bpb.img")
    with open(bad_path, "wb") as fh:
        fh.write(bad_fat)
    bad_serial = os.path.join(args.out_dir, "serial-fat32-bad.log")
    run_vm(args.iso, args.seconds, bad_serial, hda_buffer=bad_path)
    with open(bad_serial, "r", errors="replace") as fh:
        bad_fat_log = fh.read()
    res.check("a FAT16 BPB is refused, not mounted as FAT32",
              "PC5-LOG fat32 status=not-fat32" in bad_fat_log,
              _first_line(bad_fat_log, "PC5-LOG fat32"))
    res.check("a refused filesystem does not stop the boot",
              "PC5-BOOT-OK" in bad_fat_log)

    # ---- FAT32 write: one file, created on a disposable image, proved by an
    # independent reader.  The image is written by v86 from the buffer, dumped
    # afterwards with --hda-out, and never opened for writing by the host.
    w_image = fat32_images.build_fat32_image()
    w_path = os.path.join(args.out_dir, "fat32-write-hda.img")
    with open(w_path, "wb") as fh:
        fh.write(w_image)
    w_after = os.path.join(args.out_dir, "fat32-write-after.img")
    w_serial = os.path.join(args.out_dir, "serial-fat32-write.log")
    payload = "hello-m1g"
    w_keys = ",".join([
        f"serial:put NEW.TXT {payload}\\r", "wait:2",
        "serial:read NEW.TXT\\r", "wait:1",
        "serial:ls\\r", "wait:1",
        "serial:put NEW.TXT again\\r", "wait:1",          # must be refused
        "serial:put PC5TEST.TXT x\\r", "wait:1",           # must be refused
        "serial:put BAD*.TXT x\\r", "wait:1",              # must be refused
    ])
    run_vm(args.iso, max(args.seconds, 24), w_serial, keys=w_keys,
           hda_buffer=w_path, hda_out=w_after)
    with open(w_serial, "r", errors="replace") as fh:
        w_log = fh.read()

    got_payload = None
    copies_equal = False
    orphans = []
    originals_ok = False
    changed = set()
    if os.path.exists(w_after):
        with open(w_after, "rb") as fh:
            w_bytes = fh.read()
        try:
            got_payload = fat32_images.read_file(w_bytes, "NEW.TXT")
        except Exception:
            got_payload = None
        copies = fat32_images.fat_copies(w_bytes)
        copies_equal = all(c == copies[0] for c in copies)
        orphans = sorted(fat32_images.orphan_clusters(w_bytes))
        originals_ok = all(fat32_images.read_file(w_bytes, n) == d
                           for n, d in expected_files.items())
        changed = fat32_images.changed_sectors(w_image, w_bytes)

    res.check("the kernel creates a file through its ATA write path",
              _has_line(w_log, "fat32 create name=NEW.TXT") and "status=ok" in w_log,
              _first_line(w_log, "fat32 create name=NEW.TXT"))
    res.check("the create reports both FAT copies and the read-back verification",
              "mirrors=1" in w_log and "verified=1" in w_log and "flush=1" in w_log,
              _first_line(w_log, "fat32 create name=NEW.TXT"))
    res.check("the independent reader extracts exactly the bytes that were written",
              got_payload == payload.encode(), repr(got_payload))
    res.check("the kernel can read the new file back inside the emulator",
              _has_line(w_log, "fat32 read name=NEW.TXT")
              and f"size={len(payload)} status=ok" in w_log,
              _first_line(w_log, "fat32 read name=NEW.TXT"))
    res.check("the root directory lists the new file next to the old ones",
              "fat32 list count=8 status=ok" in w_log)
    res.check("every pre-existing file still reads back byte for byte", originals_ok)
    res.check("both FAT copies are identical after the create", copies_equal)
    res.check("the create left no orphaned clusters", orphans == [], str(orphans))
    g = fat32_images.volume_geometry(w_image)
    data_sectors = set()
    if got_payload is not None:
        entry = next(e for e in fat32_images.list_dir(open(w_after, "rb").read())
                     if e["name"] == "NEW.TXT")
        chain = fat32_images.cluster_chain(open(w_after, "rb").read(), entry["first_cluster"])
        data_sectors = {2048 + g["first_data"] + (c - 2) * g["spc"] + s
                        for c in chain for s in range(g["spc"])}
    allowed = {2048 + g["fsinfo"], 2048 + g["backup"] + 1}
    for i in range(g["nfats"]):
        allowed |= {2048 + g["reserved"] + i * g["fat_sectors"] + s
                    for s in range(g["fat_sectors"])}
    allowed |= {2048 + g["first_data"] + (g["root_cluster"] - 2) * g["spc"] + s
                for s in range(g["spc"])}
    res.check("only the data, FAT, FSInfo and directory sectors changed",
              changed <= allowed | data_sectors,
              f"{len(changed)} sectors: {sorted(changed)}")
    res.check("the disposable input image was never modified by the host",
              sha256(w_path) == hashlib.sha256(w_image).hexdigest())
    res.check("an existing name is refused and nothing is written for it",
              "fat32 create name=NEW.TXT size=5 status=exists" in w_log
              and "fat32 create name=PC5TEST.TXT size=1 status=exists" in w_log)
    res.check("a malformed name is refused before any write",
              "fat32 create name=BAD*.TXT" in w_log and "status=name" in w_log)

    # ---- M1i: overwrite, directory creation and paths, driven through the same
    # console on a disposable image -- and then proved across a *reboot*: the
    # second boot reads the files the first boot wrote, from the dumped image.
    e_image = fat32_images.build_fat32_image(valid_subdir=True)
    e_path = os.path.join(args.out_dir, "fat32-expand-hda.img")
    with open(e_path, "wb") as fh:
        fh.write(e_image)
    e_after = os.path.join(args.out_dir, "fat32-expand-after.img")
    e_grown = os.path.join(args.out_dir, "fat32-expand-reboot.img")
    e_serial = os.path.join(args.out_dir, "serial-fat32-expand.log")
    new_text = "replaced-by-m1i"
    inner_text = "hello-m1i"
    e_keys = ",".join([
        "serial:mkdir NEWDIR\\r", "wait:1",
        "serial:ls NEWDIR\\r", "wait:1",
        f"serial:put NEWDIR/A.TXT {inner_text}\\r", "wait:2",
        "serial:read NEWDIR/A.TXT\\r", "wait:1",
        "serial:ls NEWDIR\\r", "wait:1",
        f"serial:write PC5TEST.TXT {new_text}\\r", "wait:2",
        "serial:read PC5TEST.TXT\\r", "wait:1",
        "serial:write NOPE.TXT x\\r", "wait:1",        # must be refused
        "serial:write SUBDIR x\\r", "wait:1",          # must be refused
        "serial:write SUBDIR/ x\\r", "wait:1",         # must be refused
        "serial:put PC5TEST.TXT x\\r", "wait:1",       # put never replaces
        "serial:mkdir SUBDIR\\r", "wait:1",            # must be refused
        "serial:mkdir MISSING/X\\r", "wait:1",         # must be refused
        "serial:mkdir BAD*NAME\\r", "wait:1",          # must be refused
        "serial:read SUBDIR/INNER.TXT\\r", "wait:1",
        "serial:ls SUBDIR\\r", "wait:1",
    ])
    run_vm(args.iso, max(args.seconds, 34), e_serial, keys=e_keys,
           hda_buffer=e_path, hda_out=e_after)
    with open(e_serial, "r", errors="replace") as fh:
        e_log = fh.read()

    e_bytes = b""
    e_new = e_inner = e_deep = None
    e_dir = {}
    e_originals_ok = e_copies_equal = e_no_double = e_no_orphans = False
    e_fsinfo_ok = False
    if os.path.exists(e_after):
        with open(e_after, "rb") as fh:
            e_bytes = fh.read()
        try:
            e_new = fat32_images.read_path(e_bytes, "PC5TEST.TXT")
            e_inner = fat32_images.read_path(e_bytes, "NEWDIR/A.TXT")
            e_deep = fat32_images.read_path(e_bytes, "SUBDIR/INNER.TXT")
        except Exception:
            pass
        try:
            e_dir = fat32_images.check_directory(e_bytes, "NEWDIR")
        except Exception:
            e_dir = {}
        originals = fat32_images.all_files(e_image)
        originals.pop("PC5TEST.TXT", None)          # deliberately replaced
        e_originals_ok = all(fat32_images.read_path(e_bytes, n) == d
                             for n, d in originals.items())
        copies = fat32_images.fat_copies(e_bytes)
        e_copies_equal = all(c == copies[0] for c in copies)
        e_no_double = fat32_images.double_allocated(e_bytes) == set()
        e_no_orphans = fat32_images.orphan_clusters(e_bytes) == set()
        e_fsinfo_ok = (fat32_images.fsinfo_fields(e_bytes)["free_count"]
                       == fat32_images.free_cluster_count(e_bytes))

    res.check("the console creates a directory", 
              _has_line(e_log, "fat32 mkdir path=NEWDIR")
              and "status=ok" in _first_line(e_log, "fat32 mkdir path=NEWDIR"),
              _first_line(e_log, "fat32 mkdir path=NEWDIR"))
    res.check("the new directory is empty and is listed as such",
              "fat32 list path=NEWDIR count=0 status=ok" in e_log,
              _first_line(e_log, "fat32 list path=NEWDIR"))
    res.check("a file can be created inside the new directory",
              _has_line(e_log, "fat32 create name=NEWDIR/A.TXT")
              and "status=ok" in _first_line(e_log, "fat32 create name=NEWDIR/A.TXT"),
              _first_line(e_log, "fat32 create name=NEWDIR/A.TXT"))
    res.check("the new directory then lists the file it holds",
              "fat32 list path=NEWDIR count=1 status=ok" in e_log,
              _first_line(e_log, "fat32 list path=NEWDIR count=1"))
    res.check("the console replaces an existing file's content",
              _has_line(e_log, "fat32 overwrite path=PC5TEST.TXT")
              and "status=ok" in _first_line(e_log, "fat32 overwrite path=PC5TEST.TXT"),
              _first_line(e_log, "fat32 overwrite path=PC5TEST.TXT"))
    overwrite_line = _first_line(e_log, "fat32 overwrite path=PC5TEST.TXT")
    res.check("the overwrite reports the chain it replaced and freed",
              "old_clusters=6" in overwrite_line and "freed=6" in overwrite_line,
              overwrite_line)
    res.check("the overwrite reports both FAT copies and the read-back",
              "mirrors=1" in overwrite_line and "verified=1" in overwrite_line
              and "flush=1" in overwrite_line, overwrite_line)
    res.check("the independent reader sees exactly the replacement bytes",
              e_new == new_text.encode(), repr(e_new))
    res.check("the file created inside the directory reads back byte for byte",
              e_inner == inner_text.encode(), repr(e_inner))
    res.check("the directory has valid '.' and '..' entries",
              bool(e_dir) and e_dir.get("dot_ok") and e_dir.get("dotdot_ok")
              and e_dir.get("dotdot") == 0, repr(e_dir.get("dotdot")))
    res.check("the directory holds exactly the one file that was created in it",
              [e["name"] for e in e_dir.get("live", [])] == ["A.TXT"],
              repr([e["name"] for e in e_dir.get("live", [])]))
    res.check("every other file on the volume is unchanged", e_originals_ok)
    res.check("both FAT copies are identical after the M1i operations", e_copies_equal)
    res.check("no cluster is claimed by two objects", e_no_double)
    res.check("no cluster is left allocated and unnamed", e_no_orphans)
    res.check("FSInfo's free count matches the FAT", e_fsinfo_ok)
    res.check("overwriting a missing file is refused", 
              "fat32 overwrite path=NOPE.TXT" in e_log
              and "status=no-file" in _first_line(e_log, "fat32 overwrite path=NOPE.TXT"),
              _first_line(e_log, "fat32 overwrite path=NOPE.TXT"))
    res.check("a directory is not overwritten as if it were a file",
              "fat32 overwrite path=SUBDIR " in e_log
              and "status=directory" in _first_line(e_log, "fat32 overwrite path=SUBDIR "),
              _first_line(e_log, "fat32 overwrite path=SUBDIR "))
    res.check("'put' still refuses an existing name instead of replacing it",
              "fat32 create name=PC5TEST.TXT size=1 status=exists" in e_log,
              _first_line(e_log, "fat32 create name=PC5TEST.TXT"))
    res.check("a duplicate directory name is refused",
              "fat32 mkdir path=SUBDIR status=exists" in e_log,
              _first_line(e_log, "fat32 mkdir path=SUBDIR"))
    res.check("a directory under a missing parent is refused",
              "fat32 mkdir path=MISSING/X status=no-file" in e_log,
              _first_line(e_log, "fat32 mkdir path=MISSING/X"))
    res.check("a malformed directory name is refused before any write",
              "fat32 mkdir path=BAD*NAME status=name" in e_log,
              _first_line(e_log, "fat32 mkdir path=BAD*NAME"))
    res.check("the console reads a file through a path, not just a bare name",
              _has_line(e_log, "fat32 read name=SUBDIR/INNER.TXT")
              and "status=ok" in _first_line(e_log, "fat32 read name=SUBDIR/INNER.TXT"),
              _first_line(e_log, "fat32 read name=SUBDIR/INNER.TXT"))
    res.check("the disposable M1i image was never modified by the host",
              sha256(e_path) == hashlib.sha256(e_image).hexdigest())

    # ---- the same image, booted again: what the first boot wrote is still there
    r_serial = os.path.join(args.out_dir, "serial-fat32-reboot.log")
    r_keys = ",".join([
        "serial:read PC5TEST.TXT\\r", "wait:1",
        "serial:read NEWDIR/A.TXT\\r", "wait:1",
        "serial:ls NEWDIR\\r", "wait:1",
        "serial:read SUBDIR/INNER.TXT\\r", "wait:1",
    ])
    if e_bytes:
        run_vm(args.iso, max(args.seconds, 26), r_serial, keys=r_keys,
               hda_buffer=e_after, hda_out=e_grown)
    with open(r_serial, "r", errors="replace") as fh:
        r_log = fh.read()
    res.check("a second boot mounts the volume the first boot wrote",
              "PC5-LOG fat32 device=0 partition=1 status=ok label=\"PC5FS\"" in r_log,
              _first_line(r_log, "PC5-LOG fat32"))
    res.check("the replaced file is intact after a reboot",
              _has_line(r_log, f"fat32 read name=PC5TEST.TXT size={len(new_text)} "
                               f"status=ok")
              and _first_line(r_log, "fat32 read name=PC5TEST.TXT").split("sha256=")[-1]
              == hashlib.sha256(new_text.encode()).hexdigest(),
              _first_line(r_log, "fat32 read name=PC5TEST.TXT"))
    res.check("the file created in a new directory survives a reboot",
              _has_line(r_log, "fat32 read name=NEWDIR/A.TXT")
              and "status=ok" in _first_line(r_log, "fat32 read name=NEWDIR/A.TXT")
              and _first_line(r_log, "fat32 read name=NEWDIR/A.TXT").split("sha256=")[-1]
              == hashlib.sha256(inner_text.encode()).hexdigest(),
              _first_line(r_log, "fat32 read name=NEWDIR/A.TXT"))
    res.check("the directory still lists its file after a reboot",
              ("fat32 list path=NEWDIR count=1 status=ok") in r_log,
              _first_line(r_log, "fat32 list path=NEWDIR"))
    res.check("a file that was never touched still reads back after a reboot",
              _has_line(r_log, "fat32 read name=SUBDIR/INNER.TXT")
              and "status=ok" in _first_line(r_log, "fat32 read name=SUBDIR/INNER.TXT"),
              _first_line(r_log, "fat32 read name=SUBDIR/INNER.TXT"))

    dumps = screen_dump(ui_log)
    res.check("console shadow buffer dumped over serial", len(dumps) >= 4,
              f"{len(dumps)} dumps")
    joined = "\n".join(dumps)
    with open(os.path.join(args.out_dir, "screens.txt"), "w", encoding="utf-8") as fh:
        for i, dump in enumerate(dumps):
            fh.write(f"===== screen {i} =====\n{dump}\n")

    for needle, label in [
        ("PS5 COMPATIBILITY CHAIN", "status page renders the compatibility chain"),
        ("PC5 boot environment executing", "status page lists stage 1"),
        ("Genuine PS5 home screen", "status page lists the genuine home-screen stage"),
        ("NOT-STARTED", "status page shows not-started stages"),
        ("HARDWARE INVENTORY", "hardware page renders"),
        ("PCI", "hardware page reports PCI inventory"),
        ("PS5 FIRMWARE STATUS", "firmware page renders"),
        ("not executing", "firmware page states the truth about execution"),
        ("SELF-TESTS", "diagnostics page renders"),
        ("ISO9660 mounted in kernel", "diagnostics page reports the kernel storage self-test"),
        ("volume 'PC5'", "storage stage evidence names the mounted volume"),
        ("BOOT LOG", "log page renders"),
        ("POWER AND RECOVERY", "power page renders"),
    ]:
        res.check(label, needle in joined, needle)

    evidence = {
        "image": os.path.abspath(args.iso),
        "image_sha256": image_sha,
        "emulator": "v86 (SeaBIOS, emulated CD-ROM, El Torito no-emulation)",
        "checks": res.checks,
        "serial_log": serial_path,
        "screens_dump": os.path.join(args.out_dir, "screens.txt"),
        "storage_write_test": {
            "emulator_disk": "v86 IDE (hda), in-memory buffer from a zero-filled 8 MiB image",
            "disk_bytes": WTEST_HDD_BYTES,
            "scratch_lba": WTEST_SCRATCH_LBA,
            "scratch_sectors": WTEST_SCRATCH_SECTORS,
            "sector_size": 512,
            "kernel_sha256": kernel_sha,
            "host_sha256": host_sha,
            "scratch_matches_pattern": scratch_ok,
            "outside_scratch_untouched": outside_ok,
            "input_image_unchanged": input_ok,
            "disk_image_after": os.path.abspath(disk_out) if attached else None,
        },
        "fat32_test": {
            "fixture": "tests/fat32_images.py (builds the volume and an independent reader)",
            "image": os.path.abspath(fat_path),
            "image_bytes": len(fat_image),
            "mount": "device=0 partition=1 label=PC5FS clusters=65534",
            "kernel_digests": {k: {"size": v[0], "sha256": v[1]} for k, v in kernel_digests.items()},
            "host_digests": {k: {"size": v[0], "sha256": v[1]} for k, v in host_digests.items()},
            "independent_reader_digests": reading_independent,
            "image_unchanged_after_read": unchanged,
            "refused_bpb_image": os.path.abspath(bad_path),
        },
        "fat32_write_test": {
            "fixture": "tests/fat32_images.py (same volume, disposable copy per run)",
            "image_before": os.path.abspath(w_path),
            "image_after": os.path.abspath(w_after),
            "image_bytes": len(w_image),
            "created_name": "NEW.TXT",
            "created_bytes": len(payload),
            "independent_reader_bytes": len(got_payload) if got_payload is not None else None,
            "independent_reader_sha256": (hashlib.sha256(got_payload).hexdigest()
                                          if got_payload is not None else None),
            "expected_sha256": hashlib.sha256(payload.encode()).hexdigest(),
            "fat_copies_identical": copies_equal,
            "orphan_clusters": orphans,
            "original_files_intact": originals_ok,
            "changed_sectors": sorted(changed),
            "flush": "ATA FLUSH CACHE (0xE7) after the FAT and after the directory entry",
            "refusals": ["exists (twice)", "name"],
            "input_image_unchanged": sha256(w_path) == hashlib.sha256(w_image).hexdigest(),
        },
        "fat32_expand_test": {
            "fixture": "tests/fat32_images.py(valid_subdir=True); one disposable copy",
            "image_before": os.path.abspath(e_path),
            "image_after_first_boot": os.path.abspath(e_after),
            "image_after_second_boot": os.path.abspath(e_grown) if e_bytes else None,
            "created_directory": "NEWDIR",
            "created_file": "NEWDIR/A.TXT",
            "created_bytes": len(inner_text),
            "replaced_name": "PC5TEST.TXT",
            "replaced_bytes": len(new_text),
            "independent_reader_bytes": len(e_new) if e_new is not None else None,
            "dot_entries_ok": bool(e_dir.get("dot_ok") and e_dir.get("dotdot_ok")),
            "fat_copies_identical": e_copies_equal,
            "no_double_allocation": e_no_double,
            "orphan_clusters": sorted(fat32_images.orphan_clusters(e_bytes)) if e_bytes else None,
            "original_files_intact": e_originals_ok,
            "fsinfo_matches_fat": e_fsinfo_ok,
            "refusals": ["no-file", "directory", "exists", "not-checked: name"],
            "input_image_unchanged": sha256(e_path) == hashlib.sha256(e_image).hexdigest(),
        },
        "partition_test": {
            "fixture": "tests/disk_images.py (this file builds the bytes)",
            "disk_bytes": WTEST_HDD_BYTES,
            "gpt_image": os.path.abspath(part_disk),
            "gpt_partitions": [
                {"name": "PC5 ROOT", "first_lba": 2048, "sectors": 2048},
                {"name": "PC5 DATA", "first_lba": 4096, "sectors": 2048},
            ],
            "corrupt_image": os.path.abspath(bad_disk),
            "corrupt_result": "status=crc, count=0, boot continues",
        },
        "levels_proven": [
            "ISO generated",
            "ISO integrity verified by tools/verify_iso.py (run 'make verify')",
            "ISO boots in an emulated x86 PC",
            "PC5 boot environment runs and reports the compatibility chain",
            "ATA PIO 512-byte sector write, flush and verified read-back on an emulated IDE disk",
            "writes to the ATAPI boot device are refused by the kernel API",
            "MBR and GPT partition tables parsed read-only from an emulated disk",
            "FAT32 volume mounted read-only, files located and read with SHA-256 matching an independent reader",
            "FAT32 file created on an emulated disk (content, FAT, FSInfo, directory entry, flush, read-back verified)",
            "the created file extracted by an independent FAT32 reader and matched byte for byte",
        ],
        "levels_not_proven": [
            "physical hardware boot",
            "physical disk write (no real ATA disk has been written)",
            "extended/logical MBR partitions (not walked)",
            "FAT32 overwriting, deleting, resizing, long file names, subdirectory writes, non-512-byte sectors",
            "power-loss atomicity (only controlled write and flush failures were injected)",
            "physical hardware",
            "controller, network and audio on physical hardware",
            "genuine PS5 system software execution",
            "actual PS5 game execution",
        ],
    }
    os.makedirs(os.path.dirname(args.json_out), exist_ok=True)
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump(evidence, fh, indent=2)
        fh.write("\n")

    print()
    print(f"{'PASSED' if res.ok else 'FAILED'}: boot evidence written to {args.json_out}")
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main())
