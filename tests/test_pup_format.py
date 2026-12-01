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
        verdicts = {pup_format.ABSENT, pup_format.POINTER_ONLY, pup_format.NOT_PUP, pup_format.HEADER_OK,
                    pup_format.TABLE_UNREADABLE, pup_format.TABLE_OPAQUE, pup_format.TRUNCATED}
        self.assertEqual(verdicts, set(pup_format.CEILING),
                         "a verdict was added, or a ceiling retired: the two maps have to move together, "
                         "because the wrapper looks the sentence up by verdict and refuses to guess")
        self.assertEqual(3, len(set(pup_format.CEILING.values())),
                         "three findings, three ceilings: collapsing them is how 'nothing was read' and "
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
        self.assertEqual(pup_format.ABSENT, report["verdict"])
        self.assertIn("the file could not be read", report["detail"])
        self.assertEqual(pup_format.CEILING_NOT_READ, report["not_proven"])

    def test_the_absent_ceiling_survives_both_ways_to_be_absent(self):
        """The exact hosted failure, pinned where a runner exists to catch it.

        Two sentences share the `Absent` verdict — nothing at the path, and something at the path that
        would not open — and both must bound themselves with "the file was not read". The C# shipped the
        first one falling through to the container ceiling, which is a sentence about a file that was
        opened: false in the least interesting direction, since it *overstates* what was examined.
        """
        missing = pup_format.inspect(str(self.work / "nope.PUP"))
        self.assertEqual(pup_format.ABSENT, missing["verdict"])
        self.assertEqual(pup_format.CEILING_NOT_READ, missing["not_proven"])
        self.assertNotIn("container", missing["not_proven"],
                         "a missing file must not be bounded by a sentence about containers")
        self.assertNotIn("container", pup_format.CEILING_NOT_READ)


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
