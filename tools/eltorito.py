"""El Torito boot-catalog semantics, in one place: the `0x90` / `0x91` law and its grammar.

Why this module exists is a measurement (docs/TEST_RESULTS.md §128).  Three files used to hold the
catalog's meaning: `tools/mkiso.py` *wrote* it, `tools/verify_iso.py` *judged* an image with an
inline `while catalog[offset] in (0x90, 0x91)` walk, and `tools/iso_manifest.py` *described* it with
a second, differently-shaped walk.  Running both readers over the same mutated catalog sectors — the
shipped image's own boot catalog with one byte changed — showed them disagreeing on every case:

| catalog bytes                | verifier                                   | manifest                        |
|------------------------------|--------------------------------------------|---------------------------------|
| last section says `0x90`     | check fails ("no further sections")        | accepted, `final: false`        |
| section header, 0 entries    | **section vanishes, no check fails**       | refused, blaming the *entry*    |
| indicator `0x92`             | **walk stops silently, nothing fails**     | refused, correctly              |
| a whole section after `0x91` | stops at the marker (correct)              | **parses it as live boot data** |

Two of those are defects in the verifier, which is the authority `make verify` runs on the way to a
release: malformed catalog bytes were *accepted by silence*, and the check that reads
`every section advertises at least one entry` could never fire, because the walk dropped a
zero-entry section before the check could see it.  The fourth is a defect in the manifest, which is
what a human reads: bytes that no firmware will ever consult were printed as a boot section.

The semantics, stated once here (Sony-independent, public El Torito / ECMA-119):

* `0x90` in a section header's indicator byte means *another section header follows*.  It is a
  promise about what comes *after*, so a `0x90` with nothing following is malformed, and it is never
  a "final" marker.
* `0x91` means *this is the last section header*.  The walk stops after it, and bytes that follow are
  not sections — they are reported, not parsed.
* A section header is a header, not a boot entry: the header occupies one 32-byte record and is
  followed by exactly `section entries` 32-byte entries.  A header promising zero entries is
  malformed rather than empty, and one promising more records than the catalog holds is truncated.
* The BIOS-only medium is the ordinary case, not a degenerate one: a catalog with a validation entry
  and an initial entry and no section header at all is complete, final, and bootable.
* Only the validation entry carries the checksum and the `55AA` key; sections carry neither, so a
  reader that demands them there is checking a field the format does not have.

Nothing in this module decides whether an image is *good for PC5* — that stays in
`tools/verify_iso.py`, which owns the checks and the report.  What lives here is the parse: which
bytes mean what, and which structures are refused rather than quietly stopped at.
"""

from __future__ import annotations

#: A section header that promises another section header after it. Never a final marker.
INDICATOR_MORE = 0x90
#: The last section header in the catalog. Per El Torito, nothing after it is a section.
INDICATOR_LAST = 0x91
#: `boot_catalog` header id of the validation entry.
HEADER_ID = 0x01
#: A boot entry's `boot_id` when the entry is bootable.
BOOT_ID = 0x88
#: The validation entry's key bytes, and its platform-independent size.
VALIDATION_KEY = b"\x55\xaa"
RECORD = 32
CATALOG_SECTOR = 2048

PLATFORMS = {0x00: "x86", 0x01: "powerpc", 0x02: "mac", 0xEF: "uefi"}
MEDIA = {0: "no-emulation", 1: "1.2MB", 2: "1.44MB", 3: "2.88MB", 4: "hard-disk"}

#: Problems that make the catalog's *entries* untrustworthy: a reader cannot say what firmware would
#: load, so `iso_manifest.boot_catalog` refuses the image outright.
REFUSED = frozenset({
    "catalog-truncated", "header-version", "validation-key", "no-initial-entry", "bad-indicator",
    "zero-entry-section", "entries-past-catalog", "no-bootable-entry",
})
#: Problems that are facts about the bytes rather than reasons to stop parsing. They are published by
#: the manifest as reports — "the last header announced a continuation and none came" is a sentence a
#: release note has to be able to say, and a reader that quietly normalises it is repairing the image it
#: is supposed to be describing — and every one of them is a failing check in `tools/verify_iso.py`.
#: The two readers now disagree only about whether the image is fit to ship, never about what is on it.
REPORTED = frozenset({
    "validation-checksum", "more-promised-none", "duplicate-platform", "bytes-after-final-marker",
})


def _u16(raw: bytes, at: int) -> int:
    return int.from_bytes(raw[at:at + 2], "little")


def _u32(raw: bytes, at: int) -> int:
    return int.from_bytes(raw[at:at + 4], "little")


def _entry(raw: bytes, platform: int, role: str, indicator: int | None = None) -> dict:
    """One 32-byte boot catalog entry, described without judgement."""
    out = {
        "role": role,
        "bootable": raw[0] == BOOT_ID,
        "platform": PLATFORMS.get(platform, "unknown"),
        "platform_id": platform,
        "media": MEDIA.get(raw[1], "unknown"),
        "media_type": raw[1],
        "load_segment": _u16(raw, 2),
        "system_type": raw[4],
        "sector_count": _u16(raw, 6),
        "virtual_sectors": _u16(raw, 6),
        "load_rba": _u32(raw, 8),
        "image_lba": _u32(raw, 8),
        "id": raw[4:32].rstrip(b"\x00 ").decode("ascii", "replace") if role == "validation" else "",
    }
    if indicator is not None:
        out["indicator"] = indicator
        out["final"] = indicator == INDICATOR_LAST
    return out


def _problem(problems: list, code: str, detail: str) -> None:
    problems.append({"code": code, "detail": detail})


def walk(cat: bytes) -> dict:
    """Parse a boot catalog sector into entries, sections and problems.

    `entries` is the description a manifest prints, in catalog order; `sections` is the shape the
    verifier judges, one record per section header plus the initial entry first; `problems` is the
    list of everything refused, each with a code from `STRUCTURAL` or a reportable name. The walk
    never stops silently: a byte that is neither a terminator nor a section header is a problem, and
    so is anything that follows the final marker.
    """
    entries: list[dict] = []
    sections: list[dict] = []
    problems: list[dict] = []
    if len(cat) < RECORD * 2:
        _problem(problems, "catalog-truncated", f"{len(cat)} bytes, less than two records")
        return {"entries": entries, "sections": sections, "problems": problems,
                "platform": "unknown", "validation": {}}

    validation = {"header_id": cat[0], "platform": cat[1], "key": cat[30:32].hex()}
    if cat[0] != HEADER_ID:
        _problem(problems, "header-version", f"catalog byte 0 is {cat[0]:#04x}, not {HEADER_ID:#04x}")
    if cat[30:32] != VALIDATION_KEY:
        _problem(problems, "validation-key", f"bytes 30-31 are {cat[30:32].hex()}, not 55aa")
    total = sum(int.from_bytes(cat[i:i + 2], "little") for i in range(0, 32, 2)) % 0x10000
    if total != 0:
        _problem(problems, "validation-checksum", f"the 16 words of the validation entry sum to "
                                                  f"{total:#06x}, not 0x00000")
    entries.append({"role": "validation", "platform": PLATFORMS.get(cat[1], "unknown"),
                    "platform_id": cat[1], "id": cat[4:28].rstrip(b"\x00 ").decode("ascii", "replace")})

    if not any(cat[RECORD:RECORD * 2]):
        _problem(problems, "no-initial-entry", "the record at offset 32 is all zeroes")
    elif cat[RECORD] not in (BOOT_ID, 0x00):
        _problem(problems, "no-initial-entry",
                 f"offset 32 holds {cat[RECORD]:#04x}, neither {BOOT_ID:#04x} nor 0x00")
    else:
        initial = _entry(cat[RECORD:RECORD * 2], cat[1], "initial")
        entries.append(initial)
        sections.append({"offset": RECORD, "header": None, "first": True, "platform": cat[1],
                         "entries": 1, "bootable": cat[RECORD], "media_type": cat[RECORD + 1],
                         "load_segment": initial["load_segment"],
                         "virtual_sectors": initial["virtual_sectors"],
                         "image_lba": initial["image_lba"]})

    index = RECORD * 2
    saw_final = False
    while index + RECORD <= len(cat):
        indicator = cat[index]
        if indicator == 0:
            break
        if saw_final:  # unreachable while the loop `break`s on the marker; stated so an edit keeps it
            break
        if indicator not in (INDICATOR_MORE, INDICATOR_LAST):
            _problem(problems, "bad-indicator",
                     f"unexpected catalog byte {indicator:#04x} at offset {index}")
            break
        count = _u16(cat, index + 2)
        if count < 1:
            _problem(problems, "zero-entry-section",
                     f"the section header at offset {index} advertises {count} entries")
            break
        if index + RECORD + RECORD * count > len(cat):
            _problem(problems, "entries-past-catalog",
                     f"the section at offset {index} promises {count} entries and the catalog holds "
                     f"{(len(cat) - index - RECORD) // RECORD}")
            break
        platform = cat[index + 1]
        header = _entry(cat[index:index + RECORD], platform, "section-header", indicator)
        header["entry_count"] = count
        header["id"] = cat[index + 4:index + RECORD].rstrip(b"\x00 ").decode("ascii", "replace")
        entries.append(header)
        first_raw = b""
        for step in range(count):
            raw = cat[index + RECORD + step * RECORD:index + RECORD + (step + 1) * RECORD]
            entries.append(_entry(raw, platform, "section"))
            if step == 0:
                first_raw = raw
        # `sections` keeps the verifier's own shape: `bootable` and `media_type` are the raw bytes of
        # the section's first entry, because the checks downstream compare them to 0x88 and 0. The
        # *description* of every entry, including this one, is in `entries`.
        sections.append({"offset": index, "header": indicator, "first": False, "platform": platform,
                         "entries": count, "bootable": first_raw[0], "media_type": first_raw[1],
                         "load_segment": _u16(first_raw, 2), "virtual_sectors": _u16(first_raw, 6),
                         "image_lba": _u32(first_raw, 8)})
        index += RECORD + RECORD * count
        if indicator == INDICATOR_LAST:
            saw_final = True
            break

    if not saw_final and sections and sections[-1]["header"] == INDICATOR_MORE:
        # A `0x90` that ends the catalog is a promise nobody kept. Checked here rather than in the
        # loop so that the reading is one-way: 0x90 never means "last", in either shape.
        _problem(problems, "more-promised-none",
                 f"the section at offset {sections[-1]['offset']} says another section follows and "
                 f"none does")
    if saw_final:
        stray = sum(1 for byte in cat[index:] if byte)
        if stray:
            # Per El Torito this data is outside the catalog's authority, so it is counted and named
            # rather than parsed: printing it as a boot section is how a manifest comes to advertise a
            # target no firmware will read (measured, §128).
            _problem(problems, "bytes-after-final-marker",
                     f"{stray} non-zero byte(s) follow the final section marker at offset {index}; "
                     f"they are not a section and are not parsed")
    # The initial entry counts: it *is* the section for the validation entry's platform, so a section
    # header that announces `0x00` on an El Torito image with a BIOS default duplicates a platform
    # rather than adding one. A census over the headers alone called that legal, which is how the
    # verifier's `no duplicate platform sections` and the shared walk disagreed on the same bytes.
    platforms = [sec["platform"] for sec in sections]
    dupes = sorted({value for value in platforms if platforms.count(value) > 1})
    if dupes:
        _problem(problems, "duplicate-platform",
                 "more than one section advertises platform "
                 + ", ".join(f"{value:#04x}" for value in dupes))
    if not any(e.get("bootable") for e in entries):
        _problem(problems, "no-bootable-entry", "no entry in the catalog carries boot_id 0x88")

    return {"entries": entries, "sections": sections, "problems": problems,
            "platform": cat[1], "validation": validation, "final": saw_final}


def refused(problems: list[dict]) -> list[dict]:
    """The problems that stop a description: the entries cannot be trusted, so refuse the image."""
    return [p for p in problems if p["code"] in REFUSED]


def reported(problems: list[dict]) -> list[dict]:
    """The problems worth saying out loud while still publishing what the catalog contains."""
    return [p for p in problems if p["code"] in REPORTED]


def summary(problems: list[dict]) -> str:
    """One line per problem, in the words a check annotation wants."""
    return "; ".join(f"{p['code']}: {p['detail']}" for p in problems) or "catalog parses cleanly"


def catalog_sector(image: bytes, boot_record_lba: int) -> bytes:
    """The catalog sector an image points at, refusing an image whose sector 17 is not a boot record."""
    off = boot_record_lba * CATALOG_SECTOR
    if image[off] != 0 or image[off + 1:off + 6] != b"CD001":
        raise ValueError("sector 17 is not an El Torito boot record")
    lba = _u32(image, off + 0x47)
    cat = image[lba * CATALOG_SECTOR:(lba + 1) * CATALOG_SECTOR]
    if len(cat) < CATALOG_SECTOR:
        raise ValueError("boot catalog runs past the end of the image")
    if cat == b"\x00" * CATALOG_SECTOR:
        raise ValueError("boot catalog is empty")
    return cat
