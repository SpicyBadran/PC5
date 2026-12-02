"""One law for the El Torito boot catalog, and the two readers of that law saying the same thing.

Why this file exists is a measurement, recorded as §128 of `docs/TEST_RESULTS.md`. The catalog's
meaning used to be written twice — an inline `while catalog[offset] in (0x90, 0x91)` walk in
`tools/verify_iso.py`, a second and differently-shaped one in `tools/iso_manifest.py` — and running
both over the shipped image's own catalog sector with one byte changed made them disagree on every
case. Two of those disagreements were silent: a section header advertising zero entries and an
unrecognised indicator byte each ended the verifier's walk with *no check failing*, so
`every section advertises at least one entry` was a check that could not fire, because the section it
was meant to judge had already been dropped.

So the cases below are of two kinds, and both are needed. The first group pins the law itself against
synthesised bytes, where a mutation is unambiguous. The second group runs the *real* pair of readers —
`tools/verify_iso.py` as a subprocess, `iso_manifest.boot_catalog` in-process — over mutated copies of
an image that `tools/mkiso.py` actually wrote, and asserts they answer alike: same section list, and
every problem either refused by the manifest or filed as a failing check by the verifier. A gate that
only tested `tools/eltorito.py` would pass happily in a tree where `verify_iso` grew a third walk.
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import eltorito  # noqa: E402
import iso_manifest  # noqa: E402
import scratch  # noqa: E402  (sibling helper, after sys.path)
from test_iso_manifest import build as iso_image  # noqa: E402  the writer's own image builder

SECTOR = 2048
CATALOG_OFFSET = 64          # the first section header, after validation (0) and initial (32)


def catalog_at(image: bytes) -> int:
    """Where this image's boot catalog sector lives."""
    return struct.unpack_from("<I", image, 17 * SECTOR + 0x47)[0] * SECTOR


def mutated(image: bytes, mutate) -> bytes:
    """A copy of `image` whose catalog sector has been rewritten by `mutate(bytearray)`."""
    out = bytearray(image)
    base = catalog_at(bytes(image))
    cat = bytearray(out[base:base + SECTOR])
    mutate(cat)
    out[base:base + SECTOR] = cat
    return bytes(out)


def codes(parsed: dict) -> list[str]:
    return [problem["code"] for problem in parsed["problems"]]


class SectionIndicatorLawTests(unittest.TestCase):
    """The pair's meaning, asserted against bytes rather than against another reader's opinion."""

    def test_the_writers_final_marker_reads_as_final(self):
        image = iso_image()
        cat = image[catalog_at(image):catalog_at(image) + SECTOR]
        self.assertEqual(eltorito.INDICATOR_LAST, cat[CATALOG_OFFSET],
                         "tools/mkiso.py's own byte, read before anything is asserted about it")
        parsed = eltorito.walk(cat)
        self.assertEqual([], codes(parsed), "the shipped shape must be problem-free, not merely tolerated")
        headers = [e for e in parsed["entries"] if e["role"] == "section-header"]
        self.assertEqual([True], [h["final"] for h in headers])
        self.assertEqual([0xEF], [h["platform_id"] for h in headers],
                         "the section's platform comes from its header, not from its entries")

    def test_a_trailing_0x90_is_a_broken_promise_and_is_never_repaired_into_final(self):
        """`0x90` says *another section header follows*. Nothing follows: that is a defect, said."""
        parsed = eltorito.walk(mutated_catalog(lambda c: c.__setitem__(CATALOG_OFFSET, 0x90)))
        headers = [e for e in parsed["entries"] if e["role"] == "section-header"]
        self.assertEqual([False], [h["final"] for h in headers],
                         "a reader that completed the author's intent would report a tidy catalog "
                         "instead of a broken one")
        self.assertEqual(["more-promised-none"], codes(parsed))

    def test_a_zero_entry_section_is_a_problem_rather_than_an_absent_section(self):
        """The verifier's old walk `break`ed before recording the section, so nothing could judge it."""
        def drop(c):
            struct.pack_into("<H", c, CATALOG_OFFSET + 2, 0)
        parsed = eltorito.walk(mutated_catalog(drop))
        self.assertEqual(["zero-entry-section"], codes(parsed))
        self.assertEqual(1, len(parsed["sections"]), "only the initial entry was parsed")

    def test_an_unrecognised_indicator_is_named_and_not_a_clean_stop(self):
        parsed = eltorito.walk(mutated_catalog(lambda c: c.__setitem__(CATALOG_OFFSET, 0x92)))
        self.assertEqual(["bad-indicator"], codes(parsed))
        self.assertEqual([], [e for e in parsed["entries"] if e["role"] == "section-header"])
        self.assertIn("0x92", parsed["problems"][0]["detail"])

    def test_bytes_after_the_final_marker_are_counted_and_never_parsed(self):
        """A whole section parked past `0x91` is data outside the catalog's authority."""
        def duplicate(c):
            c[128:192] = c[CATALOG_OFFSET:CATALOG_OFFSET + 64]
        parsed = eltorito.walk(mutated_catalog(duplicate))
        self.assertEqual(["bytes-after-final-marker"], codes(parsed))
        headers = [e for e in parsed["entries"] if e["role"] == "section-header"]
        self.assertEqual(1, len(headers),
                         "the manifest used to print the trailing bytes as a live boot section")
        self.assertIn("non-zero", parsed["problems"][0]["detail"])

    def test_a_bios_only_catalog_is_complete_final_and_bootable(self):
        """No section header at all is the ordinary BIOS medium, not a truncated read."""
        image = iso_image(uefi=False)
        parsed = eltorito.walk(image[catalog_at(image):catalog_at(image) + SECTOR])
        self.assertEqual([], codes(parsed))
        self.assertEqual(["validation", "initial"], [e["role"] for e in parsed["entries"]])
        self.assertEqual(1, len(parsed["sections"]))
        self.assertTrue(any(e.get("bootable") for e in parsed["entries"]))

    def test_a_section_promising_more_entries_than_the_sector_holds_is_truncated(self):
        """62 records from offset 96 is 2080 bytes in a 2048-byte sector: the promise outruns the medium.

        A count of 40 would *fit*, which is worth stating because it is the number a careless mutation
        reaches for, and a gate that fires on a fitting count is not testing truncation at all.
        """
        def greedy(c):
            struct.pack_into("<H", c, CATALOG_OFFSET + 2, 62)
        parsed = eltorito.walk(mutated_catalog(greedy))
        self.assertEqual(["entries-past-catalog"], codes(parsed))
        self.assertIn("promises 62 entries", parsed["problems"][0]["detail"])

    def test_only_the_validation_entry_answers_for_the_key_and_checksum(self):
        """Demanding `55AA` at offset 94 checks a field the format does not have."""
        def strip(c):
            c[CATALOG_OFFSET + 30:CATALOG_OFFSET + 32] = b"\x00\x00"
        parsed = eltorito.walk(mutated_catalog(strip))
        self.assertEqual([], codes(parsed),
                         "a section header's trailing bytes are an id field, not a signature")

    def test_a_section_repeating_the_bios_platform_is_a_duplicate(self):
        """The initial entry *is* the section for the validation platform, so `0x00` here is a repeat."""
        parsed = eltorito.walk(mutated_catalog(lambda c: c.__setitem__(CATALOG_OFFSET + 1, 0x00)))
        self.assertIn("duplicate-platform", codes(parsed))

    def test_every_problem_the_walk_can_emit_is_classified(self):
        """A new code nobody classified would be neither refused nor reported: invisible again."""
        src = (REPO / "tools/eltorito.py").read_text(encoding="utf-8")
        emitted = set(re.findall(r'_problem\(problems, "([\w-]+)"', src))
        self.assertTrue(emitted, "the scan itself broke; the classification gate would pass on nothing")
        self.assertEqual(set(), emitted - (eltorito.REFUSED | eltorito.REPORTED),
                         "emitted but unclassified: a reader would have to guess what to do with it")
        self.assertEqual(set(), eltorito.REFUSED & eltorito.REPORTED,
                         "one code cannot both stop the description and be described")

    def test_the_summary_names_the_problem_or_says_clean(self):
        self.assertEqual("catalog parses cleanly", eltorito.summary([]))
        line = eltorito.summary([{"code": "bad-indicator", "detail": "byte 0x92 at offset 64"}])
        self.assertEqual("bad-indicator: byte 0x92 at offset 64", line)

    def test_an_image_pointing_past_its_own_end_is_refused_not_wrapped(self):
        """`catalog_sector` owns the three ways an image can fail to have a catalog at all."""
        image = iso_image()
        self.assertEqual(SECTOR, len(eltorito.catalog_sector(image, 17)))
        broken = bytearray(image)
        struct.pack_into("<I", broken, 17 * SECTOR + 0x47, 10 ** 6)   # LBA past the end of the file
        with self.assertRaisesRegex(ValueError, "past the end of the image"):
            eltorito.catalog_sector(bytes(broken), 17)
        blank = bytearray(image)
        blank[catalog_at(image):catalog_at(image) + SECTOR] = bytes(SECTOR)
        with self.assertRaisesRegex(ValueError, "boot catalog is empty"):
            eltorito.catalog_sector(bytes(blank), 17)
        not_boot_record = bytearray(image)
        not_boot_record[17 * SECTOR + 1:17 * SECTOR + 6] = b"CD002"
        with self.assertRaisesRegex(ValueError, "not an El Torito boot record"):
            eltorito.catalog_sector(bytes(not_boot_record), 17)


def mutated_catalog(mutate) -> bytes:
    """The shipped image's catalog sector, rewritten, then walked as bytes."""
    return mutated(iso_image(), mutate)[catalog_at(iso_image()):][:SECTOR]


class BothReadersAgreeTests(unittest.TestCase):
    """The differential gate: one law, two consumers, no third opinion.

    `verify_iso` is run as a subprocess because that is how `make verify` runs it, and because the
    point of the exercise is that the *shipped* tool and the *shipped* manifest answer the same
    question the same way — not that two in-process calls share a helper.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(scratch.directory("eltorito", prefix="eltorito-"))
        cls.image = iso_image()

    def verify(self, image: bytes) -> dict:
        tag = f"{self.id().split('.')[-1]}"
        path = self.tmp / f"{tag}.iso"
        path.write_bytes(image)
        out = self.tmp / f"{tag}.json"
        if out.exists():
            out.unlink()
        subprocess.run([sys.executable, "-B", str(REPO / "tools/verify_iso.py"), str(path),
                        "--json-out", str(out)], cwd=str(REPO), capture_output=True, text=True,
                       check=False, timeout=300)
        if not out.exists():
            self.fail(f"verify_iso wrote no report for a {len(image)}-byte image")
        return json.loads(out.read_text(encoding="utf-8"))

    def test_the_two_readers_publish_the_same_sections(self):
        """Whatever the verifier lists as sections, the shared walk lists — for good images and bad."""
        mutations = {
            "as written": lambda c: None,
            "0x90 instead of 0x91": lambda c: c.__setitem__(CATALOG_OFFSET, 0x90),
            "zero entries": lambda c: struct.pack_into("<H", c, CATALOG_OFFSET + 2, 0),
            "unknown indicator": lambda c: c.__setitem__(CATALOG_OFFSET, 0x92),
            "section past the marker": lambda c: c.__setitem__(CATALOG_OFFSET, 0x91) or
                                                 c.__setitem__(128, 0x91),
            "duplicated platform": lambda c: c.__setitem__(CATALOG_OFFSET + 1, 0x00),
        }
        for label, mutate in mutations.items():
            with self.subTest(label):
                image = mutated(self.image, mutate)
                cat = image[catalog_at(image):catalog_at(image) + SECTOR]
                walked = [(s["offset"], s["header"], s["entries"])
                          for s in eltorito.walk(cat)["sections"]]
                reported = [(s["offset"], s["header"], s["entries"])
                            for s in self.verify(image).get("data", {}).get("sections", [])]
                self.assertEqual(walked, reported,
                                 "the verifier and the shared walk read the same sector two ways, which "
                                 "is the split this module exists to close")

    def test_every_walk_problem_is_refused_or_filed_as_a_check(self):
        """No problem may end up as *nothing*: that is what "the walk stopped" used to mean."""
        mutations = {
            "0x90 instead of 0x91": (lambda c: c.__setitem__(CATALOG_OFFSET, 0x90), "more-promised-none"),
            "zero entries": (lambda c: struct.pack_into("<H", c, CATALOG_OFFSET + 2, 0),
                             "zero-entry-section"),
            "unknown indicator": (lambda c: c.__setitem__(CATALOG_OFFSET, 0x92), "bad-indicator"),
            "greedy section": (lambda c: struct.pack_into("<H", c, CATALOG_OFFSET + 2, 62),
                               "entries-past-catalog"),
            "section past the marker": (lambda c: c.__setitem__(128, 0x88), "bytes-after-final-marker"),
            "duplicated platform": (lambda c: c.__setitem__(CATALOG_OFFSET + 1, 0x00),
                                    "duplicate-platform"),
            "no initial entry": (lambda c: c.__setitem__(slice(32, 64), bytes(32)),
                                 "no-initial-entry"),
            "bad checksum": (lambda c: c.__setitem__(28, (c[28] + 7) % 256), "validation-checksum"),
        }
        for label, (mutate, code) in mutations.items():
            with self.subTest(label):
                image = mutated(self.image, mutate)
                cat = image[catalog_at(image):catalog_at(image) + SECTOR]
                parsed = eltorito.walk(cat)
                self.assertIn(code, codes(parsed), "the mutation no longer produces the code; the "
                                                   "verdict below would be vacuous")
                report = self.verify(image)
                failures = [c["name"] for c in report["checks"] if not c["ok"]]
                if code in eltorito.REFUSED:
                    with self.assertRaises(iso_manifest.ManifestError) as caught:
                        iso_manifest.boot_catalog(image)
                    self.assertIn(code, str(caught.exception))
                    self.assertIn(code, " ".join(failures) + " ".join(
                        c["name"] for c in report["checks"]),
                        "the manifest refused a byte the verifier did not even mention")
                else:
                    self.assertTrue(any(code in name or (code == "validation-checksum"
                                                         and "checksum" in name)
                                        for name in failures),
                                    f"the walk said {code} and the shipped verifier filed no failure: "
                                    f"{failures}")

    def test_the_clean_image_still_passes_every_catalog_check(self):
        """The other direction, because a gate that only fires on broken input proves nothing about ours."""
        report = self.verify(self.image)
        catalog_checks = [c for c in report["checks"]
                          if "catalog" in c["name"] or "section" in c["name"]]
        self.assertGreaterEqual(len(catalog_checks), 7,
                                f"the catalog went unjudged: {[c['name'] for c in catalog_checks]}")
        self.assertEqual([], [c["name"] for c in catalog_checks if not c["ok"]])
        base = catalog_at(self.image)
        self.assertEqual([], codes(eltorito.walk(self.image[base:base + SECTOR])))

    def test_no_tool_walks_the_catalog_a_second_time(self):
        """Three walks of one format is how one rule grew two meanings (§128)."""
        decoded = re.compile(r"catalog\[\s*\w+\s*\]\s*(?:in|not in|==|!=)\s*\(?\s*0x9[01]")
        readers = ("verify_iso.py", "iso_manifest.py")
        for name in readers:
            src = (REPO / "tools" / name).read_text(encoding="utf-8")
            body = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
            self.assertIn("eltorito.walk", body, f"{name} no longer consults the shared walk")
            self.assertEqual([], decoded.findall(body),
                             f"{name} decodes the section indicators itself again — comparing a catalog "
                             f"byte against 0x90/0x91 outside tools/eltorito.py is how one rule grew two "
                             f"meanings; a check *name* or a report field is not a decode")
        self.assertTrue(any("catalog[64] = 0x91" in line
                            for line in (REPO / "tools/mkiso.py").read_text(encoding="utf-8").splitlines()
                            if not line.lstrip().startswith("#")),
                        "the writer's single UEFI section must announce itself as the last one")


if __name__ == "__main__":
    unittest.main()
