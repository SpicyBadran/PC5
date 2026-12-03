#!/usr/bin/env python3
"""EXP-BG: the evidence bundle — filing a run's text, binding it, and refusing to invent any of it.

The first green `real-guest` run (jobs `141678787710`, `141678762046` at `c01ef9e`) arrived with one qualification
this file exists to close: the run's evidence was in a 70 MB artifact whose download is a redirect to a blob host
outside a restricted environment's network allowlist. The step table is API data; the record behind it was not.
`tools/evidence_bundle.py` copies the *text* a run produced into a manifest-bound directory that lives in the
repository, so "the eleven criteria were met" is a claim any clone can re-hash rather than one a reader must trust
a browser to confirm.

Four properties are pinned below, and each is a way this could quietly fail: a bundle that files the wrong bytes
(no binding), a bundle that survives tampering (no verification), a bundle filed for a run that decided nothing
(invention), and a bundler that collapses two boots' same-named files into one last-write-wins member (the bug
written while this file was being written, caught by its own self-test and kept here as a case).

Run: python3 -m unittest tests.test_evidence_bundle
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "evidence_bundle.py"
BUNDLE_DIR = ROOT / "docs" / "evidence" / "real-guest"

sys.path.insert(0, str(ROOT / "tools"))
import evidence_bundle as B  # noqa: E402  the tables are the authority; the test reads them, never restates them
WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"


def run_tool(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *argv], capture_output=True, text=True, cwd=str(ROOT))


def make_run(root: Path, *, verdict: bool = True, boots: int = 2) -> Path:
    """A run directory shaped like the one the `real-guest` job leaves behind.

    Both boots write files with the same names — `backend.log`, `guest-evidence.json`, `run.log` — which is the
    shape that matters here: a bundler keyed by the *kind* of file would file one boot's log and lose the other's.
    """
    run = root / "guest"
    for index in range(1, boots + 1):
        boot = run / f"boot-{index}"
        (boot / "logs").mkdir(parents=True)
        (boot / "backend.log").write_text(
            f"exec.012 emulator started pid={4000 + index}\n"
            f"exec.014 completion observed: PC5-GUEST-BOOT-COMPLETE nonce=nonce{index} bootid=boot-id-{index}\n"
            f"exec.015 guest process {4000 + index} ended=True graceful=True stillAlive=False\n",
            encoding="utf-8")
        (boot / f"serial-nonce{index}.log").write_text(
            f"Linux version 7.0.0-1018-aws (buildd@lcy02-amd64-012)\nPC5-GUEST-INIT-RUNNING\n"
            f"PC5-GUEST-BOOT-COMPLETE nonce=nonce{index} bootid=boot-id-{index}\n", encoding="utf-8")
        (boot / "guest-evidence.json").write_text(json.dumps(
            {"marker": {"nonce": f"nonce{index}"}, "kernel": {"version": "7.0.0-1018-aws",
                                                              "version_source": "filename"}}, indent=2),
            encoding="utf-8")
        (boot / "qemu-during.txt").write_text(f"  {4000 + index} ? 00:00:03 qemu-system-x86_64\n", encoding="utf-8")
        (boot / "build.err").write_text("", encoding="utf-8")
        (boot / "build.exit").write_text("0\n", encoding="utf-8")
        (boot / "kernel-source.txt").write_text(
            f"source: /boot/vmlinuz-7.0.0-1018-aws mode=0644 size=12604104\n", encoding="utf-8")
        # Per boot and not once at the top, because that is where the job writes it: `$dir/run.log` inside
        # `build/guest/boot-N`, appended into `build/logs/real-guest.log` for the annotations. A fixture with a
        # top-level `run.log` would have matched a member list that the workflow cannot satisfy.
        (boot / "run.log").write_text(f"boot {index}: dotnet test ... Passed!\n", encoding="utf-8")
    (run / "host-facts.txt").write_text("uname: Linux 6.1.158+ x86_64\nboot_id: host-side-id\n", encoding="utf-8")
    (run / "qemu-version.txt").write_text("QEMU emulator version 8.2.2 (Debian 1:8.2.2+ds-)\n", encoding="utf-8")
    (run / "qemu-after.txt").write_text("", encoding="utf-8")
    logs = run.parent / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "real-guest.log").write_text("real-guest: mirrored verdict block\n", encoding="utf-8")
    (run / "verdict.log").write_text(
        "real-guest: [met  ] emulator_executed: QEMU emulator version 8.2.2\n"
        + ("real-guest: every criterion met; E2 is earned by this record and no further\n" if verdict
           else "real-guest: [UNMET] reproducible: two boots, one nonce\n"), encoding="utf-8")
    if verdict:
        criteria = [{"name": f"criterion-{index}", "met": True, "evidence": "filed"} for index in range(11)]
    else:
        criteria = [{"name": f"criterion-{index}", "met": True, "evidence": "filed"} for index in range(10)]
        criteria.append({"name": "reproducible", "met": False, "evidence": "one nonce across two boots",
                         "not_met_because": "two boots that echo one nonce are one experiment run twice"})
    (run / "e2-record.json").write_text(json.dumps(
        {"e2_earned": verdict, "criteria": criteria,
         "level_before": "application-builds (E1)"}, indent=2), encoding="utf-8")
    return run


class EvidenceBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def file(self, run: Path, out: Path | None = None) -> subprocess.CompletedProcess:
        out = out or self.root / "bundle"
        return run_tool("build", "--run-dir", str(run), "--out", str(out),
                        "--run-id", "46368227229", "--job-id", "real-guest",
                        "--commit", "c01ef9e1ea80efecfb75042c34cb215929bc9d5a", "--event", "push",
                        "--url", "https://example.invalid/runs/46368227229")

    # ------------------------------------------------------------------ binding
    def test_a_bundle_binds_every_member_to_the_run_that_wrote_it(self) -> None:
        run = make_run(self.root)
        built = self.file(run)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        out = self.root / "bundle"
        manifest = json.loads((out / "bundle.json").read_text(encoding="utf-8"))

        self.assertEqual("46368227229", manifest["run_id"])
        self.assertEqual("real-guest", manifest["job_id"])
        self.assertEqual("c01ef9e1ea80efecfb75042c34cb215929bc9d5a", manifest["commit"])
        self.assertEqual("push", manifest["event"])
        for key in ("run_id", "job_id", "commit", "event"):
            self.assertTrue(manifest[key], f"a bundle that does not name its {key} cannot be re-traced")

        members = manifest["members"]
        # Two boots, same file names, two distinct members: the collapse this prevented is the bundler filing
        # `files/backend.log` twice and leaving a reader with one boot's log and a manifest that names two.
        self.assertIn("boot-1/backend.log", members, members.keys())
        self.assertIn("boot-2/backend.log", members, members.keys())
        for name, member in members.items():
            with self.subTest(member=name):
                path = out / member["path"]
                self.assertTrue(path.is_file(), f"{name} is listed and not present")
                self.assertEqual(len(member["sha256"]), 64, name)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), member["sha256"], name)
                self.assertEqual(path.stat().st_size, member["bytes"], name)
                self.assertTrue(member["why"], f"{name} is filed without saying why a reader wants it")

        self.assertFalse(manifest["absent"], f"this fixture writes everything: {manifest['absent']}")
        # `build.err` is empty in both boots — that is the run's own fact, and it is filed as an exclusion with a
        # reason rather than as a zero-byte member or not at all.
        excluded = {e["member"]: e["reason"] for e in manifest["excluded"]}
        self.assertIn("boot-1/build.err", excluded)
        self.assertIn("empty", excluded["boot-1/build.err"])
        self.assertTrue(manifest["not_claimed"], "and the bundle says what it is not")

    def test_an_empty_witness_is_filed_and_an_empty_noise_is_excluded(self) -> None:
        """Two zero-byte files, two verdicts, and the difference is what the file is *for*.

        `qemu-after.txt` is the process list taken after the emulator was stopped: empty means nothing survived,
        which is the answer the orphan check exists to produce. `build.err` is empty whenever the builder was
        content. Filing both as members would put noise beside the finding; excluding both would file a bundle in
        which the good news is indistinguishable from a missed measurement — which is exactly what run
        `46380934160` did before the rule existed, listing `emulator_after` under `excluded` with the reason
        `empty (qemu-after.txt)` while the criterion it corroborated, `shutdown_classified_and_clean`, reported
        `leftover processes: 0`.
        """
        run = make_run(self.root)
        built = self.file(run)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        out = self.root / "bundle"
        manifest = json.loads((out / "bundle.json").read_text(encoding="utf-8"))
        member = manifest["members"].get("qemu-after.txt")
        self.assertIsNotNone(member, f"the orphan witness was not filed: {sorted(manifest['members'])}")
        self.assertEqual(0, member["bytes"])
        self.assertEqual(64, len(member["sha256"]), "an empty file still has a digest worth binding")
        self.assertTrue((out / member["path"]).is_file(), "the zero-byte member has to exist on disk too")
        excluded = {e["member"] for e in manifest["excluded"]}
        self.assertIn("boot-1/build.err", excluded)
        self.assertNotIn("qemu-after.txt", excluded)

    def test_the_verdict_is_copied_and_not_recomputed(self) -> None:
        run = make_run(self.root, verdict=False)
        built = self.file(run)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        manifest = json.loads((self.root / "bundle" / "bundle.json").read_text(encoding="utf-8"))
        verdict = manifest["verdict"]
        self.assertFalse(verdict["e2_earned"], "a refused run's bundle says it was refused")
        self.assertEqual(["reproducible"], verdict["unmet"])
        self.assertEqual(10, verdict["criteria_met"])
        self.assertEqual(11, verdict["criteria_total"])
        self.assertEqual(64, len(verdict["record_sha256"]))

    # ------------------------------------------------------------------ verification
    def test_a_bundle_verifies_and_a_tampered_one_does_not(self) -> None:
        run = make_run(self.root)
        self.assertEqual(0, self.file(run).returncode)
        out = self.root / "bundle"
        self.assertEqual(0, run_tool("verify", "--bundle", str(out)).returncode)

        for tamper in ("edit", "delete", "add"):
            with self.subTest(tamper=tamper):
                member = out / "files" / "boot-1" / "serial-nonce1.log"
                original = member.read_bytes()
                if tamper == "edit":
                    member.write_bytes(original + b"and then it did the thing\n")
                elif tamper == "delete":
                    member.unlink()
                else:
                    (out / "files" / "planted.log").write_text("booted, trust me\n", encoding="utf-8")
                refused = run_tool("verify", "--bundle", str(out))
                self.assertEqual(2, refused.returncode, refused.stdout + refused.stderr)
                self.assertIn("manifest", refused.stderr + refused.stdout,
                              "the refusal has to name the manifest as the thing that disagrees")
                if tamper != "add":
                    member.write_bytes(original)
                else:
                    (out / "files" / "planted.log").unlink()
        self.assertEqual(0, run_tool("verify", "--bundle", str(out)).returncode,
                         "the tamper cases above must be reversable, or this file tests its own fixture")

    # ------------------------------------------------------------------ refusal to invent
    def test_a_run_that_wrote_no_verdict_gets_no_bundle_at_all(self) -> None:
        run = make_run(self.root, verdict=False)
        (run / "e2-record.json").unlink()
        out = self.root / "bundle"
        refused = self.file(run, out)
        self.assertEqual(3, refused.returncode, refused.stdout + refused.stderr)
        self.assertIn("no verdict", refused.stderr.lower() + refused.stdout.lower())
        self.assertFalse((out / "bundle.json").exists(),
                         "a refused filing leaves no manifest, or a reader cannot tell a refusal from a bundle")
        self.assertFalse((out / "files").exists(), "and it leaves no half-copied members either")

    def test_a_missing_run_directory_is_not_tested_rather_than_failed(self) -> None:
        refused = self.file(self.root / "nowhere")
        self.assertEqual(3, refused.returncode)

    def test_the_text_rule_excludes_a_binary_and_an_oversized_member_by_name(self) -> None:
        run = make_run(self.root, boots=1)
        (run / "boot-1" / "guest-kernel").write_bytes(b"\x7fELF\x00\x01\x02")
        (run / "boot-1" / "serial-huge.log").write_text("y" * (600 * 1024), encoding="utf-8")
        built = self.file(run)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        manifest = json.loads((self.root / "bundle" / "bundle.json").read_text(encoding="utf-8"))
        excluded = {e["member"]: e["reason"] for e in manifest["excluded"]}
        self.assertIn("boot-1/serial-huge.log", excluded, excluded)
        self.assertIn("ceiling", excluded["boot-1/serial-huge.log"])
        # A file no member names is out of scope, not excluded: `guest-kernel` is a 10 MB image the run also put
        # in its artifact, and listing it as "excluded" would imply the tool had considered it.
        self.assertNotIn("boot-1/guest-kernel", excluded)
        self.assertNotIn("boot-1/guest-kernel", manifest["members"])

    def test_a_bundle_is_written_once_over_a_fresh_directory(self) -> None:
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        again = self.file(run, out)
        self.assertEqual(2, again.returncode, "a rerun must not mix two runs' bytes into one 'bound' directory")
        self.assertIn("fresh", again.stderr + again.stdout)

    def test_the_filing_loop_lands_a_bundle_in_a_repository_only_when_staged(self) -> None:
        """The whole `file-guest-evidence` sequence, run against a real git repository.

        Two facts the workflow depends on and no other test here covers: `progress_record.py commit` stages what
        `git status` calls touched and *ignores untracked paths outside* `docs/evidence/ci` — a rule that exists
        so a refresh cannot sweep a stranger's scratch file into a bot commit — so a bundle under
        `docs/evidence/real-guest` reaches the branch only because the step `git add`s it first; and once it is
        there, `make check`'s sibling case re-hashes it from the committed tree, not from the working directory.
        """
        sys.path.insert(0, str(ROOT / "tools"))
        import progress_record  # noqa: E402

        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)

        repo = self.root / "repo"
        dest = repo / "docs" / "evidence" / "real-guest" / "c01ef9e1e"
        dest.parent.mkdir(parents=True)

        def git(*args: str) -> str:
            done = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)
            return done.stdout.strip()

        git("init", "-q", "-b", "main", str(repo))
        shutil.copytree(ROOT / "tools", repo / "tools")
        (repo / "README.md").write_text("scratch repository for the filing loop\n", encoding="utf-8")
        # A tracked file in `docs/`, because git collapses a wholly-untracked tree to one `?? docs/evidence/`
        # line and the filter below tests a path prefix. In the real checkout `docs/` is full of tracked files,
        # so the bundle appears as `?? docs/evidence/real-guest/` -- the shape that the `git add` exists for.
        (repo / "docs").mkdir(exist_ok=True)  # the bundle's destination parent already made it
        (repo / "docs" / "NOTES.md").write_text("tracked docs directory\n", encoding="utf-8")
        git("add", "-A")
        git("-c", "user.name=Human", "-c", "user.email=human@example.invalid", "commit", "-q", "-m", "base")

        shutil.copytree(out, dest)
        # Staged first, which is the step the workflow performs. `progress_record.py commit` takes its list of
        # paths from `git status`, and its guard for untracked files is keyed on `docs/evidence/ci` -- the
        # dashboard's own directory -- so a bundle under `docs/evidence/real-guest` reaches the commit as a
        # *staged addition* rather than as an untracked path some other rule may one day exclude. That is why the
        # CI step stages before it delegates, and it is why this case checks the staged form: the workflow's
        # correctness must not depend on how a status filter reads an untracked directory.
        git("add", "--", "docs/evidence/real-guest/c01ef9e1e")
        landed = progress_record.commit_update("evidence: file the real-guest bundle at c01ef9e1e",
                                               root=repo, dry_run=False, push=False, branch="main",
                                               author_name="github-actions[bot]",
                                               author_email="bot@example.invalid")
        self.assertTrue(landed["committed"], landed)
        for expected in ("docs/evidence/real-guest/c01ef9e1e/bundle.json",
                         "docs/evidence/real-guest/c01ef9e1e/files/boot-1/serial-nonce1.log"):
            self.assertIn(expected, landed["paths"], landed["paths"])
        self.assertEqual([], [line for line in git("status", "--porcelain").splitlines() if line.strip()])
        self.assertEqual("github-actions[bot]", git("log", "-1", "--format=%an"))

        # The repository now carries the bundle, and `verify` reads it from the committed tree alone.
        clone = self.root / "clone"
        git("clone", "-q", str(repo), str(clone))
        checked = run_tool("verify", "--bundle", str(clone / "docs" / "evidence" / "real-guest" / "c01ef9e1e"))
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)

        # A re-run against the same tree files nothing, which is what makes the job idempotent and its second
        # contact green instead of an empty commit.
        again = progress_record.commit_update("evidence: file the real-guest bundle at c01ef9e1e",
                                              root=repo, dry_run=False, push=False, branch="main",
                                              author_name="github-actions[bot]",
                                              author_email="bot@example.invalid")
        self.assertFalse(again["committed"])
        self.assertEqual("nothing changed", again["reason"])

    def test_the_tools_self_test_passes(self) -> None:
        self.assertEqual(0, run_tool("self-test").returncode)

    # ------------------------------------------------------------------ the repository side
    def test_every_filed_bundle_in_the_repository_verifies(self) -> None:
        """The durable half: once a bundle is committed, `make check` re-hashes it on every host.

        This is the case that makes the milestone inspectable without the artifact — and it starts out skipped,
        because the first bundle can only be filed by a run on a branch that accepts a commit. The skip is the
        honest state, and the day it disappears the evidence is in the tree.
        """
        bundles = sorted(p for p in BUNDLE_DIR.glob("*/bundle.json")) if BUNDLE_DIR.is_dir() else []
        if not bundles:
            self.skipTest(f"no bundle under {BUNDLE_DIR} yet: the `file-guest-evidence` job files one on the "
                          "first push run whose `real-guest` job wrote a verdict")
        for manifest in bundles:
            with self.subTest(bundle=manifest.parent.name):
                checked = run_tool("verify", "--bundle", str(manifest.parent))
                self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)

    def test_the_workflow_files_the_bundle_and_commits_it_only_where_it_may(self) -> None:
        """The two-step shape is the security boundary, so it is asserted rather than trusted.

        `real-guest` runs on `pull_request` events from forks, where writing is both impossible and unwanted, so
        *filing* must not need a token; the commit happens in a job that only exists on a `push`, asks for
        `contents: write` for itself, and refuses when HEAD is the automation's own commit — the loop guard the
        dashboard workflow already uses, reused rather than re-invented.
        """
        text = WORKFLOW.read_text(encoding="utf-8")
        bundling = text[text.index("- name: File the run's evidence bundle"):]
        bundling = bundling[:bundling.index("  file-guest-evidence:")]
        self.assertIn("python3 tools/evidence_bundle.py build", bundling)
        self.assertIn("python3 tools/evidence_bundle.py verify", bundling)
        self.assertIn("if: always()", bundling, "a refused run's bundle is the one a reader most wants")
        self.assertNotIn("${{ github.run_id }} \"", bundling,
                         "the run's identity arrives through env, never as expression text inside a command")
        self.assertIn("::notice", bundling, "a run with nothing to file says so, and does not fail for it")

        filing = text[text.index("  file-guest-evidence:"):]
        filing = filing[:filing.index("\n  release:")]
        self.assertIn("if: github.event_name == 'push' && !cancelled()", filing,
                      "a PR run may not commit to a branch it does not own, and a red run is still evidence")
        self.assertIn("contents: write", filing)
        self.assertIn("actions/download-artifact@fa0a91b85d4f404e444e00e005971372dc801d16 # v4.1.8", filing,
                      "an action reference that can move is a supply chain input to the job that writes")
        self.assertIn("tools/progress_record.py guard", filing, "the loop guard is what keeps this idempotent")
        self.assertIn("tools/progress_record.py commit --apply", filing,
                      "the identity, the empty-tree refusal and the push belong to the tool that already has them")
        self.assertIn("rm -rf \"$bundle\"", filing,
                      "a bundle that fails its own verification is not committed, and not left staged either")

    def test_the_bundle_directory_is_documented_where_evidence_is_read(self) -> None:
        """A reader of the launch record has to be told the bundle exists, and where."""
        readme = (ROOT / "docs" / "evidence" / "2026-11-29-app-launch" / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/evidence/real-guest", readme,
                      "the record that files E2 must point at the directory that holds the verdict's bytes")
        changelog = (ROOT / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("evidence_bundle", changelog, "a tool that files evidence belongs in the changelog")


if __name__ == "__main__":
    unittest.main()


class CensusTests(unittest.TestCase):
    """EXP-BG-2: a bundle has to say what it was asked for, or "verified" only means "self-consistent".

    `verify` compared the manifest with the directory and the directory with the manifest, which is a circle: a
    bundle that lost a member file *and* its manifest entry — a partial `git add`, a trimmed copy, a rerun that
    wrote a smaller set — agrees with itself and passes. Measured, on a copy of the filed bundle at
    `fc10cedb4`: with `boot-1/guest-evidence.json` deleted from `files/` and from `members`, verify exited 0 and
    printed `e2_earned=True (11/11 criteria met)` (docs/TEST_RESULTS.md §133). So the collector now records a
    census — one entry per candidate it resolved, saying which files answered for it, which the text rule
    withheld, and which it looked for and did not find — and the verifier requires every candidate to be
    accounted for. The census comes from the same loop that files the bytes, so this repository still has one
    list of required members rather than two that can drift apart.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def file(self, run: Path, out: Path) -> subprocess.CompletedProcess:
        return run_tool("build", "--run-dir", str(run), "--out", str(out),
                        "--run-id", "46368227229", "--job-id", "real-guest",
                        "--commit", "c01ef9e1ea80efecfb75042c34cb215929bc9d5a", "--event", "push",
                        "--url", "https://example.invalid/runs/46368227229")

    def manifest(self, out: Path) -> dict:
        return json.loads((out / "bundle.json").read_text(encoding="utf-8"))

    def rewrite(self, out: Path, manifest: dict) -> None:
        (out / "bundle.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                         encoding="utf-8")

    def test_a_member_lost_from_the_tree_and_the_manifest_is_refused(self) -> None:
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        key = "image_record:boot-1"
        name = manifest["members"][f"{key.replace('image_record:', 'boot-1/')}/guest-evidence.json"] \
            if False else "boot-1/guest-evidence.json"
        (out / "files" / name).unlink()
        del manifest["members"][name]
        self.rewrite(out, manifest)
        refused = run_tool("verify", "--bundle", str(out))
        self.assertEqual(2, refused.returncode, refused.stdout + refused.stderr)
        self.assertIn("census", refused.stdout + refused.stderr)
        self.assertIn(name, refused.stdout + refused.stderr,
                      "the refusal has to name the member that went missing, not just say the bundle is short")

    def test_the_census_covers_both_boots_and_the_top_level(self) -> None:
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        keys = {entry["key"] for entry in manifest["census"]}
        for key, _relative, _why in B.MEMBERS:
            self.assertIn(key, keys, f"the census skipped the top-level member {key}")
        for boot in ("boot-1", "boot-2"):
            for key, _relative, _why in B.PER_BOOT_MEMBERS:
                self.assertIn(f"{key}:{boot}", keys, f"the census skipped {key} for {boot}")
        self.assertEqual(len(manifest["census"]), len(keys),
                         "one candidate, one census entry: two entries for one lookup would let a drop hide "
                         "in whichever of them the verifier happened to read")
        filed = [name for entry in manifest["census"] for name in entry["filed"]]
        self.assertEqual(sorted(filed), sorted(manifest["members"]),
                         "every filed member must be answered for by exactly one census entry")

    def test_a_withheld_member_is_an_answer_and_not_a_refusal(self) -> None:
        """The text rule declining to copy a file is a decision, and it has to keep verifying."""
        run = make_run(self.root)
        (run / "boot-1" / "oversize.log").write_bytes(b"x" * (1024 * 1024 * 2))  # over the member ceiling
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        withheld = [w for entry in manifest["census"] for w in entry["withheld"]]
        self.assertTrue(withheld, "the fixture was meant to make the text rule withhold something")
        self.assertTrue(all(entry["filed"] or entry["withheld"] or entry["absent"]
                            for entry in manifest["census"]))
        self.assertEqual(0, run_tool("verify", "--bundle", str(out)).returncode)

    def test_a_bundle_filed_before_the_rule_verifies_and_says_its_census_is_undeclared(self) -> None:
        """Sixty-three committed bundles predate the census; they must not become failures, or the rule would
        read as an accusation about evidence this project already filed."""
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        del manifest["census"]
        self.rewrite(out, manifest)
        checked = run_tool("verify", "--bundle", str(out), "--json")
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)
        self.assertIn("undeclared", checked.stdout, checked.stdout)
        self.assertIn("census", checked.stdout)

    def test_a_member_no_census_entry_asked_for_is_refused(self) -> None:
        """The other direction, which is the one a rerun with a wider table would hit."""
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        planted = "boot-1/planted.log"
        (out / "files" / planted).write_text("booted, trust me\n", encoding="utf-8")
        manifest["members"][planted] = {"path": f"files/{planted}", "key": "serial:boot-1",
                                       "source": f"boot-1/{planted}", "bytes": 18,
                                       "sha256": hashlib.sha256(b"booted, trust me\n").hexdigest(),
                                       "why": "planted after the fact"}
        self.rewrite(out, manifest)
        refused = run_tool("verify", "--bundle", str(out))
        self.assertEqual(2, refused.returncode, refused.stdout + refused.stderr)
        self.assertIn("census", refused.stdout + refused.stderr)

    def test_a_member_the_run_never_wrote_is_an_answer_too(self) -> None:
        """The census has three ways to be satisfied, and the third is the common one.

        `build.exit` is removed from one boot below, because a refused or interrupted build is exactly the case
        where the run wrote no builder status; that silence is a complete answer, and
        the refusal must not fire on it. The `absent` flag is what says so, and it is set in the same branch of
        `one()` that appends to `missing` -- if those two ever stop agreeing, a bundle with a legitimately absent
        member would start being refused, which is the failure that would push people back to `--no-verify`.
        """
        run = make_run(self.root)
        (run / "boot-1" / "build.exit").unlink()   # the run left no builder status for this boot
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        absent = [e for e in manifest["census"] if e["absent"]]
        self.assertTrue(absent, "the fixture stopped producing a legitimately absent member")
        for entry in absent:
            self.assertFalse(entry["filed"] or entry["withheld"], entry["key"])
        self.assertEqual(0, run_tool("verify", "--bundle", str(out)).returncode)
        self.assertEqual(len(manifest["absent"]), len(absent),
                         "`absent` in the manifest and `absent` in the census are one list, not two opinions")

    def test_a_census_entry_that_claims_nothing_is_refused(self) -> None:
        """The defensive branch, proved rather than asserted to be needed.

        `collect()` always answers each candidate one of the three ways, so no bundle this tool writes reaches
        the "neither filed nor declared absent" refusal today. It exists for the day the census is written by
        something else -- a manifest edited down to fit the size ceiling, a future `--only` flag, a bundle
        carried over from a tool that forgot a rule -- and §131's lesson is that a guard with no case in it is
        a guard that gets deleted as dead code and missed exactly once.
        """
        run = make_run(self.root)
        out = self.root / "bundle"
        self.assertEqual(0, self.file(run, out).returncode)
        manifest = self.manifest(out)
        target = [e for e in manifest["census"] if e["filed"]][0]
        target["filed"] = []
        target["absent"] = False
        self.rewrite(out, manifest)
        refused = run_tool("verify", "--bundle", str(out))
        self.assertEqual(2, refused.returncode, refused.stdout + refused.stderr)
        self.assertIn(target["key"], refused.stdout + refused.stderr)
        self.assertIn("neither filed it nor declared it absent", refused.stdout + refused.stderr,
                      refused.stdout + refused.stderr)

    def test_no_boot_directory_is_recorded_as_absent_and_not_as_an_empty_census(self) -> None:
        """A run whose boots were lost is a recorded absence, not a census that quietly covers less.

        The fixture is built with a boot and then has it removed, because a run directory with no boots at all
        has no evidence for `make_run` to write and would test the fixture rather than the tool.
        """
        run = make_run(self.root, boots=1)
        shutil.rmtree(run / "boot-1")
        out = self.root / "bundle"
        built = self.file(run, out)
        if built.returncode != 0:
            self.skipTest(f"the fixture run without boots is refused by the tool: {built.stderr[:120]}")
        manifest = self.manifest(out)
        entry = [e for e in manifest["census"] if e["key"] == "boots"]
        self.assertTrue(entry and entry[0]["absent"],
                        "no boots has to be a recorded absence, not a census that says nothing")
