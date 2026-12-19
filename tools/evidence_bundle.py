#!/usr/bin/env python3
"""EXP-BG: file a real-guest run's evidence where a reader can open it, and verify it later.

Why this tool exists is a specific gap, not a general one. The `real-guest` job produced its first green run at
`c01ef9e` (jobs `141678787710`, `141678762046`): eleven criteria met, `Failed: 0, Passed: 2`, and the whole of
that verdict readable from the Actions API because a *step table* is API data. What is not API data is the
archive it wrote — `pc5-real-guest-<sha>`, 70 MB, holding `e2-record.json`, the two serial logs, `qemu-version.txt`
and `host-facts.txt`. GitHub answers a download request for an artifact with a redirect to
`productionresultssa*.blob.core.windows.net`, and a sandbox whose egress is an allowlist of five hosts cannot
follow it: `gh run download` fails with `EOF`, `curl` never connects. The consequence for this project is the
one the user named at the milestone: **the result is reported, and the record behind it is not independently
inspected.**

So the fix is not to fetch harder. It is to stop making the durable evidence depend on a channel some readers
cannot reach. The text a boot produces is small — tens of kilobytes against a 10 MB kernel — and it is exactly
what a reviewer needs: the verdict, the guest's own serial lines, the backend's log, the host facts, and the
image records with their digests. This tool packs those into a directory under `docs/evidence/real-guest/<sha>/`
with a manifest that binds every file to a sha256 and binds the directory to a run id, a job id and a commit; the
CI job then files it into the branch that ran, and `make check` verifies it from the tree. The artifact is left
exactly as it was — this is an addition, not a replacement, and the binaries stay out (a kernel image belongs to
a run, its digest belongs to the repository).

Three rules keep it honest, and each has a case in `tests/test_evidence_bundle.py`:

1. **Nothing is invented.** A file the run did not write is recorded as absent, with the path it looked for. A
   bundle whose verdict file is missing is refused with exit 3 — the same "not tested is not a pass" the other
   guest tools use — rather than filed with a verdict this tool made up.
2. **Everything is bound.** The manifest carries the run, job, commit and event it came from, plus each member's
   digest and size. `verify` recomputes them and refuses an unlisted file in the directory, because a bundle that
   cannot notice an addition cannot notice a substitution.
3. **Size and kind are capped.** A member over `MAX_MEMBER_BYTES`, or holding a NUL, is excluded and *named* in
   the manifest. The evidence directory has to stay reviewable as text in a pull request, and the way to keep it
   that way is a rule with an exit code, not a convention.

Exit codes: 0 filed or verified, 2 a usage or integrity refusal, 3 nothing to file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = Path(__file__).name

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_NOT_TESTED = 3

# A serial log for a boot that reaches userspace is a few dozen kilobytes; the ceiling is not a measurement of
# what a boot writes but a statement about what belongs in a text directory. `guest-kernel` is 10 MB and is
# deliberately outside this bundle, by this rule rather than by a name in a list that would need updating.
MAX_MEMBER_BYTES = 512 * 1024
MAX_BUNDLE_BYTES = 4 * 1024 * 1024

BUNDLE_NAME = "bundle.json"

# The members, as (manifest key, path relative to the run directory, why a reader wants it). Globs are allowed in
# the path — `boot-*/serial-*.log` is how a boot's own transcript is named without assuming how many boots ran.
MEMBERS: tuple[tuple[str, str, str], ...] = (
    ("verdict", "e2-record.json", "the decider's own record: every criterion, its evidence line, and exit state"),
    ("verdict_log", "verdict.log", "the same verdict as printed, one line per criterion, for a reader of a log"),
    ("host_facts", "host-facts.txt", "what the building host was, so the guest's boot id can be told apart from it"),
    ("emulator_version", "qemu-version.txt", "the emulator's own --version output, recorded by the job"),
    ("emulator_after", "qemu-after.txt", "aggregate post-stop pgrep output and explicit exit statuses across boots"),
    ("gate_log", "../logs/real-guest.log", "the gate log this job mirrors its verdict and serial tails into"),
)

PER_BOOT_MEMBERS: tuple[tuple[str, str, str], ...] = (
    ("image_record", "guest-evidence.json", "the image this boot ran: digests, nonce, expected marker line"),
    ("serial", "serial-*.log", "the guest's own console transcript, marker line included"),
    ("backend_log", "backend.log", "the production backend's log: exec.012, exec.014, exec.015"),
    ("process_during", "qemu-during.txt", "the process list taken while the guest ran, with the backend's pid"),
    ("process_after", "qemu-after.txt", "the post-stop pgrep output and exit status for this boot"),
    ("kernel_source", "kernel-source.txt", "the source kernel file and its mode, from the privileged copy step"),
    ("build_stderr", "build.err", "the builder's refusal, when it refused; empty when it did not"),
    ("build_exit", "build.exit", "the builder's own status, so a refused build is visible beside the boot it made"),
    ("run_log", "run.log", "what the emulator and `dotnet test` printed for this boot, the annotator's source"),
)


def log(message: str) -> None:
    print(f"evidence-bundle: {message}", flush=True)


def fail(message: str, code: int = EXIT_REFUSED) -> "NoReturn":  # type: ignore[valid-type]
    print(f"evidence-bundle: refusing: {message}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect(run_dir: Path) -> tuple[dict[str, dict], list[str], list[dict], list[dict]]:
    """(members, missing, excluded, census) for one run directory, globs resolved as the run left them.

    A member's name is its path *inside the run directory*, not its bare file name, because `boot-1/backend.log`
    and `boot-2/backend.log` are two different files that a single `files/backend.log` would silently collapse
    into whichever boot was packed last.

    The fourth value is the census: one record per candidate the collector was asked to resolve, saying which
    files answered for it and which are declared absent. It exists because `verify` used to be able to prove
    only that the manifest agrees with the directory, and a bundle that quietly *omits* a required member agrees
    with itself -- measured on a copy of a filed bundle with `boot-1/guest-evidence.json` deleted from the tree
    and from `members`, which verified clean and printed `e2_earned=True` (docs/TEST_RESULTS.md §133). The
    census is written by the same loop that resolves each candidate, so there is still one list of required
    members in this repository and one place that reads it.
    """
    members: dict[str, dict] = {}
    missing: list[str] = []
    excluded: list[dict] = []
    census: list[dict] = []

    def one(key: str, relative: str, why: str, base: Path, bucket: str) -> None:
        entry: dict = {"key": key, "relative": relative, "under": base.name, "why": why,
                       "filed": [], "withheld": [], "absent": False}
        census.append(entry)
        globbed = any(ch in relative for ch in "*?[")
        matches = sorted(base.glob(relative)) if globbed else []
        if not matches:
            direct = base / relative
            matches = [direct] if direct.exists() else []
        if not matches:
            missing.append(f"{key} ({relative} under {base.name})")
            entry["absent"] = True
            return
        for path in matches:
            # The member's *name* is its path inside the run directory, and the manifest is keyed by it. A glob
            # can return several files under one key — two boots' `serial-<nonce>.log` — and a dict keyed by the
            # key would keep the last and lose the rest, which is the same collapse as two `backend.log` files
            # sharing one path. Names are unique because paths are.
            rel = path.relative_to(run_dir).as_posix()
            name = f"{key}/{path.name}" if rel.startswith("..") else rel
            size = path.stat().st_size
            if size == 0:
                # Empty files are not affirmative evidence: a pre-created process capture is indistinguishable
                # from a command that never ran. The guest judge requires a per-boot pgrep exit-status marker, so
                # an actually empty process file is excluded rather than mistaken for a clean stop.
                reason = f"empty ({relative})"
                excluded.append({"member": name, "key": key, "reason": reason})
                entry["withheld"].append({"member": name, "reason": reason})
                continue
            if size > MAX_MEMBER_BYTES:
                reason = f"{size} B exceeds the {MAX_MEMBER_BYTES} B text ceiling"
                excluded.append({"member": name, "key": key, "reason": reason})
                entry["withheld"].append({"member": name, "reason": reason})
                continue
            data = path.read_bytes()
            if b"\x00" in data:
                reason = "binary: the evidence directory stays readable as text"
                excluded.append({"member": name, "key": key, "reason": reason})
                entry["withheld"].append({"member": name, "reason": reason})
                continue
            members[name] = {
                "path": f"files/{name}",
                "key": key,
                "source": rel,
                "bytes": size,
                "sha256": sha256_file(path),
                "why": why,
            }
            entry["filed"].append(name)

    for key, relative, why in MEMBERS:
        one(key, relative, why, run_dir, bucket="")
    boots = sorted(p for p in run_dir.glob("boot-*") if p.is_dir())
    if not boots:
        missing.append("boots (no boot-* directory)")
        # The per-boot table has nothing to resolve against, and that is recorded as one census entry rather
        # than as a census that silently covers only the top-level files: "no boots" and "no per-boot members"
        # are different claims, and the second is the one a reader must not be allowed to infer.
        census.append({"key": "boots", "relative": "boot-*", "under": run_dir.name,
                       "why": "the boot directories themselves", "filed": [], "withheld": [],
                       "absent": True})
    for boot in boots:
        for key, relative, why in PER_BOOT_MEMBERS:
            one(f"{key}:{boot.name}", f"{boot.name}/{relative}", why, run_dir, bucket=boot.name)
    return members, missing, excluded, census


def verdict_of(run_dir: Path) -> dict:
    """The run's own conclusion, copied and not summarised. Refuses to guess it."""
    record = run_dir / "e2-record.json"
    if not record.is_file():
        fail(f"{record} does not exist, so there is no verdict to file; a bundle that invented one would be "
             "the exact thing this tool exists to prevent", EXIT_NOT_TESTED)
    data = json.loads(record.read_text(encoding="utf-8"))
    criteria = data.get("criteria") or []
    return {
        "e2_earned": bool(data.get("e2_earned")),
        "criteria_total": len(criteria),
        "criteria_met": sum(1 for c in criteria if c.get("met")),
        "unmet": [c.get("name") for c in criteria if not c.get("met")],
        "record_sha256": sha256_file(record),
        "source": "build/guest/e2-record.json, read and copied, never rewritten",
    }


def build(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    if not run_dir.is_dir():
        fail(f"{run_dir} is not a directory: there is nothing to file", EXIT_NOT_TESTED)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        fail(f"{out} already holds files; a bundle is written once, over a fresh directory, so that a rerun "
             "cannot leave a mixture of two runs")
    members, missing, excluded, census = collect(run_dir)
    if not members:
        fail(f"{run_dir} yielded no text evidence at all (missing: {', '.join(missing) or 'nothing'})",
             EXIT_NOT_TESTED)
    total = sum(m["bytes"] for m in members.values())
    if total > MAX_BUNDLE_BYTES:
        fail(f"the members total {total} B, above the {MAX_BUNDLE_BYTES} B ceiling for a committed bundle")
    # Read the verdict before anything is written, so a refusal leaves no half-filed bundle behind — the rule
    # `tools/guest_image.py` follows for the same reason: a directory that exists but is not bound is worse than
    # no directory, because the next reader cannot tell a refusal from an interrupted filing.
    verdict = verdict_of(run_dir)

    files = out / "files"
    files.mkdir(parents=True, exist_ok=True)
    for key, member in members.items():
        target = out / member["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((run_dir / member["source"]).read_bytes())

    manifest = {
        "kind": "pc5-real-guest-evidence-bundle",
        "schema": 1,
        "run_id": args.run_id,
        "job_id": args.job_id,
        "commit": args.commit,
        "event": args.event,
        "url": args.url,
        "filed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "verdict": verdict,
        "members": members,
        "absent": missing,
        "excluded": excluded,
        # What the collector was asked for, and how each request was answered. `members` alone can agree with a
        # directory that lost a file; the census is what makes "we looked and it was not there" a claim that can
        # be checked instead of an absence of evidence.
        "census": census,
        "not_claimed": [
            "this bundle is a copy of what one run wrote; it re-decides nothing",
            "the binaries a run built (kernel image, initramfs) are deliberately not here — their digests are in "
            "the per-boot image record, and the run's own artifact still carries the files",
            "the file list is complete only for the paths named above; a run that wrote something else is not "
            "contradicted, it is unfetched",
        ],
    }
    (out / BUNDLE_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    log(f"filed {len(members)} member(s), {total} B, into {out}")
    if missing:
        log(f"absent and recorded as absent: {'; '.join(missing)}")
    if excluded:
        log(f"excluded by the text rule: {', '.join(e['member'] for e in excluded)}")
    return EXIT_OK


def verify(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle)
    manifest_path = bundle / BUNDLE_NAME
    if not manifest_path.is_file():
        fail(f"{manifest_path} is missing, so there is nothing to check against", EXIT_NOT_TESTED)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    members = manifest.get("members") or {}
    for field in ("run_id", "job_id", "commit", "event"):
        if not manifest.get(field):
            problems.append(f"the manifest does not name its {field}, so the bundle is unbound")
    for key, member in sorted(members.items()):
        path = bundle / member["path"]
        if not path.is_file():
            problems.append(f"{key}: {path} listed in the manifest and missing from the tree")
            continue
        size = path.stat().st_size
        if size != member["bytes"]:
            problems.append(f"{key}: manifest says {member['bytes']} B, the file is {size} B")
        digest = sha256_file(path)
        if digest != member["sha256"]:
            problems.append(f"{key}: sha256 is {digest[:16]}…, the manifest binds {member['sha256'][:16]}…")
    listed = {(bundle / m["path"]).resolve() for m in members.values()}
    for path in sorted(bundle.rglob("*")):
        if not path.is_file() or path.name == BUNDLE_NAME:
            continue
        if path.resolve() not in listed:
            problems.append(f"{path.relative_to(bundle)}: present in the directory and not in the manifest")
    # The completeness rule, and its honest limit. Every candidate the collector resolved has to be accounted
    # for here: filed, withheld with a reason, or declared absent. That catches the failure mode the file check
    # cannot see -- a bundle whose directory lost a member *and* whose `members` block lost the entry with it,
    # which agrees with itself perfectly and used to verify green. It does not catch a forged census: only the
    # run's own artifact and the digests bound to it do, and this tool's whole contract is that it re-checks
    # copies rather than re-deciding anything.
    census = manifest.get("census")
    if isinstance(census, list) and census:
        filed = {name for m in members.values() for name in [m["path"].removeprefix("files/")]}
        for entry in census:
            if not isinstance(entry, dict):
                problems.append(f"census: entry {entry!r} is not an object")
                continue
            answers = set(entry.get("filed") or []) | {w.get("member") for w in entry.get("withheld") or []
                                                        if isinstance(w, dict)}
            if not entry.get("absent") and not answers:
                problems.append(f"{entry['key']}: the census asked for `{entry['relative']}` and the bundle "
                                f"neither filed it nor declared it absent")
            # Only `filed` has to be present in the directory. A `withheld` name is the opposite kind of answer --
            # the text rule saw the file and deliberately did not copy it -- so requiring it to appear among the
            # members would refuse every bundle that excludes an empty `build.err`, which is every good run.
            for name in set(entry.get("filed") or []) - filed:
                problems.append(f"{entry['key']}: the census says `{name}` was filed and the directory has no "
                                f"such member")
        declared = {name for e in census if isinstance(e, dict)
                    for name in (e.get("filed") or [])}
        for name in sorted(set(members) - declared):
            problems.append(f"{name}: filed but no census entry asked for it, so the manifest and the census "
                            f"were not written by one pass")
        census_state = f"{len(census)} candidate(s)"
    else:
        census_state = "undeclared (filed before the census rule, so completeness was not checked)"
    if problems:
        for problem in problems:
            print(f"evidence-bundle: {problem}", file=sys.stderr)
        fail(f"{bundle} does not match its manifest ({len(problems)} problem(s))")
    verdict = manifest.get("verdict") or {}
    log(f"verified {bundle}: {len(members)} member(s), verdict e2_earned={verdict.get('e2_earned')} "
        f"({verdict.get('criteria_met')}/{verdict.get('criteria_total')} criteria met), "
        f"census {census_state}, run {manifest['run_id']} at {manifest['commit'][:9]} on {manifest['event']}")
    if args.json:
        print(json.dumps({"ok": True, "members": len(members), "verdict": verdict,
                          "census": census_state, "absent": manifest.get("absent") or [],
                          "commit": manifest["commit"]}, indent=2))
    return EXIT_OK


def self_test() -> int:
    """Exercise the three rules without a run, because the rules are the tool."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = root / "guest"
        (run / "boot-1").mkdir(parents=True)
        (run / "e2-record.json").write_text(json.dumps(
            {"e2_earned": True, "criteria": [{"name": "n", "met": True}]}, indent=2), encoding="utf-8")
        (run / "verdict.log").write_text("real-guest: every criterion met\n", encoding="utf-8")
        (run / "boot-1" / "serial-abc.log").write_text("PC5-GUEST-BOOT-COMPLETE nonce=abc bootid=1\n",
                                                       encoding="utf-8")
        (run / "boot-1" / "backend.log").write_text("exec.014 completion observed\n", encoding="utf-8")
        (run / "boot-2").mkdir()
        (run / "boot-2" / "backend.log").write_text("exec.014 completion observed, second boot\n",
                                                    encoding="utf-8")
        (run / "boot-2" / "guest-evidence.json").write_text('{"marker": {"nonce": "def"}}', encoding="utf-8")
        (run / "boot-1" / "guest-kernel").write_bytes(b"\x00" * 1024)
        (run / "boot-1" / "serial-huge.log").write_text("x" * (MAX_MEMBER_BYTES + 7), encoding="utf-8")
        (run / "boot-1" / "serial-binary.log").write_bytes(b"marker\n\x00\n")
        # The post-stop capture must record pgrep's status: a pre-created empty file is inconclusive, while exit
        # one with no process lines says that this boot left no matching QEMU process.
        pgrep_status = "PC5_QEMU_PGREP_EXIT=1\n"
        (run / "qemu-after.txt").write_text(pgrep_status * 2, encoding="utf-8")
        (run / "boot-1" / "qemu-after.txt").write_text(pgrep_status, encoding="utf-8")
        (run / "boot-2" / "qemu-after.txt").write_text(pgrep_status, encoding="utf-8")
        (run / "boot-1" / "build.err").write_text("", encoding="utf-8")
        out = root / "bundle"
        code = build(argparse.Namespace(run_dir=str(run), out=str(out), run_id="1", job_id="2",
                                       commit="0" * 40, event="push", url="u"))
        manifest = json.loads((out / BUNDLE_NAME).read_text(encoding="utf-8"))
        assert code == EXIT_OK, code
        paths = {m["path"] for m in manifest["members"].values()}
        assert "files/e2-record.json" in paths, paths
        assert "files/boot-1/serial-abc.log" in paths, paths
        assert "files/boot-1/backend.log" in paths and "files/boot-2/backend.log" in paths, \
            "two boots write backend.log; a bundle that collapses them files one boot's log twice"
        excluded = {e["member"] for e in manifest["excluded"]}
        assert "boot-1/serial-huge.log" in excluded, excluded
        assert "boot-1/serial-binary.log" in excluded, excluded
        assert "boot-1/guest-kernel" not in excluded, "a file no member names is not excluded, it is out of scope"
        assert "boot-1/build.err" in excluded, excluded
        after = manifest["members"].get("qemu-after.txt")
        assert after is not None and after["bytes"] == len(pgrep_status.encode()) * 2, \
            "the aggregate capture carries one explicit exit status for each boot"
        for boot in (1, 2):
            after_boot = manifest["members"].get(f"boot-{boot}/qemu-after.txt")
            assert after_boot is not None, f"boot {boot} has no post-stop process capture"
        assert sum(1 for m in manifest["members"].values() if m["path"] == "files/boot-1/backend.log") == 1
        assert any(a.startswith("boots") or "image_record" in a or "host_facts" in a for a in manifest["absent"]), \
            manifest["absent"]
        assert verify(argparse.Namespace(bundle=str(out), json=False)) == EXIT_OK
        (out / "files" / "extra.txt").write_text("planted", encoding="utf-8")
        try:
            verify(argparse.Namespace(bundle=str(out), json=False))
        except SystemExit as refused:
            assert refused.code == EXIT_REFUSED, refused.code
        else:
            raise AssertionError("an unlisted file in a verified bundle was accepted")
        shutil.rmtree(out)
        (out).mkdir()
        try:
            build(argparse.Namespace(run_dir=str(root / "nowhere"), out=str(out), run_id="1", job_id="2",
                                     commit="x", event="push", url="u"))
        except SystemExit as refused:
            assert refused.code == EXIT_NOT_TESTED, refused.code
        else:
            raise AssertionError("a run directory with no verdict was filed anyway")
    log("self-test OK: filing, binding, tamper refusal and the nothing-to-file exit all behave")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=TOOL, description=__doc__.splitlines()[0])
    mode = parser.add_subparsers(dest="mode", required=True)

    make = mode.add_parser("build", help="pack one run's text evidence and bind it to the run")
    make.add_argument("--run-dir", required=True, help="the job's build/guest directory")
    make.add_argument("--out", required=True, help="the evidence directory to write, fresh")
    make.add_argument("--run-id", required=True)
    make.add_argument("--job-id", required=True)
    make.add_argument("--commit", required=True)
    make.add_argument("--event", required=True)
    make.add_argument("--url", default="", help="the run's URL, for a reader who has the API")

    check = mode.add_parser("verify", help="re-hash a filed bundle against its manifest")
    check.add_argument("--bundle", required=True)
    check.add_argument("--json", action="store_true")

    mode.add_parser("self-test", help="exercise this file's rules without a run")

    args = parser.parse_args(argv)
    if args.mode == "build":
        return build(args)
    if args.mode == "verify":
        return verify(args)
    return self_test()


if __name__ == "__main__":
    sys.exit(main())
