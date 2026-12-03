#!/usr/bin/env python3
"""Read-only inspection of a PlayStation 5 update container ("PUP"), and of the pointer that hides one.

What this is for
----------------
PC5's objective is to run the genuine Sony system software, and the only artifact in this
repository that could ever contribute to that is ``PS5UPDATE.PUP`` — which, in every checkout
examined so far, is a 135-byte Git LFS *pointer*, not the payload. So the first job of this module
is the distinction the project keeps having to relearn: a filename is not an artifact, a pointer is
not a payload, and a payload's declared size is not a measurement of anything PC5 has read.

The second job is the container itself, to the limit of what is publicly documented. The PS5
Developer Wiki's PUP page records exactly two structural facts: the magic ``SLB2`` at 0x00, and "a
file table" at 0x30. The *record layout* of that table is not in the wiki, the two public
descriptions of it disagree, and a separate research note reports that on retail packages the table
is ciphertext with only a short plaintext header. This module therefore does not implement "the PUP
format"; it **probes** the documented candidates, reports which one the bytes are consistent with,
and says so plainly when they are consistent with none. ``present-pup-table-unreadable`` is a
result, not a failure, and it is the honest answer for most real files.

What this never does
--------------------
It does not decrypt, unpack, derive keys, verify signatures, or open the input for writing — it
reads a bounded prefix. It reports structure and boundaries only. An entry name and a size are not
a kernel, and nothing here claims otherwise: an identified container never becomes an executable
system, and the report says so in its own text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
import sys

TOOL_VERSION = "0.1.0"

#: The outer container marker the wiki documents at 0x00 ("Always 53 4C 42 32").
SLB2_MAGIC = b"SLB2"

#: Where the wiki says the file table begins, without describing its records.
FILE_TABLE_OFFSET = 0x30

#: How many bytes this tool will read at all. A PUP is ~1.4 GB; a header and table region is not.
MAX_READ_BYTES = 1 << 16

#: Both published record layouts use 0x30-byte records, which is the one table fact the sources share.
RECORD_SIZE = 0x30

#: Refuse to believe a table longer than this: thousands of entries would be a bug or an attack.
MAX_ENTRIES = 512

#: The 512-byte block the 2013 unpacker counts in, and the only unit that layout speaks.
BLOCK = 512

#: The header size the 2013 layout fixes, and where its first data block begins.
HEADER_2013_SIZE = 0x20
DATA_START_2013 = 0x200

#: At least this many readable bytes, at least this many bits per byte, before "ciphertext" is a
#: word this tool is allowed to use. Small samples cannot reach a high entropy, so a threshold with
#: no minimum length is a verdict decided by file size rather than by content.
OPAQUE_MIN_BYTES = 4096
OPAQUE_ENTROPY = 7.4

LFS_POINTER_RE = re.compile(
    rb"^version https://git-lfs\.github\.com/spec/v1\n"
    rb"oid sha256:([0-9a-f]{64})\n"
    rb"size (\d+)\n?\Z"
)

#: A plausible 8.3-ish name, which is what the 2013 layout's 32-byte field carries. Random bytes
#: almost always contain *something* printable, so without this the 2013 probe matches ciphertext.
PLAUSIBLE_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,31}$")

#: The six verdicts about the *file*. Each is a statement about bytes PC5 read; none is a statement
#: about what the payload contains, and none is about whether anything can run.
ABSENT = "absent"
#: A path that is there and still cannot be opened: a directory, a permission refusal, an I/O error.
#: Split out of ``absent`` on purpose. The two findings differ in what a reader should do next — one says
#: "point PC5 at a file", the other says "the file is there and PC5 was refused" — and a single verdict for
#: both forces one ceiling sentence to cover two different acts of not-looking.
UNREADABLE = "unreadable"
POINTER_ONLY = "pointer-only"
NOT_PUP = "present-not-a-pup"
HEADER_OK = "present-pup-header"
TABLE_UNREADABLE = "present-pup-table-unreadable"
TABLE_OPAQUE = "present-pup-opaque-table"
TRUNCATED = "present-pup-truncated"

#: What a reader must not conclude, per verdict. These three sentences are the *only* ceiling PC5
#: prints for a container, and they are duplicated on purpose: `app/src/PC5.Core/Firmware/PupContainer.cs`
#: carries the same strings for the app's report, and `PupContainerGateTests` compares them byte for byte.
#: A ceiling that lives in one reader and not the other is a warning a user can miss depending on which
#: half of PC5 answered them.
#: The three integrity ceilings, held as constants for the same reason the verdict ceilings are: the app's
#: log line and this analyst's JSON field are read by two people who must not have to reconcile two
#: wordings. They are *not* the verdict ceilings — an integrity finding bounds a comparison, not a format,
#: and keeping the two sets apart is what stops "the digest matched" from borrowing the authority of a
#: sentence about containers.
INTEGRITY_CEILING_NOT_REQUESTED = ("the comparison was never asked for: these bytes have not been checked "
                                   "against anything")
INTEGRITY_CEILING_NOT_COMPUTED = ("the bytes exist at this path and were not hashed; nothing about them is "
                                  "established")
INTEGRITY_CEILING_NOT_A_PAYLOAD = ("an agreement between two strings here means the pointer names the digest "
                                   "that was expected; it is not a verification of any payload")
#: Shared by `match` and `mismatch`: in both cases a digest was computed over real bytes, and what it
#: establishes stops there. A separate sentence for a mismatch would invite the reading that a *failed*
#: comparison says more about the payload than a successful one.
INTEGRITY_CEILING_HASHED = ("a digest identifies these bytes and nothing else: not what they contain, not "
                            "who produced them, not whether they run")

CEILING_NOT_READ = "anything: the file was not read"
CEILING_UNREADABLE = ("anything: the path exists and PC5 was refused when it tried to open it, so no byte "
                      "was examined")
CEILING_POINTER = ("that the named object exists in any store, or that it could ever be retrieved from here")
CEILING_CONTAINER = ("package version, completeness, authenticity, or that anything inside this container "
                     "can execute")
CEILING = {
    ABSENT: CEILING_NOT_READ,
    UNREADABLE: CEILING_UNREADABLE,
    POINTER_ONLY: CEILING_POINTER,
    NOT_PUP: CEILING_CONTAINER,
    HEADER_OK: CEILING_CONTAINER,
    TABLE_UNREADABLE: CEILING_CONTAINER,
    TABLE_OPAQUE: CEILING_CONTAINER,
    TRUNCATED: CEILING_CONTAINER,
}

#: How far a whole-file hash may go. The number is a limit of *this tool*, not a property of the format,
#: and the report says so when it declines: a caller who wants a 1.4 GB payload hashed has to ask for it by
#: raising the ceiling, and a verdict that silently skipped a gigabyte would read as "checked, fine".
MAX_HASH_BYTES = 1 << 26

#: How much of a payload may be hashed for *locating* it. The full hash is the owner's verification step,
#: against the object id the pointer declares; a prefix hash is a locator and is labelled as one.
PREFIX_HASH_BYTES = 1 << 20


def sha256_prefix(path: str, limit: int = PREFIX_HASH_BYTES) -> tuple[str, int]:
    """Hash the first ``limit`` bytes and report how many were read, so a prefix is never a digest."""
    digest = hashlib.sha256()
    read = 0
    with open(path, "rb") as handle:
        while read < limit:
            block = handle.read(min(1 << 16, limit - read))
            if not block:
                break
            digest.update(block)
            read += len(block)
    return digest.hexdigest(), read


def expect_oid_problem(expect_oid: str | None) -> str | None:
    """Why this expectation cannot be read as a SHA-256, or None if it can.

    The mirror of `Pc5Settings.IsExpectedDigestShape`, for the same reason and with the same rule: `_integrity`
    strips a prefix before comparing, so an unlabelled check on length alone would accept `sha1:<64 hex>` and
    report the comparison as a `mismatch` — a statement about bytes — about a number its own caller named as a
    different algorithm. Refusing here keeps the state machine's twelve states exactly twelve: a mislabelled
    expectation never becomes a thirteenth answer, it becomes a refusal at the boundary, which is what the
    `--help` text has always promised ("bare hex, or `sha256:<hex>`") and what run `46719632065` found missing.
    """
    if expect_oid is None or not expect_oid.strip():
        return None  # Absence is legal and means something: no expectation, so `not_requested`.
    text = expect_oid.strip()
    head, colon, tail = text.partition(":")
    if colon:
        if head.strip().lower() != "sha256":
            return (f"--expect-oid is labelled `{head.strip() or '(empty)'}`, but the only digest this tool "
                    "computes is SHA-256; pass bare hex or `sha256:<hex>`")
        text = tail.strip()
    if len(text) != 64 or any(character not in "0123456789abcdefABCDEF" for character in text):
        return ("--expect-oid is neither 64 hex digits nor a `sha256:<64 hex>` pair, so it could never be "
                "compared against anything")
    return None


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_head(path: str, limit: int = MAX_READ_BYTES) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(limit)


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for byte in data:
        counts[byte] += 1
    total = len(data)
    return round(-sum((c / total) * math.log2(c / total) for c in counts if c), 3)


def parse_pointer(blob: bytes) -> dict | None:
    """The Git LFS pointer grammar, or None. Nothing here guesses at a payload from it."""
    match = LFS_POINTER_RE.match(blob.strip(b"\0"))
    if match is None:
        return None
    return {"oid_sha256": match.group(1).decode("ascii"), "declared_size_bytes": int(match.group(2))}


#: The version line a Git LFS pointer must open with. One module owns this byte string and the grammar
#: around it, because three readers used to carry their own copies of the test and each was looser than the
#: one it was supposed to defer to: `presentation.pup_facts` and `firmware.identify` decided pointerhood with
#: `startswith`, and `pup_identity` kept a second compiled grammar. Measured over a battery of 15 blobs, the
#: loose readers called 10 of them pointers that the grammar refuses — a reordered field pair, an uppercase
#: object id, a `size` line with trailing text, a repeated line, CRLF endings, the marker alone. The
#: disagreement is not cosmetic: `presentation` writes the row that the README is generated from, so a file
#: that names no object was printed as "a Git LFS pointer", and `firmware` said "the bytes hash the object
#: id" when the bytes declare no object id at all. `pointer_state` is now the answer all of them give.
LFS_POINTER_MARKER = b"version https://git-lfs.github.com/spec/v1"

#: The three things a file can do about being a pointer. `marker_refused` is the one a loose reader loses.
POINTER = "pointer"
POINTER_MARKER_REFUSED = "pointer-marker-refused"
NOT_POINTER = "not-a-pointer"

_OID_LINE_RE = re.compile(rb"^oid sha256:[0-9a-f]{64}$")
_SIZE_LINE_RE = re.compile(rb"^size [0-9]+$")


def pointer_state(blob: bytes) -> dict:
    """`{state, oid_sha256, declared_size_bytes, detail}` for bytes that may be a pointer.

    Three states because there are three facts: the grammar accepts the file, the file claims the version
    line and the grammar refuses it, or the file does not claim it. Collapsing the middle one into either
    neighbour is the mistake this function exists to prevent — "not a pointer" hides that the bytes announce
    an object they fail to name, and "is a pointer" invents a name for an object nothing declared. The
    `detail` is a sentence about *which* line failed, because a refusal that cannot be reproduced by the
    reader who got it is a verdict with no path back.
    """
    parsed = parse_pointer(blob)
    if parsed is not None:
        return {"state": POINTER, "detail": "", **parsed}
    body = blob.strip(b"\0")
    if not body.startswith(LFS_POINTER_MARKER):
        return {"state": NOT_POINTER, "oid_sha256": None, "declared_size_bytes": None,
                "detail": f"{len(blob)} bytes that do not open with the pointer's version line"}
    lines = body.split(b"\n")
    while lines and lines[-1] == b"":
        lines.pop()
    # The refusal describes the shape of what it rejected and never echoes it. A generator that quotes the
    # offending line puts the refused value back in front of the reader — in `presentation`'s case, into the
    # table whose only honest row is "no object is declared" — and `tests/test_presentation.py`'s repeated
    # -declaration case is precisely a check that the refused declaration is not printed. So: lengths, order
    # and expectations, no bytes.
    if len(lines) < 3:
        why = (f"the text holds {len(lines)} line(s) after the version line; a pointer declares an `oid` "
               "and a `size`, in that order, one per line")
    elif not _OID_LINE_RE.match(lines[1]):
        why = ("the second line is not `oid sha256:` followed by exactly 64 lowercase hex digits "
               f"(it is {len(lines[1])} bytes)")
    elif not _SIZE_LINE_RE.match(lines[2]):
        why = (f"the third line is not `size ` followed by decimal digits (it is {len(lines[2])} bytes)")
    else:
        why = (f"the three lines are individually well-formed and the text still is not a pointer: it holds "
               f"{len(lines)} lines, so a field is repeated or trailing content follows the size")
    return {"state": POINTER_MARKER_REFUSED, "oid_sha256": None, "declared_size_bytes": None,
            "detail": f"{len(blob)} bytes open with the pointer's version line and the grammar refuses them: "
                      + why}


def _coverage(usable: dict, read_bytes: int) -> dict:
    """For each layout the table is consistent with, what the read window actually reached.

    An entry is *covered* when the whole of its declared range lies inside the bytes that were read.
    Nothing here claims anything about an uncovered entry beyond its own header fields: the offset and
    size are what the container says, and PC5 has not seen the bytes those numbers point at.
    """
    out: dict = {}
    for layout, block in usable.items():
        covered = 0
        uncovered_bytes = 0
        for entry in block["entries"]:
            length = entry.get("size_bytes")
            if length is None:
                length = entry.get("compressed_size_bytes", 0)
            end = int(entry["offset_bytes"]) + int(length)
            if end <= read_bytes:
                covered += 1
            else:
                uncovered_bytes += end - read_bytes
        total = len(block["entries"])
        out[layout] = {"entries": total, "covered_by_read_window": covered,
                       "bytes_past_read_window": uncovered_bytes,
                       "partially_inspectable": 0 < covered < total or (total and covered < total)}
    return out


# The bound is a parameter rather than a module constant for one reason: `PupContainer.VerifyIntegrity` in
# the app takes the same `maxHashBytes`, and `tools/pup_fixture.py` drives a case through it so that the
# refusal state is cross-checked between the two readers instead of asserted by one of them about itself.
def _integrity(path: str, report: dict, expect_oid: str | None, max_hash_bytes: int) -> dict:
    """Do the bytes at this path hash to the digest the caller expected? Identity, nothing more.

    The state machine is deliberately blunt, because the failure mode this guards is a *confident*
    integrity field: `not_requested` and `not_computed` are answers about the tool's inputs and limits,
    `not_a_payload` is the pointer case — where the file's own digest is a number about 135 bytes of text
    and the declared object id is a number about a gigabyte nobody read — and only `match`/`mismatch`
    speak about bytes that were actually hashed.
    """
    if not expect_oid:
        return {"state": "not_requested",
                "detail": "no expected digest was supplied, so nothing was compared",
                "ceiling": INTEGRITY_CEILING_NOT_REQUESTED}
    expected = expect_oid.split(":", 1)[-1].strip().lower()
    if report.get("verdict") == POINTER_ONLY:
        declared = str(report.get("oid_sha256", "")).lower()
        return {"state": "not_a_payload",
                "expected_sha256": expected,
                "declared_oid_sha256": declared or None,
                "declaration_agrees": (declared == expected) if declared else None,
                "detail": ("the file at this path is a Git LFS pointer: its bytes are the pointer text, and the "
                           "declared object id names bytes that are not here, so no comparison of *these* bytes "
                           "to that digest is possible"),
                "ceiling": INTEGRITY_CEILING_NOT_A_PAYLOAD}
    size = int(report.get("size_bytes", 0))
    if size > max_hash_bytes:
        return {"state": "not_computed",
                "expected_sha256": expected,
                "size_bytes": size,
                "hash_ceiling_bytes": max_hash_bytes,
                "detail": (f"the file is {size} bytes and the hash ceiling is {max_hash_bytes}; raise "
                           "--max-hash-bytes to hash it anyway"),
                "ceiling": INTEGRITY_CEILING_NOT_COMPUTED}
    digest = sha256_file(path)
    state = "match" if digest == expected else "mismatch"
    return {"state": state,
            "algorithm": "sha256",
            "expected_sha256": expected,
            "computed_sha256": digest,
            "hashed_bytes": size,
            "detail": (f"the {size} bytes at this path hash to {digest}" if state == "match" else
                       f"the {size} bytes at this path hash to {digest}, not the expected {expected}"),
            "ceiling": INTEGRITY_CEILING_HASHED}


def _entries_2013(head: bytes, size: int) -> tuple[list[dict], str | None]:
    """The 2013 unpacker's layout: 0x20 header, 512-byte block offsets, 32-byte names at record +0x10."""
    if len(head) < HEADER_2013_SIZE:
        return [], "truncated-header"
    version, flags, count, total_blocks = struct.unpack_from("<IIII", head, 4)
    if count == 0 or count > MAX_ENTRIES:
        return [], f"entry count {count} is outside 1..{MAX_ENTRIES}"
    if total_blocks * BLOCK > size:
        return [], f"declared {total_blocks} blocks is {total_blocks * BLOCK} bytes in a {size}-byte file"
    if total_blocks * BLOCK < DATA_START_2013 + count * RECORD_SIZE:
        return [], "the declared container is shorter than its own table"
    names = []
    entries: list[dict] = []
    for index in range(count):
        at = HEADER_2013_SIZE + index * RECORD_SIZE
        if at + RECORD_SIZE > len(head):
            return [], "table-runs-past-the-read-window"
        block, entry_size, _u0, _u1 = struct.unpack_from("<IIII", head, at)
        raw = head[at + 0x10:at + RECORD_SIZE]
        name = raw.split(b"\0")[0].decode("ascii", "replace")
        if raw and raw[len(name):].strip(b"\0"):
            return [], f"entry {index} has bytes after its name's terminator"
        if not PLAUSIBLE_NAME_RE.match(name):
            return [], f"entry {index} names {name!r}, which is not a plausible 8.3-style file name"
        if block < DATA_START_2013 // BLOCK:
            return [], f"entry {index} points at block {block}, inside the table area"
        if block * BLOCK + entry_size > total_blocks * BLOCK:
            return [], f"entry {index} runs past the declared container"
        if block * BLOCK + entry_size > size:
            return [], f"entry {index} declares {entry_size} bytes at {block * BLOCK} in a {size}-byte file"
        names.append(name)
        entries.append({"index": index, "name": name, "offset_bytes": block * BLOCK,
                        "size_bytes": entry_size})
    if len(set(names)) != len(names):
        return [], "two entries carry the same name"
    # Checked last in both readers: a zero version is a reason to refuse the file, not a reason to stop
    # reading it, and a reader that bails before validating the table cannot report what else is wrong.
    return entries, None if version else "header version is zero"


def _entries_2026(head: bytes, size: int) -> tuple[list[dict], str | None]:
    """The 2026 post's layout: 64-bit header/data sizes at 0x10/0x18, 64-bit entry fields at 0x30."""
    if len(head) < FILE_TABLE_OFFSET:
        return [], "truncated-header"
    version, mode, count = struct.unpack_from("<III", head, 4)
    header_size, data_size = struct.unpack_from("<QQ", head, 0x10)
    if count == 0 or count > MAX_ENTRIES:
        return [], f"entry count {count} is outside 1..{MAX_ENTRIES}"
    if header_size != FILE_TABLE_OFFSET:
        return [], f"header size {header_size} is not the {FILE_TABLE_OFFSET} the table starts at"
    if data_size > size:
        return [], f"declares a {data_size}-byte container in a {size}-byte file"
    if data_size < FILE_TABLE_OFFSET + count * RECORD_SIZE:
        return [], "the declared container is shorter than its own table"
    entries: list[dict] = []
    cursor = FILE_TABLE_OFFSET + count * RECORD_SIZE
    seen_ids: list[int] = []
    for index in range(count):
        at = FILE_TABLE_OFFSET + index * RECORD_SIZE
        if at + RECORD_SIZE > len(head):
            return [], "table-runs-past-the-read-window"
        entry_id, compressed, uncompressed, offset, flags = struct.unpack_from("<QQQQI", head, at)
        if offset + compressed > data_size:
            return [], f"entry {index} declares {compressed} bytes at {offset} in a {data_size}-byte container"
        if offset < cursor:
            return [], f"entry {index} overlaps data the table or a predecessor occupies"
        if flags & ~0x7:
            return [], f"entry {index} sets flag bits outside the documented 0b111"
        cursor = offset + compressed
        seen_ids.append(entry_id)
        entries.append({"index": index, "entry_id": f"0x{entry_id:016x}", "compressed_size_bytes": compressed,
                        "uncompressed_size_bytes": uncompressed, "offset_bytes": offset, "flags": flags,
                        "flags_meaning": {"compressed": bool(flags & 1), "signed": bool(flags & 2),
                                          "encrypted": bool(flags & 4)}})
    if uncompressed_overlong := [e for e in entries if e["uncompressed_size_bytes"] < e["compressed_size_bytes"]]:
        return [], f"{len(uncompressed_overlong)} entry/ies claim to decompress to less than they occupy"
    return entries, None if version else "header version is zero"


def inspect(path: str, *, expect_oid: str | None = None,
            max_hash_bytes: int = MAX_HASH_BYTES) -> dict:
    """The verdict, plus the sentence that bounds it. Never edited by hand at the call site.

    Every verdict has a ceiling and an unmapped verdict is a `KeyError` rather than a silently missing
    warning: a report whose reader has to remember to add the caveat is a report that eventually ships
    without one, which is how a parsed container becomes a claimed boot.
    """
    report = _inspect(path)
    report["not_proven"] = CEILING[report["verdict"]]
    report["integrity"] = _integrity(path, report, expect_oid, max_hash_bytes)
    return report


def _inspect(path: str) -> dict:
    """One bounded, read-only look at a file that may or may not be a PUP. See the module text."""
    report: dict = {
        "tool": f"pc5-pup {TOOL_VERSION}",
        "path": os.path.abspath(path) if path else None,
        "limitations": [
            "structure and boundaries only: nothing here identifies an operating system, a kernel, a "
            "bootable volume or a firmware version",
            "no decryption, no signature work and no key handling: this tool stops at the container",
            f"at most {MAX_READ_BYTES} bytes are read, so a verdict is about the header and table region; "
            "the payload's own bytes were not examined",
        ],
    }
    if not path or not os.path.exists(path):
        report["verdict"] = ABSENT
        report["detail"] = "no file at the configured path"
        return report

    # A path can exist and still not be a readable file: a directory is the ordinary case, and the CI
    # step that points at an unset `FirmwarePath` produced exactly this. The C# reader answers with
    # `absent`; a Python analyst that raises instead is the drift this pair exists to prevent, so the
    # sentence shape is shared, not only the verdict.
    try:
        size = os.path.getsize(path)
        head = read_head(path)
    except OSError as error:
        report["verdict"] = UNREADABLE
        report["detail"] = f"the path exists and opened as nothing: {type(error).__name__}"
        return report

    report["size_bytes"] = size
    report["header_hex"] = head[:48].hex()

    pointer = parse_pointer(head)
    if pointer is not None:
        report["verdict"] = POINTER_ONLY
        report.update(pointer)
        report["pointer_sha256"] = sha256_file(path)
        report["payload_bytes_read"] = 0
        report["detail"] = (f"the file is a Git LFS pointer naming a {pointer['declared_size_bytes']}-byte "
                            "object; the declared hash is the store's identifier for that object, and PC5 has "
                            "not read a single byte of it")
        report["limitations"].append(
            "the pointer's own sha256 is reported separately from the declared object id: they are different "
            "numbers about different files and must never be recorded as if they were the same")
        return report

    if not head.startswith(SLB2_MAGIC):
        report["verdict"] = NOT_PUP
        report["prefix_sha256"], report["prefix_bytes"] = sha256_prefix(path)
        report["detail"] = f"the file opens with {head[:4].hex()}, not the 534c4232 the format fixes at 0"
        return report

    report["prefix_sha256"], report["prefix_bytes"] = sha256_prefix(path)
    tail = head[FILE_TABLE_OFFSET:]
    report["table_entropy"] = entropy(tail)
    report["table_sample_bytes"] = len(tail)

    if len(head) < FILE_TABLE_OFFSET + RECORD_SIZE:
        report["verdict"] = TRUNCATED
        report["detail"] = (f"the file ends {len(head)} bytes in, before one 0x{RECORD_SIZE:X}-byte table record "
                            f"could be read at 0x{FILE_TABLE_OFFSET:X}")
        return report

    # Both published layouts put the entry count at 0x0C, so "the table this file announces does not
    # fit in the file" is a statement that needs no layout to be chosen first. It is checked here,
    # rather than inferred from whichever problem string a probe happened to return, because a verdict
    # that depends on matching words in a message is a verdict that changes when a message is reworded.
    declared_count = struct.unpack_from("<I", head, 0x0C)[0]
    # The shortest container that could hold that table is measured from the *earliest* table start any
    # published layout uses, not from the wiki's 0x30: the 2013 layout puts its records at 0x20, so a
    # check written against 0x30 would call a valid 2013 file truncated whenever its size landed inside
    # that 16-byte gap. A layout-agnostic verdict may only use facts every layout shares.
    earliest_table = min(HEADER_2013_SIZE, FILE_TABLE_OFFSET)
    table_bytes = earliest_table + declared_count * RECORD_SIZE
    if 0 < declared_count <= MAX_ENTRIES and size < table_bytes:
        report["declared_entry_count"] = declared_count
        report["verdict"] = TRUNCATED
        report["detail"] = (f"the header announces {declared_count} table records, which need at least "
                            f"{table_bytes} bytes counted from the earliest table start ({earliest_table:#x}), "
                            f"and the file is {size}")
        return report

    probed: dict = {}
    for name, probe in (("slb2-2013", _entries_2013), ("slb2-2026", _entries_2026)):
        entries, problem = probe(head, size)
        probed[name] = {"entries": entries} if problem is None else {"problem": problem}
    usable = {k: v for k, v in probed.items() if "entries" in v}
    problems = {k: v["problem"] for k, v in probed.items() if "problem" in v}

    if usable:
        report["verdict"] = HEADER_OK
        report["layouts_consistent"] = sorted(usable)
        report["entries"] = {k: v["entries"] for k, v in usable.items()}
        report["entry_count"] = {k: len(v["entries"]) for k, v in usable.items()}
        # "The table is legible" and "the payload behind the table has been seen" are different claims, and
        # a report that cannot tell them apart is how a 64 KiB read window becomes a "verified package" in
        # someone's summary. The window is fixed and known, so the split is arithmetic, not judgement.
        report["coverage"] = _coverage(usable, len(head))
        report["problems"] = problems
        report["detail"] = ("the magic is present and the table region is consistent with "
                            + ", ".join(sorted(usable))
                            + "; consistency is not decryption, and the entries' contents were not examined")
        return report

    report["layouts_consistent"] = []
    report["problems"] = problems
    if len(tail) >= OPAQUE_MIN_BYTES and report["table_entropy"] >= OPAQUE_ENTROPY:
        report["verdict"] = TABLE_OPAQUE
        report["detail"] = (f"the magic is present but the {len(tail)} readable bytes after it carry "
                            f"{report['table_entropy']} bits per byte, which is what ciphertext looks like; no "
                            "layout is asserted, because none can be")
        return report
    report["verdict"] = TABLE_UNREADABLE
    report["detail"] = ("the magic is present and no published entry layout is consistent with the table "
                        "region: " + "; ".join(f"{k}: {v}" for k, v in problems.items()))
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="inspect a PS5 update container, read-only")
    ap.add_argument("--input", required=True)
    ap.add_argument("--json-out")
    ap.add_argument("--expect-oid", default=None,
                    help="compare the bytes at --input against this sha256 (bare hex, or `sha256:<hex>`); a "
                         "digest labelled as any other algorithm is refused rather than compared")
    ap.add_argument("--max-hash-bytes", type=int, default=MAX_HASH_BYTES,
                    help=f"largest file this tool will hash whole (default {MAX_HASH_BYTES})")
    args = ap.parse_args(argv)
    # Refused before a report is opened or written: a run that exits nonzero *and* leaves a JSON file behind
    # hands the next reader a stale verdict to file.
    problem = expect_oid_problem(args.expect_oid)
    if problem:
        ap.error(problem)
    report = inspect(args.input, expect_oid=args.expect_oid, max_hash_bytes=args.max_hash_bytes)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
    print(f"pup: {report['verdict']} - {report.get('detail', '')}")
    # The ceiling is printed, not filed-and-forgotten: whoever reads this line in a terminal is the same
    # person the report warns, and a caveat only present in the JSON is a caveat nobody reads.
    print(f"     does not prove: {report['not_proven']}")
    integrity = report["integrity"]
    print(f"     integrity: {integrity['state']} - {integrity['detail']}")
    if report["verdict"] == POINTER_ONLY:
        print(f"     declared {report['declared_size_bytes']} bytes, this file is {report['size_bytes']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
