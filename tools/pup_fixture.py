#!/usr/bin/env python3
"""Generate the cross-language fixture that pins the two PUP readers to each other.

Why a generated file
--------------------
The project's standing rule from the ISO audit is that a fixture written by the code under test
cannot disagree with it. That rule has a second half this file exists for: PC5 reads a firmware
container twice -- once in ``tools/pup_format.py`` (the offline analyst, the authority for this
repository's evidence) and once in ``app/src/PC5.Core/Firmware/PupContainer.cs`` (the copy the
Windows app uses at runtime). Two readers written by hand from the same prose drift: one gets
stricter, one gets lenient, and no single-language test notices, because each agrees with its own
author's reading of the format.

So the expected values are not hand-typed. They are *produced by the Python reader* from byte blobs
produced by the Python writer, and emitted into a C# file as literal expectations. The Python suite
then asserts that this file still matches what the reader produces today. A change in either language
that alters a verdict turns a test red in the other one, which is the only arrangement in which "the
two readers agree" is a checked claim rather than an intention.

Regenerate after any change to the reader, the writer, or the case list::

    make pup-fixture
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import mkpup  # noqa: E402
import pup_format  # noqa: E402

JSON_PATH = REPO / "tests" / "fixtures" / "pup_cross_language.json"
CSHARP_PATH = REPO / "app" / "tests" / "PC5.Core.Tests" / "PupCrossLanguageFixture.cs"

GENERATOR = "tools/pup_fixture.py"

#: The Python verdicts, in the order ``inspect`` decides them, and the C# enum member naming the same
#: decision. A verdict with no row here is a divergence waiting to be silently dropped, so the
#: generator refuses to emit one -- the mapping is checked, not assumed.
VERDICT_TO_ENUM = {
    pup_format.ABSENT: "Absent",
    pup_format.POINTER_ONLY: "PointerOnly",
    pup_format.NOT_PUP: "NotAPup",
    pup_format.HEADER_OK: "HeaderReadable",
    pup_format.TABLE_OPAQUE: "TableOpaque",
    pup_format.TABLE_UNREADABLE: "TableUnreadable",
    pup_format.TRUNCATED: "Truncated",
}


def cases() -> list[tuple[str, bytes]]:
    """(name, bytes) for every case the two readers must agree on, including the refusals."""
    out: list[tuple[str, bytes]] = []
    add = out.append

    # The repository's own artifact, as it sits: the case the whole subsystem exists for.
    add(("pointer_repo", (REPO / "PS5UPDATE.PUP").read_bytes()))
    # Pointer-shaped text that is *not* a pointer. A lenient field scan and an exact grammar part
    # company here, which is exactly the kind of cross-language drift this file pins.
    add(("pointer_reordered",
         b"version https://git-lfs.github.com/spec/v1\nsize 512\noid sha256:" + b"a" * 64 + b"\n"))
    add(("pointer_with_junk",
         b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"b" * 64
         + b"\nsize 512\nextra\n"))
    add(("not_a_pup", b"NOPE" + bytes(2048)))
    add(("empty", b""))

    add(("ok_2013", mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 40), ("PS5UPDATE2.PUP", b"AB" * 30)])))
    add(("trunc_2013_header_only", mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 40)])[:0x10]))
    four = mkpup.build_2013([(f"F{i}.BIN", b"PC5SYN" * 4) for i in range(4)])
    add(("trunc_2013_count", four[:0xC0]))
    noise = bytearray(mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 40)]))
    noise[0x30:0x50] = bytes([0x01, 0x7F, 0x80] * 10 + [0x01, 0x01])
    add(("noise_names_2013", bytes(noise)))
    overflow = bytearray(mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 40)]))
    overflow[0x30:0x50] = (b"SHORT.PUP\0overflow-bytes-here").ljust(32, b"\0")
    add(("name_overflow_2013", bytes(overflow)))
    add(("duplicate_names_2013", mkpup.build_2013([("SAME.PUP", b"A" * 512), ("SAME.PUP", b"B" * 512)])))
    zero_version = bytearray(mkpup.build_2013([("A.BIN", b"A" * 512)]))
    zero_version[4:8] = (0).to_bytes(4, "little")
    add(("zero_version_2013", bytes(zero_version)))
    huge_count = bytearray(mkpup.build_2013([("A.BIN", b"A" * 512)]))
    huge_count[0x0C:0x10] = (pup_format.MAX_ENTRIES + 1).to_bytes(4, "little")
    add(("huge_count_2013", bytes(huge_count) + bytes(0x400)))
    short_blocks = bytearray(mkpup.build_2013([("A.BIN", b"A" * 512)]))
    # One 512-byte block cannot hold a header, a table and an entry: the arithmetic that rejects this
    # is the only thing standing between a small hostile file and a "readable table" verdict.
    short_blocks[0x10:0x14] = (1).to_bytes(4, "little")
    add(("short_blocks_2013", bytes(short_blocks)))

    add(("ok_2026", mkpup.build_2026([(0x1000, b"K" * 2048, 5), (0x4000, b"V" * 1024, 0)])))
    # The opaque case keeps a 4 KiB payload: the reader only calls a region ciphertext-shaped when
    # there are at least OPAQUE_MIN_BYTES of it to measure, and that floor is part of what is pinned.
    add(("opaque_2026", mkpup.build_2026([(0x100, b"A" * 4096, 0)], opaque=True)))
    overlap = bytearray(mkpup.build_2026([(0x100, b"A" * 2048, 0), (0x200, b"B" * 2048, 0)]))
    first = int.from_bytes(overlap[0x30 + 0x18:0x30 + 0x20], "little")
    overlap[0x60 + 0x18:0x60 + 0x20] = first.to_bytes(8, "little")
    add(("overlap_2026", bytes(overlap)))
    flags = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
    flags[0x30 + 0x20:0x30 + 0x24] = (1 << 9).to_bytes(4, "little")
    add(("bad_flags_2026", bytes(flags)))
    header_size = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
    header_size[0x10:0x18] = (0x28).to_bytes(8, "little")
    add(("bad_header_size_2026", bytes(header_size)))
    uncompressable = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
    uncompressable[0x30 + 0x10:0x30 + 0x18] = (16).to_bytes(8, "little")  # "uncompressed" < "compressed"
    add(("shrinks_on_decompress_2026", bytes(uncompressable)))
    zero_version_2026 = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
    zero_version_2026[4:8] = (0).to_bytes(4, "little")
    add(("zero_version_2026", bytes(zero_version_2026)))
    return out


def _slim(report: dict) -> dict:
    """Only the fields both readers produce, under the names the C# record uses.

    The two layouts name their size field differently, and this function is where that is reconciled:
    the C# side gets one word for it, so a rename in one reader's entry dict surfaces here as a
    KeyError rather than as a silently missing field in a generated file nobody re-reads.
    """
    entries = []
    for layout in report.get("layouts_consistent", []):
        for entry in report.get("entries", {}).get(layout, []):
            size = entry["size_bytes"] if layout == "slb2-2013" else entry["compressed_size_bytes"]
            entries.append({"layout": layout, "index": entry["index"], "name": entry.get("name"),
                            "entry_id": entry.get("entry_id"), "offset_bytes": entry["offset_bytes"],
                            "size_bytes": size, "flags": entry.get("flags", 0)})
    return {
        "verdict": report["verdict"],
        "table_entropy": report.get("table_entropy"),
        "table_sample_bytes": report.get("table_sample_bytes"),
        "layouts_consistent": report.get("layouts_consistent", []),
        "declared_sha256": report.get("oid_sha256"),
        "declared_payload_bytes": report.get("declared_size_bytes"),
        "entries": entries,
    }


def build() -> dict:
    """The fixture document: every case's bytes, and what the Python reader says about them."""
    payload = {"generator": GENERATOR,
               "reader": "tools/pup_format.py",
               "note": "regenerate with `make pup-fixture`; the expectations are the Python reader's own "
                       "output rather than hand-typed values, and tests/test_pup_format.py fails if this "
                       "file or the generated C# drifts from it",
               "cases": []}
    for name, blob in cases():
        if blob:
            path = Path("/tmp") / f"pc5-fixture-{name}.PUP"
            path.write_bytes(blob)
        else:
            # An empty file is one of the cases; a zero-byte temp file and no file at all must not be
            # conflated, so the empty case is written like every other one.
            path = Path("/tmp") / f"pc5-fixture-{name}.PUP"
            path.write_bytes(blob)
        try:
            slim = _slim(pup_format.inspect(str(path)))
        finally:
            path.unlink(missing_ok=True)
        if slim["verdict"] not in VERDICT_TO_ENUM:
            raise SystemExit(f"{name}: verdict {slim['verdict']!r} has no C# counterpart; the mapping "
                             "would silently drop it")
        # ``total_bytes`` is what the C# side passes as the file size, recorded rather than derived so a
        # blob exceeding the read window is visible as such inside the fixture itself.
        slim["name"] = name
        slim["total_bytes"] = len(blob)
        slim["over_reads_the_window"] = len(blob) > pup_format.MAX_READ_BYTES
        slim["base64"] = encode_blob(blob)
        slim["uncompressed_bytes"] = len(blob)
        payload["cases"].append(slim)
    return payload


def _cs_string(value: str | None) -> str:
    if value is None:
        return "null"
    return json.dumps(value)


def _cs_int(value: int | None, suffix: str = "L") -> str:
    return "null" if value is None else f"{value}{suffix}"


def _cs_double(value: float | None) -> str:
    return "null" if value is None else f"{value}"


def encode_blob(blob: bytes) -> str:
    """base64 of a gzip stream, because most of a synthetic container is fill.

    The generated C# file lives in a tree whose own gate keeps every source file under 64 KiB and
    reviewable in a diff. Raw base64 of these cases was 136 KiB, almost all of it runs of `AAAA`; the
    compression is not an optimisation, it is what lets a fixture of *bytes* live in a source tree at all.
    """
    return base64.b64encode(gzip.compress(blob, 9, mtime=0)).decode("ascii")


def _base64_chunks(text: str, width: int = 76) -> str:
    """Split a long base64 literal so the generated file stays reviewable line by line."""
    pieces = [text[i:i + width] for i in range(0, len(text), width)] or [""]
    if len(pieces) == 1:
        return _cs_string(pieces[0])
    body = ",\n                ".join(_cs_string(piece) for piece in pieces)
    return f"string.Concat(\n                {body})"


HEADER = """using System.Globalization;
using Pc5.Core.Firmware;

namespace Pc5.Core.Tests;

/*
 * GENERATED FILE -- do not edit by hand. Source of truth: {generator}
 * Regenerate with `make pup-fixture`.
 *
 * Every expectation below is the *Python* reader's verdict on the same bytes, produced by
 * tools/pup_format.py from a blob written by tools/mkpup.py. The point of pasting them here is that
 * the runtime reader and the offline analyst must reach the same conclusion from the same input: two
 * hand-written parsers of an under-documented format drift towards different leniency, and no
 * single-language test sees it. If a rule changes, regenerate this file and say why in the commit.
 *
 * `PupCrossLanguageTests` consumes the table below; `tests/test_pup_format.py` re-derives this whole
 * file from the Python reader and fails if the text here no longer matches, which is what stops
 * someone from editing an expectation here to make a C# change pass.
 */
public static class PupCrossLanguageFixture
{{
    /// <summary>One case: the bytes, the file size to claim for them, and what the other reader decided.</summary>
    public sealed record Case(
        string Name,
        byte[] Bytes,
        long FileSizeBytes,
        PupContainerVerdict Verdict,
        double? TableEntropy,
        int? TableSampleBytes,
        string[] LayoutsConsistent,
        string? DeclaredSha256,
        long? DeclaredPayloadBytes,
        PupTableEntry[] Entries);

    public static readonly Case[] Cases =
    {{
{cases}
    }};

    /// <summary>
    /// Entropy formatted the way the Python report prints it. Both sides compare the rounded digits, so
    /// a float-representation difference cannot fail a cross-language check for a reason that has
    /// nothing to do with the verdict.
    /// </summary>
    public static string FormatEntropy(double entropy) =>
        entropy.ToString("0.000", CultureInfo.InvariantCulture);

    /// <summary>Recover a case's bytes from the fixture's base64-of-gzip form.</summary>
    public static byte[] Blob(string encoded)
    {{
        using var compressed = new MemoryStream(Convert.FromBase64String(encoded));
        using var decompress = new System.IO.Compression.GZipStream(compressed, System.IO.Compression.CompressionMode.Decompress);
        using var plain = new MemoryStream();
        decompress.CopyTo(plain);
        return plain.ToArray();
    }}
}}
"""


def csharp_source(payload: dict) -> str:
    """A C# table of literal expectations: no parser, and no logic shared with the reader under test."""
    rows = []
    for case in payload["cases"]:
        entry_lines = ",\n".join(
            "                new PupTableEntry({index}, {name}, {entry_id}, {offset}, {size}, {flags})".format(
                index=entry["index"], name=_cs_string(entry["name"]),
                entry_id="null" if entry["entry_id"] is None else f"{int(entry['entry_id'], 16)}UL",
                offset=_cs_int(entry["offset_bytes"]), size=_cs_int(entry["size_bytes"]),
                flags=_cs_int(entry["flags"], "U"))
            for entry in case["entries"])
        array = (f"new PupTableEntry[]\n            {{\n{entry_lines}\n            }}") if entry_lines \
            else "Array.Empty<PupTableEntry>()"
        # An empty `new[] { }` is a compile error in C# -- the type cannot be inferred -- so the no-
        # layout case is spelled the way every other empty array in the file is.
        layouts = ("new[] { " + ", ".join(_cs_string(layout) for layout in case["layouts_consistent"])
                   + " }") if case["layouts_consistent"] else "Array.Empty<string>()"
        enum = VERDICT_TO_ENUM[case["verdict"]]
        rows.append(
            f"        new(\n"
            f"            \"{case['name']}\",\n"
            f"            Blob(\n"
            f"                {_base64_chunks(case['base64'])}),\n"
            f"            {case['total_bytes']}L,\n"
            f"            PupContainerVerdict.{enum},\n"
            f"            {_cs_double(case['table_entropy'])},\n"
            f"            {_cs_int(case['table_sample_bytes'], '')},\n"
            f"            {layouts},\n"
            f"            {_cs_string(case['declared_sha256'])},\n"
            f"            {_cs_int(case['declared_payload_bytes'])},\n"
            f"            {array}),")
    return HEADER.format(generator=payload["generator"], cases="\n".join(rows))


def render() -> tuple[str, str]:
    payload = build()
    return json.dumps(payload, indent=2, sort_keys=True) + "\n", csharp_source(payload)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="generate the cross-language PUP fixture")
    ap.add_argument("--check", action="store_true", help="fail if the committed fixture is stale")
    ap.add_argument("--dump-json", action="store_true", help="print the fixture document and write nothing")
    args = ap.parse_args(argv)
    json_text, cs = render()
    if args.dump_json:
        sys.stdout.write(json_text)
        return 0
    if args.check:
        stale = []
        if not JSON_PATH.exists() or JSON_PATH.read_text(encoding="utf-8") != json_text:
            stale.append(str(JSON_PATH.relative_to(REPO)))
        if not CSHARP_PATH.exists() or CSHARP_PATH.read_text(encoding="utf-8") != cs:
            stale.append(str(CSHARP_PATH.relative_to(REPO)))
        if stale:
            print(f"pup-fixture: STALE -> {', '.join(stale)} (run `make pup-fixture`)")
            return 1
        print(f"pup-fixture: current")
        return 0
    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    JSON_PATH.write_text(json_text, encoding="utf-8")
    CSHARP_PATH.write_text(cs, encoding="utf-8")
    cases = len(json.loads(json_text)["cases"])
    print(f"pup-fixture: wrote {JSON_PATH.relative_to(REPO)} and {CSHARP_PATH.relative_to(REPO)} "
          f"({cases} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
