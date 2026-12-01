#!/usr/bin/env python3
"""Synthetic PS5 update-container (SLB2 / "PUP") writer, for tests and negative controls.

Why this file exists
-------------------
The project's rule, learned the hard way in the ISO audit: a fixture written from the code it
tests cannot disagree with that code. Every byte position this repository asserts about a PUP has
to come from a *published description of the format*, and the test that pins the reader has to be
able to see the writer's bytes as a second source. So the writer lives here, next to the reader,
and it is deliberately simple and explicit: it lays out the table at the offsets the sources give,
and nothing else.

The two layouts implemented are the two that exist in public, and they disagree:

* ``slb2-2013`` — the outer container as described by ``yifanlu/slb2tools`` (``slb2unpack.c``,
  2013, GPL-2.0), which is the code lineage the PS4-era ``SLB2`` packer used: a 0x20-byte header,
  data starting at 0x200, and 0x30-byte records holding a *512-byte block* offset, a byte size,
  two unknown words and a 32-byte name.
* ``slb2-2026`` — a 0x30-byte header with a 64-bit entry count, header size and data size, and
  0x30-byte records of (entry id, compressed size, uncompressed size, byte offset, flags). It
  circulated in a 2026 community post about a 5.50 update package and is **not** reflected in the
  PS5 Developer Wiki, whose PUP page documents only the magic at 0x00 and "a file table at 0x30".

Neither is adopted as fact by PC5. `tools/pup_format.py` probes both and reports which one the
bytes are consistent with, and the discrepancy is the finding. This writer exists so that
"consistent with" means something testable.

Refusals, on purpose
--------------------
This tool writes headers and tables; it writes no payload that claims to be Sony code, and it has
no notion of encryption, keys or signatures. ``--opaque`` fills the region after the header with
high-entropy filler so a reader can be tested against the case where the table is not readable at
all, which is what one research note reports for retail packages.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys

SECTOR = 512
SLB2_MAGIC = b"SLB2"

#: Where a table begins, shared with the reader's constant of the same name.
FILE_TABLE_OFFSET = 0x30

#: Where the magic lives: the PS5 Developer Wiki's PUP page gives exactly two offsets, this one and
#: the table's. They are the only positions this writer and the reader are allowed to *share* — every
#: other number here is one community layout's opinion, and the test that pins the shared pair is what
#: keeps an opinion from becoming a definition by being copied twice.
SLB2_OFFSET = 0x00

#: The 0x20-byte header and the 0x30-byte record, as the 2013 unpacker's struct declares them.
LAYOUT_2013_HEADER = 0x20
LAYOUT_2013_RECORD = 0x30
LAYOUT_2013_DATA_START = 0x200

#: The 0x30-byte header and 0x30-byte record described by the 2026 community post.
LAYOUT_2026_HEADER = 0x30
LAYOUT_2026_RECORD = 0x30


def _name32(name: str) -> bytes:
    raw = name.encode("ascii", "replace")
    if len(raw) > 31:
        raise SystemExit(f"the 2013 layout gives a name 32 bytes including the terminator: {name!r}")
    return raw.ljust(32, b"\0")


def build_2013(entries: list[tuple[str, bytes]], *, version: int = 1, flags: int = 0) -> bytes:
    """Pack ``entries`` in the layout the 2013 unpacker reads: block offsets, byte sizes, names."""
    head = LAYOUT_2013_DATA_START
    table = bytearray()
    blobs = bytearray()
    blocks_used = head // SECTOR
    for name, data in entries:
        padded = bytes(data)
        if len(padded) % SECTOR:
            padded = padded + bytes(SECTOR - (len(padded) % SECTOR))
        table += struct.pack("<IIII", blocks_used, len(data), 0, 0) + _name32(name)
        blobs += padded
        blocks_used += len(padded) // SECTOR
    header = bytearray(LAYOUT_2013_HEADER)
    header[0:4] = SLB2_MAGIC
    struct.pack_into("<IIII", header, 4, version, flags, len(entries), blocks_used)
    # The table sits immediately after the 0x20-byte header, and the padding that carries it to the
    # first data block is written *after* the table: the 2013 reader takes the table's position from the
    # header's end, so a writer that pads first would put the records where no reader looks.
    if LAYOUT_2013_HEADER + len(table) > head:
        raise SystemExit("the entry table does not fit between the header and the first data block")
    out = bytearray(header)
    out += table
    out = out.ljust(head, b"\0")
    out += blobs
    return bytes(out)


def build_2026(entries: list[tuple[int, bytes, int]], *, version: int = 1, mode: int = 0,
               opaque: bool = False) -> bytes:
    """Pack ``entries`` in the layout the 2026 post describes: 64-bit sizes and byte offsets.

    Each entry is ``(entry_id, data, flags)``. ``opaque`` replaces the table with filler of the
    same length, which is how a reader is tested against a package whose table is not plaintext.
    """
    head = LAYOUT_2026_HEADER
    total = head
    table_len = LAYOUT_2026_RECORD * (len(entries) + 1)
    data_start = head + table_len
    if data_start % SECTOR:
        data_start += SECTOR - (data_start % SECTOR)
    cursor = data_start
    placed = []
    blobs = bytearray()
    for entry_id, data, flags in entries:
        placed.append((entry_id, len(data), len(data), cursor, flags))
        blobs += bytes(data)
        if len(blobs) % SECTOR:
            blobs += bytes(SECTOR - (len(blobs) % SECTOR))
        cursor = data_start + len(blobs)
    table = bytearray()
    for entry_id, csize, usize, offset, flags in placed:
        record = struct.pack("<QQQQI", entry_id, csize, usize, offset, flags) + bytes(12)
        table += record
    header = bytearray(LAYOUT_2026_HEADER)
    header[0:4] = SLB2_MAGIC
    struct.pack_into("<II", header, 4, version, mode)
    struct.pack_into("<I", header, 0x0C, len(entries))
    struct.pack_into("<Q", header, 0x10, head)
    struct.pack_into("<Q", header, 0x18, cursor)
    pad = data_start - len(header) - len(table)
    if pad < 0:
        raise SystemExit("the entry table overlaps the first data block")
    image = bytes(header) + bytes(table) + bytes(pad) + bytes(blobs)
    if opaque:
        # The shape one research note reports for retail packages: a short plaintext header, and
        # ciphertext from the file table onward. Filling only the table would leave plaintext payloads
        # behind and let a reader "find" structure that is not there, so everything after the header
        # goes, at the same total length.
        image = image[:FILE_TABLE_OFFSET] + high_entropy(len(image) - FILE_TABLE_OFFSET)
    return image


def high_entropy(count: int) -> bytes:
    """Deterministic uniform bytes, so an entropy verdict has something real to measure.

    A 64-bit xorshift LCG. Weak filler here would test the reader's arithmetic instead of its
    judgement, because a low-spread region cannot reach the entropy ciphertext reaches.
    """
    state = 0x2545F4914F6CDD1D
    out = bytearray()
    while len(out) < count:
        state ^= (state << 13) & 0xFFFFFFFFFFFFFFFF
        state ^= state >> 7
        state ^= (state << 17) & 0xFFFFFFFFFFFFFFFF
        out += state.to_bytes(8, "little")
    return bytes(out[:count])


def _synthetic_payload(tag: bytes, size: int) -> bytes:
    """Deterministic filler that is not anyone's code: a repeating tag, then zeros."""
    out = bytearray()
    while len(out) < size:
        out += tag
    return bytes(out[:size])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="write a synthetic PS5 update container for tests")
    ap.add_argument("--layout", choices=("2013", "2026"), default="2013")
    ap.add_argument("--output", required=True)
    ap.add_argument("--info", help="write a JSON description of what was written here")
    ap.add_argument("--entries", type=int, default=2, help="how many entries to synthesize")
    ap.add_argument("--entry-size", type=int, default=4096)
    ap.add_argument("--opaque", action="store_true",
                    help="2026 only: replace the entry table with high-entropy filler")
    ap.add_argument("--truncate", type=int, default=0,
                    help="cut the file to this many bytes after writing, to make a truncated image")
    args = ap.parse_args(argv)

    if args.layout == "2013":
        entries = [(f"PS5UPDATE{i + 1}.PUP", _synthetic_payload(b"PC5SYN", args.entry_size))
                   for i in range(args.entries)]
        image = build_2013(entries)
        described = {"layout": "slb2-2013", "entries": [{"name": n, "size": len(d)}
                                                        for n, d in entries]}
    else:
        entries = [(0x100 + 0x100 * i, _synthetic_payload(b"PC5SYN", args.entry_size), 0)
                   for i in range(args.entries)]
        image = build_2026(entries, opaque=args.opaque)
        described = {"layout": "slb2-2026", "opaque_table": bool(args.opaque),
                     "entries": [{"id": hex(e), "size": len(d)} for e, d, _ in entries]}

    if args.truncate:
        image = image[:args.truncate]

    os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)
    with open(args.output, "wb") as fh:
        fh.write(image)
    if args.info:
        described["bytes"] = len(image)
        with open(args.info, "w", encoding="utf-8") as fh:
            json.dump(described, fh, indent=2, sort_keys=True)
            fh.write("\n")
    print(f"mkpup: wrote {args.output} ({len(image)} bytes, layout {described['layout']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
