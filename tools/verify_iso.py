#!/usr/bin/env python3
"""Independent ISO9660 / El Torito verifier for PC5 images.

This parses the image from scratch (it shares no code with tools/mkiso.py) and
checks the things that make the difference between "a file with .iso on the
end" and a medium a firmware will boot:

  * ISO9660 primary volume descriptor, block size and volume size
  * the boot record volume descriptor and the El Torito boot catalog,
    including the validation-entry checksum
  * both El Torito sections: platform 0x00 (BIOS) and, when present, the
    platform 0xEF (UEFI) section with its FAT image
  * the boot image entry (load segment, virtual sector count, media type)
  * the UEFI boot image: FAT12/16 boot sector, the ESP directory tree, and a
    PE32+ application at \EFI\BOOT\BOOTX64.EFI with machine x86-64 and
    subsystem 10 (EFI application)
  * the PC5 boot descriptor inside the boot image, including its CRC32
  * that the descriptor's kernel geometry matches the KERNEL.BIN directory
    record, that the kernel signature is present at its extent, and that the
    bytes match the recorded SHA-256

Exit status is 0 only when every check passes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eltorito  # noqa: E402  the boot-catalog law, shared with tools/iso_manifest.py

SECTOR = 2048


def u32le(b, off):
    return struct.unpack_from("<I", b, off)[0]


def u32be(b, off):
    return struct.unpack_from(">I", b, off)[0]


def read_both32(b, off):
    """Read a 7.3.3 field and refuse it unless both copies agree."""
    little = struct.unpack_from("<I", b, off)[0]
    big = struct.unpack_from(">I", b, off + 4)[0]
    return little if little == big else -1


def u16le(b, off):
    return struct.unpack_from("<H", b, off)[0]


class Report:
    def __init__(self):
        self.checks = []
        self.data = {}

    def check(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return ok

    @property
    def ok(self):
        return all(c["ok"] for c in self.checks)

    @property
    def failures(self):
        return [c for c in self.checks if not c["ok"]]


def _fat_geometry(fat):
    """Parse a FAT12/FAT16 boot sector (512-byte sectors only)."""
    if len(fat) < 512 or fat[510:512] != b"\x55\xaa":
        return None
    geo = {
        "bytes_per_sector": u16le(fat, 11),
        "sectors_per_cluster": fat[13],
        "reserved": u16le(fat, 14),
        "num_fats": fat[16],
        "root_entries": u16le(fat, 17),
        "total": u16le(fat, 19) or u32le(fat, 32),
        "fat_sectors": u16le(fat, 22),
    }
    if geo["bytes_per_sector"] != 512 or geo["sectors_per_cluster"] == 0:
        return None
    geo["root_dir_sectors"] = (geo["root_entries"] * 32 + 511) // 512
    geo["first_data"] = (geo["reserved"] + geo["num_fats"] * geo["fat_sectors"]
                         + geo["root_dir_sectors"])
    if geo["first_data"] * 512 > len(fat):
        return None
    return geo


def _fat_entries(blob):
    out = []
    for off in range(0, len(blob) - 31, 32):
        raw = blob[off : off + 32]
        if raw[0] == 0x00:
            break
        out.append({
            "name": bytes(raw[0:8]).decode("latin-1").rstrip(),
            "ext": bytes(raw[8:11]).decode("latin-1").rstrip(),
            "attr": raw[11],
            "cluster": u16le(raw, 26),
            "size": u32le(raw, 28),
        })
    return out


def _fat_read(fat, geo, cluster, size):
    """Follow a FAT12/FAT16 cluster chain and return `size` bytes.

    `size` of 0 means "the whole chain", which is how directories are read.
    """
    per = geo["sectors_per_cluster"] * 512
    fat_start = geo["reserved"] * 512
    out = bytearray()
    seen = set()
    while cluster >= 2 and cluster not in seen:
        seen.add(cluster)
        start = (geo["first_data"] + (cluster - 2) * geo["sectors_per_cluster"]) * 512
        out += fat[start : start + per]
        entry_off = cluster + cluster // 2
        if entry_off + 2 > geo["fat_sectors"] * 512:
            return None
        value = u16le(fat, fat_start + entry_off)
        value = (value >> 4) if cluster & 1 else (value & 0xFFF)
        cluster = 0 if value >= 0xFF8 else value
    if size == 0:
        return bytes(out)
    if len(out) < size:
        return None
    return bytes(out[:size])


def _file_digest(path):
    """{"bytes", "sha256"} for a file, or None if it cannot be read.

    A missing expectation is reported by the caller as a failed check rather than
    raising: `make verify` on a tree where the 64-bit kernel was never built should
    say "the built file is not there", not print a traceback.
    """
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
    except OSError:
        return None
    return {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}


def verify_esp(rep, fat, expectations=None):
    """Check the El Torito UEFI image the way firmware would mount it."""
    geo = _fat_geometry(fat)
    if not rep.check("UEFI image has a valid FAT boot sector", geo is not None):
        return
    cluster_bytes = geo["sectors_per_cluster"] * 512
    clusters = (geo["total"] - geo["first_data"]) // geo["sectors_per_cluster"]
    bits = 12 if clusters + 2 < 4085 else 16
    rep.check("UEFI image is FAT12 or FAT16 (El Torito bootable form)",
              bits in (12, 16), f"{clusters} clusters -> FAT{bits}")
    rep.data["uefi_fat"] = {"fat_bits": bits, "clusters": clusters,
                            "cluster_bytes": cluster_bytes,
                            "sectors_per_cluster": geo["sectors_per_cluster"]}

    root_off = (geo["reserved"] + geo["num_fats"] * geo["fat_sectors"]) * 512
    root_blob = fat[root_off : root_off + geo["root_dir_sectors"] * 512]
    root_entries = _fat_entries(root_blob)
    rep.data["uefi_root"] = [e["name"] + ("." + e["ext"] if e["ext"] else "")
                             for e in root_entries if e["attr"] != 0x08]
    efi = next((e for e in root_entries if e["name"] == "EFI" and e["attr"] & 0x10), None)
    if not rep.check("ESP root directory contains EFI/", efi is not None):
        return

    boot = None
    current = efi
    for want in ("BOOT", "BOOTX64"):
        if current is None:
            break
        blob = _fat_read(fat, geo, current["cluster"], 0)
        if blob is None:
            rep.check(f"ESP directory {want} is readable", False)
            return
        entries = _fat_entries(blob)
        match = next((e for e in entries if e["name"] == want), None)
        if want == "BOOT":
            if not rep.check("ESP contains EFI/BOOT", match is not None and match["attr"] & 0x10):
                return
            current = match
        else:
            if not rep.check("ESP contains EFI/BOOT/BOOTX64.EFI",
                             match is not None and not (match["attr"] & 0x10)):
                return
            boot = match

    data = _fat_read(fat, geo, boot["cluster"], boot["size"])
    if not rep.check("BOOTX64.EFI content is readable through the FAT chain",
                     data is not None and len(data) == boot["size"],
                     f"{boot['size']} bytes"):
        return
    rep.data["uefi_app"] = {"bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest()}

    # Every other file the loader will look for, by content.  This is the part the
    # verifier used to skip: it read the ESP's *structure* (a mountable FAT, a valid
    # PE header) and stopped, so an image whose KERNEL64.BIN or whose loader bytes had
    # been swapped stayed green unless `--info` was supplied -- and `--info` is a
    # provenance check, not a content check: it compares the finished image against a
    # record the same build wrote, so an ESP corrupted *before* that record exists
    # passes it while naming nothing.  Structure says "firmware could read this"; the
    # whole-image digest says "this is the image the build made"; only these hashes say
    # "this is the artifact the gates executed".  Tested both ways in
    # tests/test_release_esp.py, including the case the digest cannot see.
    esp_files = {}
    # The blobs too, because "is this a valid kernel image" is a question about bytes and a
    # digest cannot answer it.  Held only for the duration of this function.
    esp_blobs = {}
    for entry in root_entries:
        if entry["attr"] & 0x18 or not entry["size"]:
            continue
        name = entry["name"] + ("." + entry["ext"] if entry["ext"] else "")
        blob = _fat_read(fat, geo, entry["cluster"], entry["size"])
        if blob is None or len(blob) != entry["size"]:
            rep.check(f"ESP file {name} is readable through the FAT chain", False)
            continue
        esp_files[name] = {"bytes": len(blob),
                           "sha256": hashlib.sha256(blob).hexdigest()}
        esp_blobs[name] = blob
    rep.data["uefi_files"] = esp_files

    # The 64-bit kernel image, judged by its own format rather than by its name.
    #
    # `--info` compares the finished ESP against a record this build wrote, and the digests
    # above compare it against the files the gates executed; neither says the kernel *image*
    # is a kernel image.  A release whose `KERNEL64.BIN` had been stamped by an older tool,
    # or whose header had been edited after the fact, was byte-for-byte "the file we built"
    # and still unbootable -- the loader would refuse it, and nobody would have known until a
    # machine tried to start.  So the verifier reads the header out of the bytes inside the
    # ISO and applies the same rules the loader applies, using the loader's own format tool:
    # the declared length, the entry point inside the image, both checksums.  A file that
    # fails here is refused by a boot too, and the two verdicts cannot drift apart
    # (`tests/test_kimage64.py` cross-runs them over the same corpus).
    for name, blob in sorted(esp_blobs.items()):
        if name.upper() != "KERNEL64.BIN":
            continue
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import kimage64  # noqa: E402  (path set above)
            refusal, fields = kimage64.verify(blob)
        except ImportError as exc:                       # a tree without the tool is a bug
            rep.check("the kernel image format is checkable in this tree", False, str(exc))
            continue
        rep.data["kernel64_image"] = {k: (v.hex() if isinstance(v, bytes) else v)
                                      for k, v in fields.items() if k != "magic"}
        rep.data["kernel64_image"]["sha256"] = esp_files[name]["sha256"]
        rep.check("KERNEL64.BIN in the ISO is a valid PC5 64-bit kernel image",
                  refusal is None,
                  "refused as %s: %s" % (refusal, fields) if refusal else
                  "v%s, %s bytes, entry %#x, .bss %s bytes, payload checksum verified"
                  % (fields["header_version"], fields["image_size"], fields["entry_offset"],
                     fields["bss_size"]))
    # Content identity against the files the build gated.  `expectations` is
    # {"loader": path, "files": {NAME: path}}; each entry is a separate check, so a
    # report says which promise broke rather than only that one did.
    expectations = expectations or {}
    loader_path = expectations.get("loader")
    if loader_path:
        want = _file_digest(loader_path)
        rep.check("ESP loader is byte-identical to " + os.path.basename(loader_path),
                  want is not None and want["sha256"] == rep.data["uefi_app"]["sha256"]
                  and want["bytes"] == rep.data["uefi_app"]["bytes"],
                  "in-iso %s B %s  built %s B %s"
                  % (rep.data["uefi_app"]["bytes"], rep.data["uefi_app"]["sha256"][:12],
                     want["bytes"] if want else "?",
                     want["sha256"][:12] if want else "?"))
    for name, path in sorted((expectations.get("files") or {}).items()):
        # FAT stores names upper-cased; accept either spelling so a request that is
        # right about the content and wrong about the case still checks the content.
        got = esp_files.get(name) or esp_files.get(name.upper())
        want = _file_digest(path)
        if got is None:
            rep.check(f"ESP carries {name} (the loader reads it from here)", False,
                      "present: " + (", ".join(sorted(esp_files)) or "empty"))
            continue
        rep.check(f"ESP {name} is byte-identical to {os.path.basename(path)}",
                  want is not None and want["sha256"] == got["sha256"],
                  "in-iso %s  built %s" % (got["sha256"][:12],
                                           want["sha256"][:12] if want else "?"))

    rep.check("BOOTX64.EFI starts with the DOS 'MZ' signature", data[0:2] == b"MZ",
              data[0:2].hex())
    pe_off = u32le(data, 0x3C)
    rep.check("BOOTX64.EFI has a PE header inside the file",
              0x40 <= pe_off < len(data) - 24, hex(pe_off))
    if not (0x40 <= pe_off < len(data) - 24):
        return
    rep.check("BOOTX64.EFI PE signature", data[pe_off : pe_off + 4] == b"PE\0\0",
              data[pe_off : pe_off + 4].hex())
    machine = u16le(data, pe_off + 4)
    subsys = u16le(data, pe_off + 24 + 68)
    magic = u16le(data, pe_off + 24)
    rep.check("BOOTX64.EFI machine is x86-64", machine == 0x8664, hex(machine))
    rep.check("BOOTX64.EFI is PE32+", magic == 0x20B, hex(magic))
    rep.check("BOOTX64.EFI subsystem is EFI application", subsys == 10, str(subsys))


# ---------------- hybrid MBR (M1h) ----------------
# The first 512 bytes of the ISO9660 system area are a hard-disk MBR.  These
# checks read the sector the way firmware does: pure bytes, no help from
# tools/mkiso.py, and every claim is cross-checked against the El Torito entry
# the same image carries.
CHS_HEADS = 255
CHS_SECTORS = 63
CHS_MAX_CYLINDERS = 1023


def mbr_entry(image, index):
    off = 446 + 16 * index
    return {
        "status": image[off],
        "chs_start": image[off + 1 : off + 4],
        "ptype": image[off + 4],
        "chs_end": image[off + 5 : off + 8],
        "start": struct.unpack("<I", image[off + 8 : off + 12])[0],
        "sectors": struct.unpack("<I", image[off + 12 : off + 16])[0],
    }


def chs_to_lba(chs):
    head, sector, cylinder = chs[0], chs[1] & 0x3F, chs[2] | ((chs[1] >> 6) << 8)
    return (cylinder * CHS_HEADS + head) * CHS_SECTORS + sector - 1


def verify_hybrid_mbr(rep, image, boot_image_lba, boot_image_sectors):
    total = len(image) // 512
    rep.check("image is a whole number of 512-byte sectors", len(image) % 512 == 0,
              f"{len(image)} bytes")
    rep.check("hybrid MBR signature 55AA at offset 510",
              image[510:512] == b"\x55\xaa", image[510:512].hex())
    rep.check("hybrid MBR carries a bootstrap", image[0:440] != bytes(440),
              f"{len(image[0:440])} code bytes")
    signature = struct.unpack("<I", image[440:444])[0]
    rep.check("hybrid MBR disk signature is set", signature != 0, f"0x{signature:08x}")
    rep.check("hybrid MBR reserved bytes are zero", image[444:446] == b"\x00\x00",
              image[444:446].hex())

    entries = [mbr_entry(image, i) for i in range(4)]
    used = [e for e in entries if e["ptype"] != 0 or e["sectors"] != 0 or e["status"] != 0]
    rep.data["mbr"] = {
        "disk_signature": f"0x{signature:08x}",
        "codes_bytes": 440,
        "partitions": [
            {"status": f"0x{e['status']:02x}", "type": f"0x{e['ptype']:02x}",
             "start_lba_512": e["start"], "sectors_512": e["sectors"]}
            for e in used
        ],
        "total_sectors_512": total,
    }
    rep.check("hybrid MBR declares exactly one partition", len(used) == 1,
              f"{len(used)} in use")
    if len(used) != 1:
        return

    part = used[0]
    rep.check("hybrid MBR boot indicator is 0x80", part["status"] == 0x80,
              hex(part["status"]))
    rep.check("hybrid MBR partition type is 0x17", part["ptype"] == 0x17, hex(part["ptype"]))
    rep.check("hybrid MBR partition covers every sector of the image",
              part["start"] == 0 and part["sectors"] == total,
              f"LBA {part['start']} +{part['sectors']} of {total}")
    rep.check("hybrid MBR partition does not run past the end of the image",
              part["start"] + part["sectors"] <= total,
              f"{part['start'] + part['sectors']} > {total}")
    rep.check("hybrid MBR partitions do not overlap",
              len(used) == 1 or all(
                  a["start"] + a["sectors"] <= b["start"] or b["start"] + b["sectors"] <= a["start"]
                  for i, a in enumerate(used) for b in used[i + 1:]),
              f"{len(used)} partitions")
    rep.check("hybrid MBR partition ends on the last image sector",
              part["start"] + part["sectors"] == total,
              f"{part['start'] + part['sectors']} vs {total}")

    for label, chs, lba in (("start", part["chs_start"], part["start"]),
                            ("end", part["chs_end"], part["start"] + part["sectors"] - 1)):
        saturated = lba >= CHS_MAX_CYLINDERS * CHS_HEADS * CHS_SECTORS
        ok = chs == b"\xfe\xff\xff" if saturated else chs_to_lba(chs) == lba
        rep.check(f"hybrid MBR CHS {label} address is consistent with its LBA", ok,
                  f"{chs.hex()} -> LBA {chs_to_lba(chs)}, expected {lba}")

    patch_lba = struct.unpack("<I", image[0x1B0:0x1B4])[0]
    patch_sectors = struct.unpack("<I", image[0x1B4:0x1B8])[0]
    rep.data["mbr"]["boot_image_lba_512"] = patch_lba
    rep.data["mbr"]["boot_image_sectors_512"] = patch_sectors
    rep.check("hybrid MBR names the El Torito boot image LBA",
              patch_lba == boot_image_lba * 4, f"{patch_lba} vs {boot_image_lba * 4}")
    rep.check("hybrid MBR names the El Torito boot image length",
              patch_sectors == boot_image_sectors, f"{patch_sectors} vs {boot_image_sectors}")
    rep.check("hybrid MBR boot image lies inside the partition",
              patch_lba + patch_sectors <= part["start"] + part["sectors"],
              f"{patch_lba} +{patch_sectors} vs {part['start'] + part['sectors']}")
    rep.check("El Torito boot image lies inside the partition",
              boot_image_lba * 4 + boot_image_sectors <= part["start"] + part["sectors"],
              f"{boot_image_lba * 4} +{boot_image_sectors}")


def read_dir_records(image, lba, size):
    raw = image[lba * SECTOR : lba * SECTOR + size]
    out = []
    i = 0
    while i < len(raw) and raw[i]:
        length = raw[i]
        if length < 33 or i + length > len(raw):
            break
        rec = raw[i : i + length]
        extent = u32le(rec, 2)
        data_len = u32le(rec, 10)
        flags = rec[25]
        name_len = rec[32]
        name = rec[33 : 33 + name_len]
        out.append({"name": name, "lba": extent, "size": data_len, "dir": bool(flags & 2)})
        i += length
    return out


def verify(path, info_path=None, expectations=None):
    rep = Report()
    with open(path, "rb") as fh:
        image = fh.read()

    rep.data["file"] = path
    rep.data["bytes"] = len(image)
    rep.data["sha256"] = hashlib.sha256(image).hexdigest()

    if not rep.check("image is a whole number of 2048-byte blocks", len(image) % SECTOR == 0,
                     f"{len(image)} bytes"):
        return rep

    # ---------------- primary volume descriptor ----------------
    pvd = image[16 * SECTOR : 17 * SECTOR]
    rep.check("volume descriptor signature at LBA 16", pvd[1:6] == b"CD001", pvd[1:6].decode("latin-1"))
    rep.check("primary volume descriptor type", pvd[0] == 1, f"type {pvd[0]}")
    volume_id = pvd[40:72].decode("ascii", "replace").rstrip()
    block_size = u16le(pvd, 128)
    volume_blocks = u32le(pvd, 80)
    rep.data["volume_id"] = volume_id
    rep.data["block_size"] = block_size
    rep.data["volume_blocks"] = volume_blocks
    rep.check("logical block size is 2048", block_size == SECTOR, str(block_size))
    rep.check("volume size matches the file", volume_blocks * SECTOR == len(image),
              f"{volume_blocks} blocks")

    # The path-table and identifier fields sit at fixed ECMA-119 8.4 offsets.  The
    # writer used to shift everything after the block-size field by four bytes, so
    # the path tables were unreachable and the publisher/application identifiers
    # were at the wrong offsets; nothing PC5 ships reads them, and the image
    # booted, so only an independent reader noticed.  These checks are why it
    # cannot come back.
    path_table_size = read_both32(pvd, 132)
    l_path_lba = u32le(pvd, 140)
    m_path_lba = u32be(pvd, 148)
    rep.check("path table size is recorded (both-endian)",
              path_table_size > 0 and path_table_size % SECTOR <= SECTOR,
              f"{path_table_size} bytes")
    rep.check("both path tables point inside the image",
              0 < l_path_lba < len(image) // SECTOR and 0 < m_path_lba < len(image) // SECTOR,
              f"L={l_path_lba} M={m_path_lba}")
    publisher = pvd[318:446].rstrip(b" \x00").decode("ascii", "replace")
    app_id = pvd[574:702].rstrip(b" \x00").decode("ascii", "replace")
    rep.data["publisher"] = publisher
    rep.data["application_id"] = app_id
    rep.check("publisher identifier is at the ECMA-119 offset", bool(publisher), publisher)
    rep.check("application identifier is at the ECMA-119 offset", bool(app_id), app_id)
    rep.check("volume space size is a valid both-endian field",
              read_both32(pvd, 80) == volume_blocks, f"{read_both32(pvd, 80)}")

    root_rec = pvd[156:190]
    root_lba = u32le(root_rec, 2)
    root_size = u32le(root_rec, 10)
    rep.check("root directory extent is present", root_lba * SECTOR < len(image), f"LBA {root_lba}")
    entries = read_dir_records(image, root_lba, root_size)
    files = {e["name"].decode("ascii", "replace"): e for e in entries if not e["dir"]}
    rep.data["root_files"] = sorted(files)
    rep.check("volume contains a kernel file", any(n.startswith("KERNEL") for n in files),
              ",".join(sorted(files)))

    # ---------------- boot record + catalog ----------------
    brvd = image[17 * SECTOR : 18 * SECTOR]
    rep.check("boot record volume descriptor type", brvd[0] == 0, f"type {brvd[0]}")
    rep.check("El Torito system identifier",
              brvd[7 : 7 + 23] == b"EL TORITO SPECIFICATION",
              brvd[7:31].rstrip(b"\x00 ").decode("latin-1"))
    catalog_lba = u32le(brvd, 71)
    rep.check("boot catalog pointer is inside the image", 0 < catalog_lba * SECTOR < len(image),
              f"LBA {catalog_lba}")
    catalog = image[catalog_lba * SECTOR : (catalog_lba + 1) * SECTOR]

    # ---------------- catalog sections ----------------
    # The walk lives in tools/eltorito.py, shared with tools/iso_manifest.py. It used to be inline
    # here, which is how one rule came to be read two ways (§128): `0x91` is the *last* section
    # marker and `0x90` promises another one, and the inline loop encoded the second half of that
    # only as a stopping condition. So a zero-entry section header, an unrecognised indicator byte,
    # and non-zero bytes after the final marker all ended the walk *silently* — every check on
    # `sections` then passed on a truncated read, and `every section advertises at least one entry`
    # could not fire because the offending section had already been dropped. The walk now reports
    # each of those as a problem and this loop files a check per problem code, which is what turns
    # "the reader stopped" back into "the image was refused".
    parsed = eltorito.walk(catalog)
    sections = parsed["sections"]
    problems = parsed["problems"]
    rep.data["sections"] = sections
    rep.data["catalog_problems"] = problems
    said = {p["code"]: p["detail"] for p in problems}
    rep.check("catalog validation header id", "header-version" not in said,
              (said.get("header-version") or hex(catalog[0])) if catalog else "the sector is empty")
    rep.check("catalog validation signature 55AA", "validation-key" not in said,
              said.get("validation-key") or catalog[30:32].hex())
    rep.check("catalog validation checksum sums to zero", "validation-checksum" not in said,
              said.get("validation-checksum") or hex(sum(struct.unpack("<16H", catalog[0:32])) % 0x10000))
    for problem in problems:
        if problem["code"] in ("header-version", "validation-key", "validation-checksum"):
            continue
        rep.check(f"catalog: {problem['code']}", False, problem["detail"])
    # Four named checks whose whole purpose is the four catalog shapes a walk can stop at. Each is
    # written so the problem list can veto it: `all(sec["entries"] >= 1)` is true of a list from which
    # the offending section was already dropped, and that is precisely how the old inline walk turned
    # a malformed header into a pass (§128). So `not in said` is the part of each check that used to
    # be missing, and the detail carries the walk's own words rather than a restatement of the bytes.
    # Named first, and unconditionally: a catalog that lost its initial entry has no sections either,
    # so a check filed only `if sections:` would report nothing about the one thing that went missing.
    rep.check("catalog has an initial entry", bool(sections) and "no-initial-entry" not in said,
              said.get("no-initial-entry") or f"{len(sections)} record(s) parsed")
    if sections:
        rep.check("initial entry is the 80x86 BIOS default",
                  sections[0]["platform"] == 0x00, hex(sections[0]["platform"]))
        rep.check("every section advertises at least one entry",
                  "zero-entry-section" not in said
                  and all(sec["entries"] >= 1 for sec in sections),
                  said.get("zero-entry-section")
                  or ",".join(str(sec["entries"]) for sec in sections))
        rep.check("the last section header is 0x91 (no further sections)",
                  "more-promised-none" not in said
                  and (len(sections) == 1 or sections[-1]["header"] == 0x91),
                  said.get("more-promised-none") or str(sections[-1]["header"]))
        duplicates = {}
        for sec in sections:
            duplicates[sec["platform"]] = duplicates.get(sec["platform"], 0) + 1
        rep.check("no duplicate platform sections",
                  "duplicate-platform" not in said and all(c == 1 for c in duplicates.values()),
                  said.get("duplicate-platform") or str(duplicates))

    entry = catalog[32:64]
    bootable = entry[0]
    media = entry[1]
    load_seg = u16le(entry, 2)
    vsectors = u16le(entry, 6)
    image_lba = u32le(entry, 8)
    rep.data["boot"] = {
        "bootable": bootable,
        "media_type": media,
        "load_segment": load_seg,
        "virtual_sectors": vsectors,
        "image_lba": image_lba,
    }
    rep.check("default entry is bootable", bootable == 0x88, hex(bootable))
    rep.check("default entry is no-emulation", media == 0, str(media))
    rep.check("boot image load segment is 0x7C0", load_seg == 0x07C0, hex(load_seg))
    rep.check("boot image lies inside the image", image_lba * SECTOR < len(image),
              f"LBA {image_lba}")
    rep.check("boot image advertises at least one sector", vsectors >= 1, str(vsectors))

    boot_bytes = image[image_lba * SECTOR : image_lba * SECTOR + vsectors * 512]
    rep.data["boot_image_bytes"] = len(boot_bytes)

    # ---------------- hybrid MBR in the system area ----------------
    verify_hybrid_mbr(rep, image, image_lba, vsectors)

    # ---------------- UEFI section, if the medium has one ----------------
    uefi = next((sec for sec in sections if sec["platform"] == 0xEF), None)
    rep.data["has_uefi"] = uefi is not None
    if uefi is not None:
        rep.check("UEFI section entry is bootable", uefi["bootable"] == 0x88,
                  hex(uefi["bootable"]))
        rep.check("UEFI section entry is no-emulation", uefi["media_type"] == 0,
                  str(uefi["media_type"]))
        rep.check("UEFI entry loads at segment 0",
                  uefi["load_segment"] == 0, hex(uefi["load_segment"]))
        uefi_start = uefi["image_lba"] * SECTOR
        uefi_end = uefi_start + uefi["virtual_sectors"] * 512
        rep.check("UEFI image lies inside the ISO",
                  uefi["image_lba"] > 0 and uefi_end <= len(image),
                  f"LBA {uefi['image_lba']} +{uefi['virtual_sectors']} sectors")
        fat = image[uefi_start:uefi_end]
        rep.data["uefi"] = {"lba": uefi["image_lba"],
                            "bytes": len(fat),
                            "sha256": hashlib.sha256(fat).hexdigest()}
        verify_esp(rep, fat, expectations)

    # ---------------- PC5 boot descriptor ----------------
    desc = None
    for off in range(0, max(0, len(boot_bytes) - 64)):
        if boot_bytes[off : off + 8] == b"PC5BOOT1":
            desc = boot_bytes[off : off + 64]
            rep.data["descriptor_offset"] = off
            break
    if not rep.check("PC5 boot descriptor found in the boot image", desc is not None):
        return rep
    crc = u32le(desc, 60)
    stored = desc[60:64]
    computed = zlib.crc32(desc[0:60]) & 0xFFFFFFFF
    rep.check("boot descriptor CRC32 is valid", crc == computed,
              f"stored {crc:08x} computed {computed:08x}")
    kernel_lba = u32le(desc, 8)
    kernel_bytes = u32le(desc, 12)
    desc_volume = desc[36:60].split(b"\0")[0].decode("ascii", "replace")
    rep.data["descriptor"] = {"kernel_lba": kernel_lba, "kernel_bytes": kernel_bytes,
                              "volume_id": desc_volume}
    rep.check("descriptor volume id matches the volume descriptor", desc_volume == volume_id,
              f"{desc_volume!r} vs {volume_id!r}")

    kernel_entry = next((e for n, e in files.items() if n.startswith("KERNEL")), None)
    if kernel_entry is not None:
        rep.check("descriptor kernel LBA matches the directory record",
                  kernel_entry["lba"] == kernel_lba,
                  f"{kernel_lba} vs {kernel_entry['lba']}")
        rep.check("descriptor kernel size matches the directory record",
                  kernel_entry["size"] == kernel_bytes,
                  f"{kernel_bytes} vs {kernel_entry['size']}")
        kernel = image[kernel_lba * SECTOR : kernel_lba * SECTOR + kernel_bytes]
        rep.data["kernel"] = {"lba": kernel_lba, "bytes": kernel_bytes,
                              "sha256": hashlib.sha256(kernel).hexdigest()}
        # Mirrors PC5_KERNEL_SIG_OFFSET / PC5_KERNEL_VERSION_OFFSET in
        # kernel/include/pc5.h.
        rep.check("kernel image carries the PC5K signature",
                  len(kernel) >= 8 and kernel[2:6] == b"PC5K", kernel[:8].hex())
        rep.check("kernel image is not empty", kernel_bytes > 1024, str(kernel_bytes))

    # ---------------- build-info cross check ----------------
    if info_path:
        try:
            with open(info_path, "r", encoding="utf-8") as fh:
                info = json.load(fh)
        except OSError as exc:
            rep.check("build info readable", False, str(exc))
            return rep
        rep.check("image SHA-256 matches build info", info.get("sha256") == rep.data["sha256"],
                  info.get("sha256", "")[:16])
        mbr_info = info.get("hybrid_mbr")
        if rep.check("build info describes the hybrid MBR", isinstance(mbr_info, dict)):
            rep.check("build info MBR sector count matches the image",
                      mbr_info.get("sectors_512") == rep.data["mbr"]["total_sectors_512"],
                      f"{mbr_info.get('sectors_512')} vs {rep.data['mbr']['total_sectors_512']}")
            rep.check("build info MBR partition type matches the table",
                      mbr_info.get("partition_type")
                      == rep.data["mbr"]["partitions"][0]["type"]
                      if rep.data["mbr"]["partitions"] else False,
                      str(mbr_info.get("partition_type")))
            rep.check("build info MBR boot image LBA matches the table",
                      mbr_info.get("boot_image_lba_512") == rep.data["mbr"]["boot_image_lba_512"],
                      str(mbr_info.get("boot_image_lba_512")))
        for f in info.get("files", []):
            ent = files.get(f["identifier"])
            if not rep.check(f"file {f['identifier']} is present", ent is not None):
                continue
            data = image[ent["lba"] * SECTOR : ent["lba"] * SECTOR + ent["size"]]
            digest = hashlib.sha256(data).hexdigest()
            rep.check(f"file {f['identifier']} content matches build info", digest == f["sha256"],
                      digest[:16])
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description="verify a PC5 ISO image")
    ap.add_argument("image")
    ap.add_argument("--info", help="build-info.json to cross-check")
    ap.add_argument("--expect-esp-loader", metavar="PATH",
                    help="require the ESP's EFI/BOOT/BOOTX64.EFI to be byte-identical to PATH")
    ap.add_argument("--expect-esp-file", action="append", default=[], metavar="NAME=PATH",
                    help="require NAME in the ESP to be byte-identical to PATH (repeatable)")
    ap.add_argument("--json-out")
    ap.add_argument("-q", "--quiet", action="store_true")
    args = ap.parse_args(argv)

    expect_files = {}
    for spec in args.expect_esp_file:
        name, _, path = spec.partition("=")
        if not path:
            ap.error("--expect-esp-file wants NAME=PATH, got %r" % spec)
        expect_files[name] = path
    expectations = {"loader": args.expect_esp_loader, "files": expect_files}
    if not args.expect_esp_loader and not expect_files:
        expectations = None
    rep = verify(args.image, args.info, expectations)
    if not args.quiet:
        for c in rep.checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}"
                  + (f"  ({c['detail']})" if c["detail"] else ""))
        print()
        print(f"{'VALID' if rep.ok else 'INVALID'}: {args.image}  sha256={rep.data['sha256']}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump({"ok": rep.ok, "checks": rep.checks, "data": rep.data}, fh, indent=2)
            fh.write("\n")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
