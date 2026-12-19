#!/usr/bin/env python3
"""Run repository Python tests except modules that can read protected artifact paths.

This is a deliberately named subset, not a replacement claim for full discovery.
Every excluded module is printed as NOT RUN. A sparse checkout plus GIT_NO_LAZY_FETCH
is the second guard: an unlisted test that reaches an excluded blob fails closed.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDED = {
    "test_completion.py": "exercises presentation completion gates and progress automation that can render protected-input blocks",
    "test_presentation.py": "generates/checks the PUP presentation block from the protected pointer",
    "test_product_identity.py": "opens the protected PS5UPDATE.PUP path in package identity tests",
    "test_project_independence.py": "reads bytes of every tracked file, including protected blobs",
    "test_pup_format.py": "inspects and hashes the protected PS5UPDATE.PUP input",
    "test_release_esp.py": "creates a full repository scratch clone that can materialise protected blobs",
}


def modules(root: Path) -> tuple[list[str], list[str]]:
    test_dir = root / "tests"
    if not test_dir.is_dir():
        raise FileNotFoundError(f"tests directory is missing: {test_dir}")
    found = sorted(path.name for path in test_dir.glob("test_*.py") if path.is_file())
    missing = sorted(set(EXCLUDED) - set(found))
    if missing:
        raise RuntimeError("expected restricted test module(s) missing: " + ", ".join(missing))
    return [name for name in found if name not in EXCLUDED], found


def run(root: Path, *, quiet: bool = False) -> int:
    safe, found = modules(root)
    print("SAFE SUBSET ONLY — this is not a full-suite result.", flush=True)
    print("Protected-input test exclusions (not run):", flush=True)
    for name in sorted(EXCLUDED):
        print(f"  NOT RUN — tests/{name}: {EXCLUDED[name]}", flush=True)
    print(f"Safe Python modules selected: {len(safe)} of {len(found)}", flush=True)

    environment = os.environ.copy()
    environment["GIT_LFS_SKIP_SMUDGE"] = "1"
    environment["GIT_NO_LAZY_FETCH"] = "1"
    failed = []
    for name in safe:
        command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", name]
        if quiet:
            command.append("-q")
        result = subprocess.run(command, cwd=root, env=environment, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        lines = [line for line in result.stdout.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
        if result.returncode:
            failed.append(name)
            print(f"FAIL tests/{name} (exit {result.returncode})", flush=True)
            print(result.stdout, flush=True)
        else:
            summary = " | ".join(lines[-2:]) or "passed"
            print(f"RESULT tests/{name}: exit 0; {summary}", flush=True)
    if failed:
        print("SAFE PYTHON TESTS FAILED: " + ", ".join(failed), file=sys.stderr, flush=True)
        return 1
    print(f"SAFE PYTHON SUBSET EXITED 0: {len(safe)} modules launched; {len(EXCLUDED)} restricted modules NOT RUN; this is not a full-suite result", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository checkout to test")
    parser.add_argument("--quiet", action="store_true", help="run each module with unittest -q")
    args = parser.parse_args(argv)
    return run(args.root.resolve(), quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
