"""Reading a firmware container you do not have must be tested against both cases.

`tools/pup_format.py` and `tools/pup_identity.py` exist because Campaign 29 found
``PS5UPDATE.PUP`` to be a 135-byte Git LFS pointer rather than a 1.4 GB payload. Two properties
make that finding safe to build on:

1. **the pointer is recognised as a pointer.** A reader that reports "unidentified" for a pointer
   invites someone to conclude there is no firmware artifact here; a reader that reports "PS5
   update package" because the *filename* says so is a fabrication. The tool must name the state
   exactly, carry the declared object id and size as declarations, and never present the pointer's
   own digest as if it were the payload's — that confusion is exactly how "we have the PUP" would
   survive review.

2. **a payload that exists is not thereby understood.** The synthetic writer in `tools/mkpup.py`
   lays out the two published and mutually contradictory candidate layouts, and the reader must
   (a) find the one the bytes match, (b) refuse when the table is ciphertext, and (c) refuse when
   the file is too short to hold the table its own header announces. The refusals are the
   load-bearing cases: a verifier that always answered "consistent" would pass every positive test
   and prove nothing.

The tests aim at the tools' named constants rather than re-derived literals, following the lesson
from the ISO audit, and each negative control mutates one field to prove the check is live rather
than an accident of the fixture.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import scratch  # noqa: E402  (sibling helper, after sys.path)

import mkpup  # noqa: E402
import pup_fixture  # noqa: E402
import pup_format  # noqa: E402
import pup_identity  # noqa: E402

import firmware  # noqa: E402  (the third reader; see PointerReaderAgreementTests)
import presentation as P  # noqa: E402  (the fourth, and the only one that writes into a shipped page)


class _Scratch(unittest.TestCase):
    """Scratch directories owned by the case, per the suite's isolation rules."""

    def setUp(self) -> None:
        self.work = Path(scratch.directory("pup_format", type(self).__name__, self._testMethodName))
        scratch.register_cleanup(self, str(self.work))

    def file(self, name: str, blob: bytes) -> Path:
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        return path

    def inspect(self, name: str, blob: bytes) -> dict:
        return pup_format.inspect(str(self.file(name, blob)))


class PointerRecognition(_Scratch):
    """The state Campaign 29 actually found, and the exactness every claim about it needs."""

    def test_repo_artifact_is_still_a_pointer(self) -> None:
        """The tracked ``PS5UPDATE.PUP`` in this checkout is 135 bytes of pointer text.

        If LFS materialises the payload, this test is the first to notice — and its failure would be
        good news rather than a regression to silence.
        """
        report = pup_format.inspect(str(REPO / "PS5UPDATE.PUP"))
        self.assertEqual(pup_format.POINTER_ONLY, report["verdict"])
        self.assertEqual(135, report["size_bytes"])
        self.assertEqual(0, report["payload_bytes_read"])
        self.assertNotIn("entries", report)

    def test_pointer_fields_are_declarations_not_measurements(self) -> None:
        report = pup_format.inspect(str(REPO / "PS5UPDATE.PUP"))
        self.assertEqual("42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb",
                         report["oid_sha256"])
        self.assertEqual(1423697408, report["declared_size_bytes"])
        # The pointer's own digest is a different number about a different file.
        self.assertNotEqual(report["pointer_sha256"], report["oid_sha256"])
        self.assertTrue(report["limitations"])
        # A declared size must be labelled as declared somewhere in the report's own text.
        self.assertIn("declar", json.dumps(report))

    def test_a_pointer_that_names_two_objects_is_not_a_pointer(self) -> None:
        """The Git LFS pointer grammar is exact, so a duplicated declaration is not a tie to be broken.

        `parse_pointer` matches an anchored three-line pattern, which means a file carrying two
        `oid sha256:` lines simply does not match: it is reported as what those bytes are — not a PUP, not a
        pointer, nothing verified. The C# `LfsPointer.TryParse` is deliberately lenient about *order* (a stored
        pointer only has to be readable), and before Campaign 32 that leniency extended to *contradiction*:
        the loop assigned each field as it went, so the last `oid` line won and the file appeared to declare
        whichever object was written last. The C# half is pinned by
        `PupContainerGateTests.test_a_pointer_that_disagrees_with_itself_is_refused_in_both_readers` and
        executed by `FirmwareArtifactTests.APointerThatContradictsItselfIsRefusedRatherThanReadLast`.
        """
        digits, other = "4" * 64, "1" * 64
        two_objects = (f"version https://git-lfs.github.com/spec/v1\noid sha256:{digits}\n"
                       f"oid sha256:{other}\nsize 1423697408\n").encode("ascii")
        self.assertIsNone(pup_format.parse_pointer(two_objects),
                          "a file that declares two payloads was read as one of them")

        # Refusing the contradiction, not the shape: the same bytes minus the duplicate parse exactly.
        one_object = (f"version https://git-lfs.github.com/spec/v1\noid sha256:{digits}\n"
                      f"size 1423697408\n").encode("ascii")
        self.assertEqual({"oid_sha256": digits, "declared_size_bytes": 1423697408},
                         pup_format.parse_pointer(one_object))

    def test_pointer_grammar_rejects_near_misses(self) -> None:
        good = (b"version https://git-lfs.github.com/spec/v1\n"
                b"oid sha256:" + b"a" * 64 + b"\nsize 512\n")
        self.assertIsNotNone(pup_format.parse_pointer(good))
        lines = good.split(b"\n")
        cases = {
            "version line missing": b"\n".join(lines[1:]),
            "wrong version": good.replace(b"/spec/v1", b"/spec/v2"),
            "sha1 instead of sha256": good.replace(b"sha256:", b"sha1:"),
            "short oid": good.replace(b"a" * 64, b"a" * 63),
            "size before oid": b"\n".join([lines[0], lines[2], lines[1], b""]),
            "trailing junk": good + b"extra\n",
            "a payload that merely mentions the URL": b"SLB2" + good,
        }
        for label, blob in cases.items():
            with self.subTest(label):
                self.assertIsNone(pup_format.parse_pointer(blob))

    def test_firmware_tool_labels_what_its_hash_covers(self) -> None:
        """``tools/firmware.py`` on the pointer must not print a bare ``sha256`` beside a PUP path."""
        result = subprocess.run(
            [sys.executable, "tools/firmware.py", "analyze", "--input", "PS5UPDATE.PUP"],
            cwd=REPO, capture_output=True, text=True, check=False)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("git-lfs-pointer", result.stdout)
        self.assertIn("the Git LFS pointer file itself", result.stdout)


class ContainerReaderCases(_Scratch):
    """Two candidate layouts, and the refusals that make the word "consistent" mean something."""

    def test_2013_layout_is_found_by_the_probe_that_describes_it(self) -> None:
        image = mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 200), ("PS5UPDATE2.PUP", b"AB" * 300)])
        report = self.inspect("ok2013.PUP", image)
        self.assertEqual(pup_format.HEADER_OK, report["verdict"])
        self.assertIn("slb2-2013", report["layouts_consistent"])
        self.assertNotIn("slb2-2026", report["layouts_consistent"])
        entries = report["entries"]["slb2-2013"]
        self.assertEqual(["PS5UPDATE1.PUP", "PS5UPDATE2.PUP"], [entry["name"] for entry in entries])
        self.assertEqual([1200, 600], [entry["size_bytes"] for entry in entries])
        # Offsets are block multiples, because blocks are the unit this layout speaks.
        self.assertEqual(0, entries[0]["offset_bytes"] % pup_format.BLOCK)
        self.assertEqual(mkpup.LAYOUT_2013_DATA_START, entries[0]["offset_bytes"])

    def test_2026_layout_is_found_and_its_flags_are_decoded(self) -> None:
        image = mkpup.build_2026([(0x1000, b"K" * 4096, 5), (0x4000, b"V" * 2048, 0)])
        report = self.inspect("ok2026.PUP", image)
        self.assertIn("slb2-2026", report["layouts_consistent"])
        self.assertNotIn("slb2-2013", report["layouts_consistent"])
        entry = report["entries"]["slb2-2026"][0]
        self.assertEqual("0x0000000000001000", entry["entry_id"])
        self.assertTrue(entry["flags_meaning"]["compressed"])
        self.assertFalse(entry["flags_meaning"]["signed"])
        self.assertTrue(entry["flags_meaning"]["encrypted"])
        self.assertEqual(2, report["entry_count"]["slb2-2026"])

    def test_the_two_wiki_documented_offsets_are_the_shared_ones(self) -> None:
        """``SLB2`` at 0x00 and the file table at 0x30: the wiki gives two positions and no more."""
        self.assertEqual(b"SLB2", mkpup.SLB2_MAGIC)
        self.assertEqual(0x00, mkpup.SLB2_OFFSET)
        self.assertEqual(0x30, pup_format.FILE_TABLE_OFFSET)
        self.assertEqual(0x30, pup_format.RECORD_SIZE)
        self.assertEqual(0x30, mkpup.FILE_TABLE_OFFSET)

    def test_wrong_magic_is_refused_rather_than_fitted(self) -> None:
        report = self.inspect("bad.PUP", b"NOPE" + bytes(8192))
        self.assertEqual(pup_format.NOT_PUP, report["verdict"])
        self.assertNotIn("layouts_consistent", report)
        # An empty file and a one-byte file are the same answer, not a crash.
        for name, blob in (("empty", b""), ("one byte", b"S")):
            with self.subTest(name):
                self.assertEqual(pup_format.NOT_PUP, self.inspect(f"{name}.PUP", blob)["verdict"])

    def test_opaque_table_is_reported_as_opaque(self) -> None:
        """The retail shape one research note reports: plaintext header, ciphertext from 0x30 on.

        A naive parser gets this case wrong in both directions: it either invents an entry table out
        of random bytes, or calls the file not-a-PUP because the table is unreadable.
        """
        image = mkpup.build_2026([(0x100, b"A" * 4096, 0)], opaque=True)
        report = self.inspect("opaque.PUP", image)
        self.assertEqual(pup_format.TABLE_OPAQUE, report["verdict"])
        self.assertEqual([], report["layouts_consistent"])
        self.assertGreaterEqual(report["table_entropy"], pup_format.OPAQUE_ENTROPY)
        self.assertNotIn("entries", report)

    def test_plausible_prefixes_are_not_enough(self) -> None:
        """The 2013 probe must reject a table whose "names" are noise, or it matches anything.

        Without the name-shape and terminator rules, a 0x30 record of ciphertext presents a printable
        32-byte run often enough that "consistent with slb2-2013" becomes a coin flip.
        """
        image = mkpup.build_2026([(0x100, b"A" * 4096, 0)], opaque=True)
        entries, problem = pup_format._entries_2013(image, len(image))
        self.assertEqual([], entries)
        self.assertIsNotNone(problem)

    def test_numbers_that_fit_do_not_make_a_table(self) -> None:
        """The name rule must be load-bearing, or the 2013 probe accepts any bytes with valid integers.

        A crafted input whose block offsets and sizes are perfectly plausible but whose name fields are
        not file names is what fabricated structure looks like: the numbers are satisfied by random data
        far more often than a 32-byte ASCII name plus terminator is.
        """
        image = bytearray(mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 200)]))
        name_at = mkpup.LAYOUT_2013_HEADER + 0x10
        noise = bytes([0x01, 0x7F, 0x80] * 10 + [0x01, 0x01])
        assert len(noise) == 32  # a shorter slice would resize the record instead of rewriting it
        image[name_at:name_at + 32] = noise
        report = self.inspect("fake-names.PUP", bytes(image))
        self.assertNotIn("slb2-2013", report["layouts_consistent"])
        self.assertIn("not a plausible", report["problems"]["slb2-2013"])

    def test_a_name_must_end_where_the_record_says(self) -> None:
        """Bytes after a name's terminator mean the record is not what the layout claims."""
        image = bytearray(mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 200)]))
        name_at = mkpup.LAYOUT_2013_HEADER + 0x10
        # A valid-looking name, a NUL, then more non-zero bytes inside the same 32-byte field.
        overflow = (b"SHORT.PUP" + b"\0" + b"overflow-bytes-here").ljust(32, b"\0")
        image[name_at:name_at + 32] = overflow
        report = self.inspect("overflow-name.PUP", bytes(image))
        self.assertNotIn("slb2-2013", report["layouts_consistent"])
        self.assertIn("bytes after its name", report["problems"]["slb2-2013"])
        # Same table, name terminated cleanly: the reader accepts it, so the refusal above is the rule
        # and not the fixture.
        image2 = bytearray(mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 200)]))
        image2[name_at:name_at + 32] = b"SHORT.PUP".ljust(32, b"\0")
        self.assertIn("slb2-2013", self.inspect("clean-name.PUP", bytes(image2))["layouts_consistent"])

    def test_truncated_table_is_refused(self) -> None:
        """A file shorter than the table its own header announces: "truncated", never "partial"."""
        full = mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 400)])
        cases = {
            "header only": 0x10,
            "no records at all": 0x28,
            "one record short": pup_format.FILE_TABLE_OFFSET + pup_format.RECORD_SIZE - 1,
        }
        for label, cut in cases.items():
            with self.subTest(label):
                report = self.inspect(f"short-{cut}.PUP", full[:cut])
                self.assertEqual(pup_format.TRUNCATED, report["verdict"], report["detail"])

    def test_the_truncation_rule_is_layout_agnostic(self) -> None:
        """A file holding a readable window but not the whole table: the count rule alone must catch it.

        The 2013 layout starts its table at 0x20 and the 2026 layout at 0x30, so a truncation test aimed
        only at the shorter file would pass with a rule written against either layout's start. This case
        puts the file's size between the two, where a rule borrowed from one layout reports "truncated"
        for a package the other layout calls intact — a verdict that must not depend on which layout the
        reader has not yet chosen.
        """
        four_entries = mkpup.build_2013([(f"F{i}.BIN", b"PC5SYN" * 4) for i in range(4)])
        # 0x20 + 4 records = 0x98 of table; cut inside the 2026 layout's wider table but beyond the
        # readable-window floor, so only the count rule can decide it.
        cut = pup_format.FILE_TABLE_OFFSET + 3 * pup_format.RECORD_SIZE  # 0xC0 > 0x98 - 1? no: below the 4-record end
        self.assertGreater(cut, pup_format.HEADER_2013_SIZE + 4 * pup_format.RECORD_SIZE - pup_format.RECORD_SIZE)
        self.assertLess(cut, pup_format.HEADER_2013_SIZE + 4 * pup_format.RECORD_SIZE)
        report = self.inspect("count-trunc.PUP", four_entries[:cut])
        self.assertEqual(pup_format.TRUNCATED, report["verdict"], report["detail"])
        self.assertEqual(4, report["declared_entry_count"])
        # The same file with the whole table is intact: the refusal above was the count rule, not a
        # reflex. (The last entry's data may be missing; the table region itself is what this checks.)
        full = self.inspect("count-intact.PUP", four_entries)
        self.assertIn("slb2-2013", full["layouts_consistent"])

    def test_entry_count_beyond_the_sanity_floor_is_refused(self) -> None:
        header = bytearray(0x4000)
        header[0:4] = pup_format.SLB2_MAGIC
        header[0x0C:0x10] = (pup_format.MAX_ENTRIES + 1).to_bytes(4, "little")
        report = self.inspect("huge.PUP", bytes(header))
        self.assertEqual(pup_format.TABLE_UNREADABLE, report["verdict"])
        for label, problem in report["problems"].items():
            with self.subTest(label):
                self.assertIn("entry count", problem)

    def test_uint32_max_entry_count_is_not_narrowed_to_a_negative_value(self) -> None:
        header = bytearray(0x4000)
        header[0:4] = pup_format.SLB2_MAGIC
        header[0x0C:0x10] = (0xFFFFFFFF).to_bytes(4, "little")
        report = self.inspect("uint32-max-count.PUP", bytes(header))
        self.assertEqual(pup_format.TABLE_UNREADABLE, report["verdict"])
        self.assertEqual([], report["layouts_consistent"])
        for label, problem in report["problems"].items():
            with self.subTest(label):
                self.assertIn("entry count 4294967295", problem)

    def test_uint64_data_size_above_int64_max_is_refused(self) -> None:
        image = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
        image[0x18:0x20] = (1 << 63).to_bytes(8, "little")
        report = self.inspect("uint64-data-size.PUP", bytes(image))
        self.assertEqual(pup_format.TABLE_UNREADABLE, report["verdict"])
        self.assertNotIn("slb2-2026", report["layouts_consistent"])
        self.assertIn("declares a 9223372036854775808-byte container",
                      report["problems"]["slb2-2026"])

    def test_overlapping_entries_are_refused(self) -> None:
        """Two records pointing at the same bytes are a corrupt table, not two files."""
        image = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0), (0x200, b"B" * 4096, 0)]))
        table, record = pup_format.FILE_TABLE_OFFSET, pup_format.RECORD_SIZE
        # The offset field is at record+0x18 in the 2026 layout; entry 1 is pointed at entry 0's data.
        first_offset = int.from_bytes(image[table + 0x18:table + 0x20], "little")
        start = table + record + 0x18
        image[start:start + 8] = first_offset.to_bytes(8, "little")
        report = self.inspect("overlap.PUP", bytes(image))
        self.assertNotIn("slb2-2026", report["layouts_consistent"])
        self.assertIn("overlaps", report["problems"]["slb2-2026"])

    def test_out_of_range_flags_are_refused(self) -> None:
        image = bytearray(mkpup.build_2026([(0x100, b"A" * 4096, 0)]))
        # Flags are the fifth field of a record: 4 bytes at record+0x20, and only 0b111 is documented.
        at = pup_format.FILE_TABLE_OFFSET + 0x20
        image[at:at + 4] = (1 << 9).to_bytes(4, "little")
        report = self.inspect("flags.PUP", bytes(image))
        self.assertNotIn("slb2-2026", report["layouts_consistent"])
        self.assertIn("flag bits", report["problems"]["slb2-2026"])

    def test_duplicate_names_are_refused(self) -> None:
        image = mkpup.build_2013([("SAME.PUP", b"A" * 512), ("SAME.PUP", b"B" * 512)])
        report = self.inspect("dupes.PUP", image)
        self.assertNotIn("slb2-2013", report["layouts_consistent"])
        self.assertIn("same name", report["problems"]["slb2-2013"])

    def test_the_reader_never_writes(self) -> None:
        """Read-only is a property of the code, so it is tested by hashing the input around it."""
        source = REPO / "PS5UPDATE.PUP"
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        pup_format.inspect(str(source))
        pup_identity.build_record(str(source), repo=str(REPO))
        self.assertEqual(before, hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(135, source.stat().st_size)


class IdentityRecord(_Scratch):
    """What ``pup_identity`` publishes, and the traps a record of a missing artifact can fall into."""

    def test_record_states_the_pointer_and_the_declared_payload(self) -> None:
        record = pup_identity.build_record(str(REPO / "PS5UPDATE.PUP"), repo=str(REPO))
        self.assertEqual("PS5UPDATE.PUP", record["filename"])
        self.assertEqual(135, record["actual_size_bytes"])
        self.assertEqual("pointer-only", record["container_verdict"])
        self.assertFalse(record["payload_available_in_this_checkout"])
        self.assertEqual(1423697408, record["lfs"]["declared_size_bytes"])
        # A field that names what a hash covers is what keeps this record from being quoted wrongly.
        self.assertIn("pointer", record["what_the_hash_above_covers"])
        self.assertIsNone(record["firmware_version_verified"])
        self.assertIn("not determinable", record["firmware_version_status"])

    def test_record_reports_git_plumbing_not_adjectives(self) -> None:
        record = pup_identity.build_record(str(REPO / "PS5UPDATE.PUP"), repo=str(REPO))
        git = record["git"]
        self.assertTrue(git["tracked"])
        self.assertEqual("100644", git["index_mode"])
        self.assertTrue(git["index_blob_is_pointer"])
        self.assertEqual(135, git["index_blob_bytes"])
        self.assertIs(False, git["payload_ever_committed"])
        self.assertEqual(1, len(git["distinct_blobs_for_path"]))
        self.assertEqual(135, git["distinct_blobs_for_path"][0]["bytes"])
        # The pointer in the index and the pointer on disk describe the same object.
        self.assertTrue(record["pointer_matches_index"])

    def test_a_payload_sized_blob_would_be_reported_as_present(self) -> None:
        """Negative control for ``payload_ever_committed``: it keys on bytes, not on the filename."""
        root = Path(scratch.directory("pup_format", "history"))
        root.mkdir(parents=True, exist_ok=True)
        for args in (["init", "-q"], ["config", "user.email", "t@example.invalid"],
                     ["config", "user.name", "pc5-test"]):
            subprocess.run(["git", *args], cwd=root, check=True)
        (root / "PS5UPDATE.PUP").write_bytes(b"SLB2" + bytes(9000))
        subprocess.run(["git", "add", "PS5UPDATE.PUP"], cwd=root, check=True)
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qm", "payload"], cwd=root,
                       check=True)
        record = pup_identity.build_record(str(root / "PS5UPDATE.PUP"), repo=str(root))
        self.assertTrue(record["git"]["payload_ever_committed"])
        self.assertFalse(record["lfs"]["pointer"])

    def test_record_never_carries_a_signed_store_url(self) -> None:
        """A batch response's download action carries a signed URL; only three facts may survive.

        A projection test, not a network test: the suite must pass offline, and a rule about what a
        record may contain is best checked by feeding the projection the worst input it can receive.
        """
        oid = "a" * 64
        hostile = {"oid": oid, "size": 1423697408,
                   "actions": {"download": {"href": "https://storage.invalid/x?sig=SECRET&token=TOPSECRET",
                                            "header": {"Authorization": "Bearer leakage"}}}}
        facts = pup_identity.store_facts(oid, hostile)
        text = json.dumps(facts)
        for forbidden in ("SECRET", "TOPSECRET", "href", "header", "storage.invalid"):
            self.assertNotIn(forbidden, text)
        self.assertTrue(facts["download_action_offered"])
        self.assertEqual(1423697408, facts["store_declared_size_bytes"])
        # An entry naming a different object must not be laundered into a claim about ours.
        other = pup_identity.store_facts(oid, {"oid": "b" * 64, "size": 1, "actions": {}})
        self.assertFalse(other["object_named_by_store"])
        self.assertFalse(other["download_action_offered"])

    def test_size_attestation_needs_both_halves(self) -> None:
        """An echoed size proves nothing; a refused wrong size does. The rule is decided in one function.

        Measured on the repository's own store on 2026-12-01: the declared oid with its declared size
        returned a `download` action, and the same oid with a size one byte larger returned
        `422 Object … is not 1 bytes`. A nonexistent oid returned `404 Object does not exist on the
        server`. So the endpoint consults its own record, and only a pair of answers like this one
        entitles PC5 to write that a payload's size is attested rather than declared.
        """
        self.assertTrue(pup_identity.attestation(True, 422))
        self.assertFalse(pup_identity.attestation(True, None),
                         "a store that never checks the size was echoing, not attesting")
        self.assertFalse(pup_identity.attestation(False, 422),
                         "no download offered means no object, whatever the second probe said")
        self.assertFalse(pup_identity.attestation(False, None),
                         "an absent download action is a decided no, not an unknown")

    def test_record_of_an_absent_path_is_a_result(self) -> None:
        report = pup_format.inspect("/nonexistent/PS5UPDATE.PUP")
        self.assertEqual(pup_format.ABSENT, report["verdict"])
        self.assertNotIn("size_bytes", report)


class ToolScaffolding(_Scratch):
    """The writer and the reader must not share the code that decides a verdict."""

    def test_writer_and_reader_agree_only_on_documented_constants(self) -> None:
        """Shared numbers are the wiki's two facts; every other number is one layout's opinion."""
        self.assertEqual(mkpup.SLB2_MAGIC, pup_format.SLB2_MAGIC)
        self.assertEqual(mkpup.SECTOR, pup_format.BLOCK)
        self.assertEqual(mkpup.LAYOUT_2026_HEADER, pup_format.FILE_TABLE_OFFSET)
        self.assertEqual(mkpup.LAYOUT_2026_RECORD, pup_format.RECORD_SIZE)
        # The reader must not import the writer: a fixture-derived test cannot disagree with the code.
        reader = (REPO / "tools" / "pup_format.py").read_text(encoding="utf-8")
        self.assertNotIn("import mkpup", reader)

    def test_opaque_filler_actually_has_the_entropy_it_claims(self) -> None:
        """A weak filler would test the reader's arithmetic instead of its judgement."""
        filler = mkpup.high_entropy(64 * 1024)
        self.assertGreaterEqual(pup_format.entropy(filler), 7.9)
        self.assertEqual(256, len(set(filler)))

    def test_cli_writes_a_report_and_exits_zero_on_a_pointer(self) -> None:
        out = self.work / "report.json"
        result = subprocess.run(
            [sys.executable, "tools/pup_format.py", "--input", "PS5UPDATE.PUP", "--json-out", str(out)],
            cwd=REPO, capture_output=True, text=True, check=False)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("pointer-only", result.stdout)
        self.assertTrue(json.loads(out.read_text(encoding="utf-8"))["oid_sha256"])

    def test_identity_cli_writes_the_committed_record_shape(self) -> None:
        out = self.work / "identity.json"
        result = subprocess.run(
            [sys.executable, "tools/pup_identity.py", "--input", "PS5UPDATE.PUP", "--repo", ".",
             "--json-out", str(out)],
            cwd=REPO, capture_output=True, text=True, check=False)
        self.assertEqual(0, result.returncode, result.stderr)
        record = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual("pointer-only", record["container_verdict"])
        # Without --probe-store, no network claim of any kind may appear.
        self.assertNotIn("remote_store", record)


class CeilingTests(_Scratch):
    """The caveat that bounds a verdict is part of the verdict, and this class is what makes it so.

    The hosted run at `d33fff4` compiled this reader's C# twin for the first time and one case went red:
    `EveryVerdictCarriesACeilingInItsOwnText`, because the app's `Absent` verdict had two branches — no
    such path, and a path that would not open — and only the second carried the "nothing was read"
    sentence. A user pointing PC5 at a directory was told, in effect, that a *container* had been read and
    was merely untrustworthy about versions. Nothing in this suite could see it, because the sentence lived
    in a language this sandbox cannot compile — so the sentences are now shared text, asserted here and
    compared across both sources by `PupContainerGateTests`.
    """

    POINTER = (b"version https://git-lfs.github.com/spec/v1\n"
               b"oid sha256:" + b"c" * 64 + b"\nsize 10\n")

    def test_every_verdict_names_exactly_one_ceiling(self):
        verdicts = {pup_format.ABSENT, pup_format.UNREADABLE, pup_format.POINTER_ONLY, pup_format.NOT_PUP,
                    pup_format.HEADER_OK, pup_format.TABLE_UNREADABLE, pup_format.TABLE_OPAQUE,
                    pup_format.TRUNCATED}
        self.assertEqual(verdicts, set(pup_format.CEILING),
                         "a verdict was added, or a ceiling retired: the two maps have to move together, "
                         "because the wrapper looks the sentence up by verdict and refuses to guess")
        self.assertEqual(4, len(set(pup_format.CEILING.values())),
                         "four findings, four ceilings: collapsing them is how 'nothing was read' and "
                         "'a table we cannot parse' end up printing one warning")

    def test_an_unmapped_verdict_raises_rather_than_dropping_the_warning(self):
        """The `KeyError` is the design: a missing ceiling must not degrade into a clean report."""
        held = pup_format.CEILING.pop(pup_format.TABLE_OPAQUE)
        try:
            with self.assertRaises(KeyError):
                self.inspect("opaque.PUP", mkpup.build_2026([(0x100, b"A" * 4096, 0)], opaque=True))
        finally:
            pup_format.CEILING[pup_format.TABLE_OPAQUE] = held

    def test_every_ceiling_is_reached_by_a_file_that_prints_it(self):
        blobs = {
            pup_format.POINTER_ONLY: self.POINTER,
            pup_format.NOT_PUP: b"no magic here at all",
            pup_format.HEADER_OK: mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 200)]),
            pup_format.TABLE_UNREADABLE: b"SLB2" + bytes(8192),
            pup_format.TABLE_OPAQUE: mkpup.build_2026([(0x100, b"A" * 4096, 0)], opaque=True),
            pup_format.TRUNCATED: mkpup.build_2013([("PS5UPDATE1.PUP", b"PC5SYN" * 400)])[:0x28],
        }
        for verdict, blob in blobs.items():
            with self.subTest(verdict):
                report = self.inspect(f"ceiling-{verdict}.PUP", blob)
                self.assertEqual(verdict, report["verdict"],
                                 "this blob no longer reaches the verdict whose ceiling it pins: the case "
                                 "would pass while testing nothing")
                self.assertEqual(pup_format.CEILING[verdict], report["not_proven"])

    def test_a_path_that_exists_but_cannot_be_read_is_a_verdict_not_a_traceback(self):
        """The C# reader answered this one; the analyst raised. Same drift class, same fix.

        A directory is not an exotic input here — a step that points `FirmwarePath` at a folder is a
        supported configuration of this tool, and a traceback is a different answer from "absent" only to
        whoever has to file it.
        """
        report = pup_format.inspect(str(self.work))
        self.assertEqual(pup_format.UNREADABLE, report["verdict"])
        self.assertIn("opened as nothing", report["detail"])
        self.assertEqual(pup_format.CEILING_UNREADABLE, report["not_proven"])

    def test_the_two_ways_to_read_nothing_say_so_and_do_not_blame_the_container(self):
        """The exact hosted failure, still pinned, plus the split Campaign 30 asked for.

        Nothing at the path and something at the path that would not open are two findings: one sends a
        reader to the configuration, the other to the file's permissions. They used to share a verdict,
        which is how the C# came to fall through to the container ceiling for a file nobody opened — a
        sentence that *overstates* what was examined, in the least interesting direction. Both branches
        may bound themselves only with a not-read sentence, and neither may mention containers.
        """
        missing = pup_format.inspect(str(self.work / "nope.PUP"))
        self.assertEqual(pup_format.ABSENT, missing["verdict"])
        self.assertEqual(pup_format.CEILING_NOT_READ, missing["not_proven"])
        refused = pup_format.inspect(str(self.work))
        self.assertEqual(pup_format.UNREADABLE, refused["verdict"])
        self.assertEqual(pup_format.CEILING_UNREADABLE, refused["not_proven"])
        for name, report in (("absent", missing), ("unreadable", refused)):
            with self.subTest(name):
                self.assertNotIn("container", report["not_proven"],
                                 "a file nobody opened must not be bounded by a sentence about containers")
                self.assertTrue(any(word in report["not_proven"] for word in ("not", "no ", "nothing")),
                                f"a ceiling that proves something: {report['not_proven']}")
        self.assertNotEqual(missing["not_proven"], refused["not_proven"],
                            "the split is only real if the two sentences differ")

    def test_a_refused_path_reports_no_size_and_no_verdict_about_bytes(self):
        """The refusal has to leave the report empty of findings, not half-full.

        A `size_bytes` here is a fact the OS gave freely, and a `header_hex` would be a fiction; the
        danger is a caller that reads the keys it finds and ignores the verdict, so the report is checked
        for what it must not contain as well as what it does.
        """
        refused = pup_format.inspect(str(self.work))
        self.assertNotIn("size_bytes", refused)
        self.assertNotIn("header_hex", refused)
        self.assertNotIn("table_entropy", refused)
        self.assertNotIn("layouts_consistent", refused)
        self.assertEqual(pup_format.CEILING_UNREADABLE, refused["not_proven"])


class IntegrityTests(_Scratch):
    """The five Python states, told apart by whether a comparison of bytes was possible at all.

    `integrity: verified` is the phrase that would be worth faking, so these tests are written to make it
    expensive: a match requires bytes that were read, and three of the five states are there to say that no
    such bytes exist.
    """

    #: A pointer's text, for the state where a comparison is possible only between strings.
    POINTER = (b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"c" * 64 + b"\nsize 10\n")

    def write(self, name: str, blob: bytes) -> str:
        return str(self.file(name, blob))

    def test_the_five_states_are_reachable_and_named_apart(self) -> None:
        good = self.write("good.PUP", mkpup.build_2013([("A.BIN", b"PC5SYN" * 40)]))
        other = self.write("other.PUP", mkpup.build_2013([("A.BIN", b"OTHERSYN" * 40)]))
        digest = "sha256:" + hashlib.sha256(Path(good).read_bytes()).hexdigest()
        states = {
            "not-requested": pup_format.inspect(good)["integrity"]["state"],
            "match": pup_format.inspect(good, expect_oid=digest)["integrity"]["state"],
            "mismatch": pup_format.inspect(other, expect_oid=digest)["integrity"]["state"],
            "not-a-payload": pup_format.inspect(self.write("ptr.PUP", self.POINTER),
                                                 expect_oid=digest)["integrity"]["state"],
        }
        self.assertEqual({"not_requested", "match", "mismatch", "not_a_payload"}, set(states.values()),
                         f"one state stopped being reachable: {states}")
        integrity = pup_format.inspect(other, expect_oid=digest)["integrity"]
        self.assertEqual(digest.split(":")[-1], integrity["expected_sha256"],
                         "the expected digest is echoed back in the same normalised form as the computed one, "
                         "so that a caller comparing two strings is comparing like with like instead of "
                         "disagreeing over a `sha256:` prefix")
        self.assertEqual(64, len(integrity["computed_sha256"]))

    def test_a_refusal_to_hash_a_large_file_says_who_refused_and_why(self) -> None:
        """The ceiling is the tool's own limit, and it is only honest if it names itself as one.

        A caller that gets `not_computed` and a caller that gets `mismatch` are in different places, so the
        report carries the bound it hit and the flag that raises it. Silently skipping a 1.4 GB hash would
        read as "checked, nothing to report".
        """
        big = self.work / "big.PUP"
        with big.open("wb") as handle:
            handle.write(mkpup.SLB2_MAGIC + bytes(4))
            handle.seek(0x0C)
            handle.write((0).to_bytes(4, "little"))
            handle.seek(2048)
            handle.write(b"\0")
        report = pup_format.inspect(str(big), expect_oid="sha256:" + ("0" * 64), max_hash_bytes=1024)
        integrity = report["integrity"]
        self.assertEqual("not_computed", integrity["state"])
        self.assertEqual(2049, integrity["size_bytes"])
        self.assertEqual(1024, integrity["hash_ceiling_bytes"])
        self.assertIn("--max-hash-bytes", integrity["detail"])
        self.assertIn("were not hashed", integrity["ceiling"],
                      "a refusal that does not bound itself becomes a pass in someone's summary")
        again = pup_format.inspect(str(big), expect_oid="sha256:" + ("0" * 64))
        self.assertEqual("mismatch", again["integrity"]["state"],
                         "raising the ceiling is the documented way to actually hash it")

    def test_the_pointer_case_compares_strings_and_says_that_is_all_it_did(self) -> None:
        """The one place a digest *looks* like it matched and did not.

        A pointer's bytes hash to something nobody asked about, and the declared object id is a number
        about bytes that are not here. When the two agree, the report has to record the agreement as an
        agreement between strings, with its own ceiling, because "sha256 verified" is three words away from
        the sentence this file exists to prevent.
        """
        path = self.write("ptr.PUP", (b"version https://git-lfs.github.com/spec/v1\noid sha256:"
                                      + b"d" * 64 + b"\nsize 512\n"))
        declared = "sha256:" + "d" * 64
        integrity = pup_format.inspect(path, expect_oid=declared)["integrity"]
        self.assertEqual("not_a_payload", integrity["state"])
        self.assertIs(True, integrity["declaration_agrees"])
        self.assertIn("not a verification of any payload", integrity["ceiling"])
        self.assertNotIn("computed_sha256", integrity,
                         "hashing 135 bytes of pointer text and calling the result a payload digest is "
                         "the exact substitution this state exists to block")

    def test_a_disagreement_between_pointer_and_expectation_is_recorded_not_hidden(self) -> None:
        path = self.write("ptr.PUP", (b"version https://git-lfs.github.com/spec/v1\noid sha256:"
                                      + b"d" * 64 + b"\nsize 512\n"))
        integrity = pup_format.inspect(path, expect_oid="sha256:" + "e" * 64)["integrity"]
        self.assertIs(False, integrity["declaration_agrees"])
        self.assertEqual("not_a_payload", integrity["state"])

    def test_integrity_survives_the_ceiling_lookup_and_the_verdict_stays_primary(self) -> None:
        """`not_proven` is what the caller reads first, so it may never be softened by a match.

        The two facts are independent: a container can be intact, hash to what its pointer declared, and
        still have no readable table and no reachable payload. The test forces that combination — a real
        file that matches — and requires both the ceiling and the verdict to stay unflattered.
        """
        blob = mkpup.build_2013([("A.BIN", b"PC5SYN" * 40)])
        path = self.write("real.PUP", blob)
        report = pup_format.inspect(path, expect_oid="sha256:" + hashlib.sha256(blob).hexdigest())
        self.assertEqual("match", report["integrity"]["state"])
        self.assertEqual(pup_format.HEADER_OK, report["verdict"])
        self.assertEqual(pup_format.CEILING_CONTAINER, report["not_proven"],
                         "a matching digest does not buy a pass on what the container holds")

    def test_an_expected_digest_of_the_wrong_shape_is_a_finding_not_a_crash(self) -> None:
        path = self.write("real.PUP", mkpup.build_2013([("A.BIN", b"A" * 512)]))
        for bad, allowed in (("", ("not_requested",)), ("   ", ("not_requested", "mismatch")),
                             ("sha1:" + "0" * 40, ("mismatch",)), ("not a digest at all", ("mismatch",))):
            with self.subTest(bad=bad):
                integrity = pup_format.inspect(path, expect_oid=bad)["integrity"]
                self.assertIn(integrity["state"], allowed,
                              f"{bad!r} produced {integrity['state']}; a comparison may never be claimed "
                              "against a digest this tool cannot have computed")
                if integrity["state"] == "mismatch":
                    self.assertEqual(64, len(integrity["computed_sha256"]),
                                     "the computed digest has to be a sha256, whatever the caller asked for")

    def test_the_hash_ceiling_default_is_the_documented_number(self) -> None:
        self.assertEqual(1 << 26, pup_format.MAX_HASH_BYTES,
                         "the ceiling is quoted in docs/engineering/PUP_INSPECTION_PIPELINE.md and in --help")

    def test_the_primitive_compares_as_given_and_the_boundary_refuses(self) -> None:
        """Where the two halves of the rule live, said once and pinned.

        The case above this one requires `inspect()` to stay lenient: a caller who hands the primitive a
        number labelled `sha1:` gets a `mismatch`, because the primitive's job is to compare the bytes it read
        with the digits it was given, and silently reinterpreting a label is not its business. The command
        line is where a human types that label, and `--help` promises `bare hex, or sha256:<hex>`. So the
        refusal belongs to the boundary — exactly where `Pc5Settings.Problems()` sits on the C# side, and for
        the same reason: a tool that exits nonzero while leaving a `--json-out` file behind hands the next
        reader a stale verdict to file, so nothing is written.
        """
        blob = mkpup.build_2013([("A.BIN", b"A" * 512)])
        path = self.write("boundary.PUP", blob)
        digest = hashlib.sha256(blob).hexdigest()
        self.assertEqual("match", pup_format.inspect(path, expect_oid="sha1:" + digest)["integrity"]["state"],
                         "the primitive was made strict too, and the twelve states are now eleven. Note what "
                         "the leniency is: the right digits under the wrong label answer `match`, because by "
                         "the time this function runs the label has been stripped. A mislabelled expectation "
                         "can therefore only be caught where the label is still visible — at the boundary, "
                         "which is what the rest of this case checks")

        script = REPO / "tools" / "pup_format.py"
        out = self.work / "cli.json"
        for expectation, should_refuse in ((digest, False), ("sha256:" + digest, False),
                                           ("SHA256:" + digest.upper(), False),
                                           ("sha1:" + digest, True), ("md5:" + digest, True),
                                           ("sha256 :" + digest, True), ("sha256: " + digest, True),
                                           (":" + digest, True),
                                           (digest[:63], True), ("sha256:", True)):
            with self.subTest(expectation=expectation):
                out.unlink(missing_ok=True)
                done = subprocess.run([sys.executable, str(script), "--input", path, "--json-out", str(out),
                                        "--expect-oid", expectation],
                                       capture_output=True, text=True, check=False)
                if should_refuse:
                    self.assertNotEqual(0, done.returncode,
                                        f"`{expectation}` was accepted by a boundary that documents it away")
                    self.assertIn("expect-oid", done.stderr)
                    self.assertFalse(out.exists(),
                                     "the refusal still wrote a report, which is the stale verdict this avoids")
                else:
                    self.assertEqual(0, done.returncode, done.stderr[-400:])
                    self.assertIn('"state": "match"', out.read_text(encoding="utf-8"))

    def test_the_label_rule_is_a_function_and_not_only_a_cli_string(self) -> None:
        """`expect_oid_problem` is the rule; the CLI is one caller of it.

        Asserted as a table rather than as subprocess exits so a reader can see the whole decision at once,
        and so the C# mirror (`Pc5Settings.IsExpectedDigestShape`) has a Python counterpart of the same shape
        to be compared against by `PupContainerGateTests`.
        """
        digits = "0" * 64
        for accepted in (digits, "sha256:" + digits, "  SHA256:" + digits.upper() + "  ", None, "", "   "):
            with self.subTest(accepted=accepted):
                self.assertIsNone(pup_format.expect_oid_problem(accepted),
                                  "a legal expectation is now refused, which will read as a broken tool "
                                  "rather than a broken claim")
        for refused in ("sha1:" + digits, "sha1:" + "0" * 40, "md5:" + digits, ":" + digits,
                        "sha256 :" + digits, "sha256: " + digits,
                        "sha256:" + digits[:63], "sha256:" + digits + "0",
                        "the real one", "sha256:", "sha256:" + digits + ":extra"):
            with self.subTest(refused=refused):
                self.assertIsNotNone(pup_format.expect_oid_problem(refused),
                                     "the boundary stopped refusing this, and the report would call it a "
                                     "mismatch about bytes")
                self.assertIn("expect-oid", pup_format.expect_oid_problem(refused))


class WiringCoverageTests(_Scratch):
    """The reader's own boundaries, and the application's plumbing, checked from this side of the seam.

    Two rules live here because they are rules *about* the reader rather than about a file: that a
    verification needs an expectation the tool was handed, and that the ceiling a verdict earns travels
    with it into the report the Windows app prints. The C# mirror of the second rule is
    ``PupContainerGateTests.TheSequenceTheApplicationRunsKeepsTheFourConfigurationsApart``; the mirror of
    the first is the settings boundary that refuses to persist a malformed digest. Both are stated twice on
    purpose, because the failure mode is one side being right and the other never being wired to it.
    """

    REPO = Path(__file__).resolve().parents[1]

    def _source(self, *parts: str) -> str:
        return (self.REPO.joinpath(*parts)).read_text(encoding="utf-8")

    def test_the_reader_never_volunteers_the_declaration_in_the_file_as_the_expectation(self) -> None:
        """The pointer declares a digest. Reading that declaration and comparing it to itself is not a
        verification of anything, so the tool must be structurally unable to do it on its own initiative.

        The distinction is thin and load-bearing: the report *does* carry the declared oid, because it is a
        fact about the file, and the integrity state *does not* consume it. A future edit that wires the two
        together would produce a green run, a `match`, and nothing verified — which is why this asserts the
        absence of an expectation on a file whose declaration is right there in the same JSON, rather than
        only asserting the state name.
        """
        declared = "42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb"
        blob = (f"version https://git-lfs.github.com/spec/v1\n"
                f"oid sha256:{declared}\nsize 1423697408\n").encode("ascii")
        report = self.inspect("wired.PUP", blob)

        self.assertEqual("pointer-only", report["verdict"])
        self.assertEqual(declared, report["oid_sha256"], "the declaration is a fact and must be reported")
        integrity = report["integrity"]
        self.assertEqual("not_requested", integrity["state"])
        self.assertIsNone(integrity.get("expected_sha256"),
                          "the reader filled the expectation in from the file it was reading")
        self.assertIsNone(integrity.get("computed_sha256"))
        self.assertIsNone(integrity.get("declaration_agrees"),
                          "there is no second value here, so there is no agreement to report either")

        # And the shape of the entry point is part of the guarantee: an optional keyword, with no default
        # that could ever be the file's own content.
        import inspect as py_inspect

        parameter = py_inspect.signature(pup_format.inspect).parameters["expect_oid"]
        self.assertIsNone(parameter.default,
                          "`expect_oid` grew a default; a tool that can guess the expected digest is a tool "
                          "that can certify a file against itself")
        self.assertIs(parameter.kind, py_inspect.Parameter.KEYWORD_ONLY,
                      "a positional expectation is one a caller can fill in from the wrong place by accident")

    def test_the_expectation_a_file_cannot_choose_arrives_through_the_application_configuration(self) -> None:
        """Where the app's expectation comes from is the whole content of this case.

        The property has to be absent by default (so a packaged app reports `not_requested` rather than
        inventing a claim), untyped-as-required in the settings record (so nobody is forced to configure a
        firmware digest), round-tripped by the JSON store, validated for *shape* at the boundary (a digest
        missing a character is not a weaker expectation but a different one, and the report must not print a
        mismatch about it), and read by the probe once, as configuration. Each link is a place where the
        feature can exist, be tested, and still never reach a user.
        """
        settings = self._source("app", "src", "PC5.Core", "Configuration", "Pc5Settings.cs")
        probe = self._source("app", "src", "PC5.App", "Platform", "WindowsHostProbe.cs")
        composition = self._source("app", "src", "PC5.App", "App.xaml.cs")
        self_check = self._source("app", "src", "PC5.App", "Diagnostics", "StartupSelfCheck.cs")

        self.assertIn("public string? FirmwareExpectedSha256 { get; init; }", settings,
                      "the property is gone, or has become a type that cannot express 'nobody configured it'")
        self.assertNotIn("FirmwareExpectedSha256 { get; init; } =", settings,
                         "the expectation now has a default, which is a claim the settings file invented")
        self.assertIn("public long? FirmwareExpectedSizeBytes { get; init; }", settings,
                      "the independently sourced expected payload size is not persisted")
        self.assertNotIn("FirmwareExpectedSizeBytes { get; init; } =", settings,
                         "an expected payload size must never be invented by a default")
        self.assertIn("FirmwareExpectedSizeBytes is < 0", settings,
                      "negative expected payload sizes must be rejected at the settings boundary")
        self.assertIn("requires a valid firmwareExpectedSha256", settings,
                      "an expected size alone must not be presented as payload integrity")
        self.assertIn("IsExpectedDigestShape(FirmwareExpectedSha256)", settings,
                      "`Problems()` no longer refuses a malformed expectation, so one would reach the report "
                      "as a statement about bytes")
        self.assertIn("firmwareExpectedSha256", settings,
                      "the rejection does not name the field a user would have to edit")
        problems = re.search(r"public IReadOnlyList<string> Problems\(\).*", settings, re.S)
        self.assertIsNotNone(problems, "the settings record no longer declares its own validator")
        self.assertIn("firmwareExpectedSha256", problems.group(0),
                      "the refusal is raised outside `Problems()`, so it will never reach the file the "
                      "SettingsStore refuses to write")

        self.assertRegex(composition,
                         r"new Platform\.WindowsHostProbe\(\s*settings\.FirmwarePath,\s*"
                         r"settings\.FirmwareExpectedSha256,\s*settings\.FirmwareExpectedSizeBytes\s*\)",
                         "the composition no longer passes the configured digest and size expectation to the probe")
        self.assertIn("PupContainer.VerifyIntegrity(FirmwarePath ?? string.Empty, FirmwareExpectedSha256, container,",
                      probe, "the probe's integrity call no longer uses the configured expectation")
        self.assertIn("expectedPayloadBytes: FirmwareExpectedSizeBytes", probe,
                      "the independently configured expected size no longer reaches the integrity API")
        self.assertIn('"ps5-container-integrity"', self_check,
                      "the self-check no longer holds this wiring to a ceiling, which leaves the finding "
                      "unproven anywhere but a hosted run")

    def test_the_pointer_whose_own_oid_is_the_expectation_is_still_not_a_verification(self) -> None:
        """The most flattering input the pipeline can receive, over the repository's real sample.

        A user who configures exactly the digest the pointer declares gets `declaration_agrees: true`, and
        that `true` is the number a summary would most easily turn into "verified". The state has to stay
        `not_a_payload`, the ceiling has to say which two strings agreed, and the payload's size — the one
        fact a reviewer could hash and compare — has to remain *outside* the report as a declaration.
        """
        root = self.REPO
        pointer = root / "PS5UPDATE.PUP"
        if not pointer.is_file():
            self.skipTest("the repository's own pointer file is not in this checkout")
        text = pointer.read_text(encoding="ascii")
        declared = text.split("oid sha256:")[1].split("\n")[0].strip()
        report = pup_format.inspect(str(pointer), expect_oid="sha256:" + declared)
        integrity = report["integrity"]

        self.assertEqual("pointer-only", report["verdict"])
        self.assertEqual("not_a_payload", integrity["state"])
        self.assertIs(True, integrity["declaration_agrees"])
        self.assertEqual(declared, integrity["expected_sha256"])
        self.assertEqual(declared, integrity["declared_oid_sha256"])
        self.assertNotIn("computed_sha256", integrity,
                         "a payload digest was computed for a file that holds none: `computed_sha256` is "
                         "reserved for bytes that were actually hashed")
        self.assertEqual(pup_format.INTEGRITY_CEILING_NOT_A_PAYLOAD, integrity["ceiling"])
        self.assertEqual(pup_format.CEILING_POINTER, report["not_proven"])
        self.assertEqual(1423697408, report["declared_size_bytes"],
                         "the declared size is a fact about the pointer's text, and the only reason it stays "
                         "a declaration is that nothing here can check it")
        self.assertNotIn("firmware_version", report,
                         "the report grew a firmware version field again, which is the claim the whole "
                         "subsystem has been rebuilt three times to stop making")


class CoverageTests(_Scratch):
    """What the 64 KiB read window reached, as data the caller cannot accidentally omit."""

    def test_a_legible_table_reports_how_much_of_it_the_window_saw(self) -> None:
        """`header-readable` means the table is legible, not that the package was read.

        The fixture containers are small enough to fall entirely inside the window, so `covered` equals
        `entries` there; the assertion that matters is that the pair exists and is arithmetic, because the
        day a sample is added whose payload lies past 64 KiB is the day a report that cannot say so starts
        reading like a full inspection.
        """
        path = self.file("small.PUP", mkpup.build_2013([("A.BIN", b"PC5SYN" * 40),
                                                         ("B.BIN", b"PC5SYN" * 60)]))
        report = pup_format.inspect(str(path))
        if True:
            coverage = report["coverage"]["slb2-2013"]
            self.assertEqual(2, coverage["entries"])
            self.assertEqual(2, coverage["covered_by_read_window"])
            self.assertEqual(0, coverage["bytes_past_read_window"])
            self.assertIs(False, coverage["partially_inspectable"])

    def test_the_window_is_what_bounds_the_claim_not_the_file(self) -> None:
        import tempfile

        path = self.file("big.PUP", mkpup.build_2013([("A.BIN", b"PC5SYN" * 40),
                                                      ("B.BIN", b"\0" * (1 << 20))]))
        report = pup_format.inspect(str(path))
        if True:
            coverage = report["coverage"]["slb2-2013"]
            self.assertEqual(2, coverage["entries"])
            self.assertLess(coverage["covered_by_read_window"], coverage["entries"],
                            "a one-megabyte entry cannot be covered by a 64 KiB window, and a report that "
                            "says otherwise has read a byte it never read")
            self.assertGreater(coverage["bytes_past_read_window"], 0)
            self.assertIs(True, coverage["partially_inspectable"])
            self.assertEqual(pup_format.HEADER_OK, report["verdict"],
                             "the verdict stays about the header and table; the coverage field is what "
                             "keeps it from being over-read")


class CrossLanguageAgreement(_Scratch):
    """The two readers are pinned to each other by a generated table, and the table is pinned to Python.

    ``PupCrossLanguageFixture.cs`` carries the C# expectations; the generator that produced them is the
    Python reader itself. These cases are what make that file evidence rather than a snapshot someone
    pasted once: if the reader's verdict moves, or if an expectation is edited in C# to match a C#
    change, the suite here goes red before the hosted run does.
    """

    def test_generated_files_match_what_the_python_reader_says_today(self) -> None:
        json_text, csharp = pup_fixture.render()
        committed_json = pup_fixture.JSON_PATH.read_text(encoding="utf-8")
        committed_cs = pup_fixture.CSHARP_PATH.read_text(encoding="utf-8")
        self.assertEqual(json_text, committed_json,
                         "tests/fixtures/pup_cross_language.json is stale: run `make pup-fixture`")
        self.assertEqual(csharp, committed_cs,
                         "app/tests/PC5.Core.Tests/PupCrossLanguageFixture.cs is stale: run "
                         "`make pup-fixture` (never edit the expectations in C#)")

    def test_every_case_name_reaches_the_csharp_table(self) -> None:
        _, csharp = pup_fixture.render()
        names = [case["name"] for case in pup_fixture.build()["cases"]]
        self.assertGreaterEqual(len(names), 20)
        for name in names:
            with self.subTest(name):
                self.assertEqual(1, csharp.count(f'new(\n            "{name}",'))
        # A case that exists in the generator but not in the table would pass silently in both languages.
        self.assertEqual(len(names), csharp.count("new(\n            \""))

    def test_the_csharp_enum_and_the_python_verdicts_are_one_to_one(self) -> None:
        """Neither side may gain a verdict the other does not know about."""
        source = (REPO / "app" / "src" / "PC5.Core" / "Firmware" / "PupContainer.cs").read_text(encoding="utf-8")
        start = source.index("public enum PupContainerVerdict")
        body = source[start:source.index("}", start)]
        # A member is a line that is only an identifier and a comma; doc comments and the declaration
        # itself are excluded by shape rather than by a list of prefixes someone has to keep current.
        members = re.findall(r"^ {4}([A-Z][A-Za-z]+),$", body, re.MULTILINE)
        self.assertGreaterEqual(len(members), 6, "no enum members parsed; this test stopped checking anything")
        self.assertEqual(sorted(set(pup_fixture.VERDICT_TO_ENUM.values())), sorted(set(members)),
                         "the C# verdict enum and the Python verdict set are no longer one-to-one")

    def test_the_python_integrity_states_map_to_csharp_and_local_refusals_are_explicit(self) -> None:
        """The generated comparison vocabulary is shared; app-only refusal states are reviewed separately.

        The Python fixture exercises the five integrity states shared with C#. PC5 has two additional
        fail-closed findings: InvalidExpectation for malformed persisted configuration, and Unavailable when
        the path cannot be read completely after probing. The Python CLI rejects malformed expectations before
        it emits a report, and its generated fixture does not model filesystem races, so those two C# states
        do not belong in the cross-language fixture map. Requiring the exact difference keeps a new state from
        silently escaping either the generated cases or an explicit review of this boundary.
        """
        source = (REPO / "app" / "src" / "PC5.Core" / "Firmware" / "PupContainer.cs").read_text(encoding="utf-8")
        start = source.index("public enum PupIntegrityState")
        body = source[start:source.index("\n}", start)]
        members = set(re.findall(r"^(?:\s{4})(\w+)[,;]?$", body, re.M))
        shared = set(pup_fixture.INTEGRITY_TO_ENUM.values())
        self.assertGreaterEqual(len(members), 5, "no members parsed; this test stopped checking anything")
        self.assertTrue(shared.issubset(members),
                        f"a Python fixture state no longer maps to C#: {sorted(shared - members)}")
        self.assertEqual({"InvalidExpectation", "Unavailable"}, members - shared,
                         "new C#-only integrity states need an explicit Python boundary or review decision")
        self.assertEqual(sorted(shared), sorted("".join(w.capitalize() for w in s.split("_"))
                                                for s in pup_fixture.INTEGRITY_TO_ENUM),
                         "a state stopped mapping to its own PascalCase name, which is the derivation "
                         "PupCrossLanguageTests relies on")

    def test_the_integrity_states_the_tool_can_reach_are_all_reachable_in_practice(self) -> None:
        """The mapping is not enough; the *default* bound has to leave the states reachable.

        If `MAX_HASH_BYTES` ever drops below the size of the repository's own fixtures, every small-file
        comparison silently becomes a refusal, and `match` would survive only in the generated table. The
        ceiling is checked against the largest case the suite actually hashes.
        """
        largest = max(len(blob) for _, blob in pup_fixture.cases())
        self.assertLess(largest, pup_format.MAX_HASH_BYTES,
                        "the default hash ceiling no longer covers the suite's own cases")
        self.assertGreater(pup_format.MAX_HASH_BYTES, 1 << 20,
                           "a hash ceiling under a megabyte is a refusal by default, not a bound")
        for name, blob in pup_fixture.cases():
            with self.subTest(name):
                report = pup_format.inspect(str(self.file(name, blob)),
                                            expect_oid="sha256:" + hashlib.sha256(blob).hexdigest(),
                                            max_hash_bytes=pup_format.MAX_HASH_BYTES)
                if report["verdict"] != pup_format.POINTER_ONLY:
                    self.assertIn(report["integrity"]["state"], ("match", "mismatch"),
                                  "a case the fixture compares by hashing came back as a refusal, which "
                                  "means the state under test is the tool's bound and not the bytes")

    def test_the_fixture_blobs_are_small_enough_to_be_reviewed(self) -> None:
        """A fixture directory that quietly acquired a real 1.4 GB package would be its own problem.

        The bound is the check: an entry table's verdict is decided in the first kilobytes, so any case
        that needs hundreds of kilobytes is either a mistake or somebody's firmware, and the second is
        not something this repository may carry without a legal basis. The pointer case is exempt
        because it is the repository's own 135-byte file.
        """
        for name, blob in pup_fixture.cases():
            with self.subTest(name):
                self.assertLessEqual(len(blob), 1 << 19, f"{name} is {len(blob)} bytes")
                self.assertNotEqual(1423697408, len(blob), "a fixture may not be a full package")



class PointerReaderAgreementTests(unittest.TestCase):
    """Four readers of one grammar, one answer each — measured over the blobs where they used to differ.

    `tools/pup_format.py` defines what a Git LFS pointer is; `tools/firmware.py`, `tools/presentation.py` and
    `tools/pup_identity.py` each answered "is this a pointer?" from their own test — two `startswith` prefixes
    (of *different lengths*, so they disagreed with each other as well) and a second compiled copy of the
    grammar. The loose readers said "pointer" to any file that opens with the version line, which is 10 of the
    15 blobs in the battery below, and `presentation` wrote that answer into the generated README row while
    `firmware` promised the reader that "the bytes hash the object id" for bytes naming no object. So this
    class is not a test of the grammar — `parse_pointer` has its own — it is the check that nobody re-answers
    the question, plus the property that made the disagreement safe to have: a refused pointer used to be
    reported three different ways, and now it is one state with a sentence about which line failed.
    """

    M = pup_format.LFS_POINTER_MARKER
    OID = b"oid sha256:" + b"c" * 64

    def battery(self) -> dict:
        m = self.M
        return {
            "well-formed": m + b"\n" + self.OID + b"\nsize 10\n",
            "no trailing newline": m + b"\n" + self.OID + b"\nsize 10",
            "NUL padded": m + b"\n" + self.OID + b"\nsize 10\n" + b"\0" * 16,
            "fields reordered": m + b"\nsize 10\n" + self.OID + b"\n",
            "size not a number": m + b"\n" + self.OID + b"\nsize 10 KiB\n",
            "oid uppercase": m + b"\noid sha256:" + b"C" * 64 + b"\nsize 10\n",
            "oid too short": m + b"\noid sha256:" + b"c" * 63 + b"\nsize 10\n",
            "size repeated": m + b"\n" + self.OID + b"\nsize 10\nsize 11\n",
            "marker alone": m + b"\n",
            "crlf endings": m + b"\r\n" + self.OID + b"\r\nsize 10\r\n",
            "later spec version": b"version https://git-lfs.github.com/spec/v2\n" + self.OID + b"\nsize 10\n",
            "marker as substring": b"prefix " + m + b"\n" + self.OID + b"\nsize 10\n",
            "trailing blank line": m + b"\n" + self.OID + b"\nsize 10\n\n",
            "not a pointer": b"SLB2" + bytes(64),
            "empty": b"",
        }

    def expected(self, state: str):
        return {pup_format.POINTER: "git-lfs-pointer",
                pup_format.POINTER_MARKER_REFUSED: "git-lfs-pointer-refused",
                pup_format.NOT_POINTER: None}[state]

    def test_every_reader_gives_the_grammars_answer_for_every_blob(self):
        for name, blob in self.battery().items():
            with self.subTest(blob=name):
                state = pup_format.pointer_state(blob)
                self.assertIn(state["state"], (pup_format.POINTER, pup_format.POINTER_MARKER_REFUSED,
                                               pup_format.NOT_POINTER), "a fourth state has no ceiling")
                kind, sentence = firmware.identify(blob[:64], blob)
                want = self.expected(state["state"])
                if want is None:
                    self.assertFalse(kind.startswith("git-lfs"),
                                     f"{name}: `firmware` calls a file that never claims the marker a pointer "
                                     "variant after all")
                else:
                    self.assertEqual(want, kind,
                                     f"{name}: `firmware` reads {kind}, the grammar reads {state['state']}")
                    self.assertNotIn("", [sentence])
                work = Path(scratch.directory("pup_format_agreement", name.replace(" ", "-")))
                path = work / "PS5UPDATE.PUP"
                path.write_bytes(blob)
                facts = P.pup_facts(path)
                self.assertEqual(state["state"] == pup_format.POINTER, facts["pointer"],
                                 f"{name}: the generator's `pointer` fact is not the grammar's answer")
                self.assertEqual(state["state"] != pup_format.NOT_POINTER, facts["marker"],
                                 f"{name}: the generator lost the difference between 'no marker' and "
                                 "'marker, refused'")
                if state["state"] == pup_format.POINTER:
                    self.assertIsNone(facts["refusal"], "a pointer that parses still owes a refusal sentence")
                    self.assertEqual(state["oid_sha256"], facts["oid"])
                    self.assertEqual(state["declared_size_bytes"], facts["size"])
                else:
                    self.assertTrue(facts["refusal"], f"{name}: a refused file printed no reason")

    def test_a_refused_pointer_is_printed_as_refused_and_not_as_a_pointer(self):
        """The generated row is the artefact a reader trusts, and it used to lie in exactly one case.

        `pup_markdown` printed `a Git LFS pointer` whenever the bytes started with a shorter prefix than the
        grammar's version line, and `unknown` otherwise — two states for three, and the one state that matters
        (the file announces an object and fails to name it) was printed as a claim about a pointer that parses.
        """
        blob = self.M + b"\nsize 10\n" + self.OID + b"\n"  # reordered: refused
        work = Path(scratch.directory("pup_format_agreement", "row"))
        path = work / "PS5UPDATE.PUP"
        path.write_bytes(blob)
        row = P.pup_markdown(path)
        self.assertNotIn("| working-tree content | a Git LFS pointer", row,
                         "a file the grammar refused is still advertised as a pointer in the shipped table")
        self.assertIn("not a readable pointer", row, "the middle state has no row, which is how it got lost")
        self.assertIn("the second line", pup_format.pointer_state(blob)["detail"],
                      "the refusal has to name the line that failed; a bare `no` is the loose readers' "
                      "answer wearing the strict reader's clothes")

    def test_a_refusal_never_echoes_the_bytes_it_refused(self):
        """A refusal that quotes the rejected field puts the refused value back where a reader looks.

        `tests/test_presentation.py` holds the same rule for the repeated-`oid` case with `assertNotIn`; this
        is the general form, at the source of the sentence, because three tools quote `pointer_state`'s detail
        and only one of them has a table to spoil.
        """
        leak = b"a" * 64
        for name, blob in (("uppercase oid", self.M + b"\noid sha256:" + b"A" * 64 + b"\nsize 1\n"),
                           ("trailing junk", self.M + b"\n" + self.OID + b"\nsize 1ZZ" + leak[:8] + b"\n")):
            with self.subTest(blob=name):
                detail = pup_format.pointer_state(blob)["detail"]
                self.assertNotIn(leak[:8].decode(), detail, f"{name}: the refusal quotes the payload")
                self.assertNotIn("b'", detail, f"{name}: the refusal embeds a Python repr of the bytes")

    def test_no_second_copy_of_the_marker_or_the_grammar_exists(self):
        """Ownership, checked as text: the single source is single because nothing else may hold it.

        Matched as code, not as prose — the comments in these files quote the version line to explain the
        rule, and a gate that matched prose would be a gate on the explanation. §122 met the same trap in
        `tools/app_evidence.py`, one cycle before it could matter here.
        """
        readers = ("tools/firmware.py", "tools/presentation.py", "tools/pup_identity.py")
        for rel in readers:
            source = (REPO / rel).read_text(encoding="utf-8")
            code = "\n".join(line for line in source.splitlines()
                              if not line.lstrip().startswith("#"))
            self.assertNotIn("version https://git-lfs", code,
                             f"{rel} carries its own copy of the marker literal; ask `pup_format` instead")
            self.assertNotIn("spec/v1", code, f"{rel} spells the version line again, which is how a second "
                                              "grammar starts")
        owner = (REPO / "tools/pup_format.py").read_text(encoding="utf-8")
        self.assertIn("LFS_POINTER_MARKER = b\"version https://git-lfs.github.com/spec/v1\"", owner,
                      "the module that owns the marker no longer defines it, so the readers above have nothing "
                      "to defer to")




if __name__ == "__main__":
    unittest.main(verbosity=2)
