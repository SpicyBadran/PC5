#!/usr/bin/env python3
"""Run repository Python tests except modules/cases that can touch protected paths.

This is a deliberately named subset, not a replacement claim for full discovery.
Every excluded module or case is printed as NOT RUN. A sparse checkout plus
GIT_NO_LAZY_FETCH is the second guard: an unlisted reader of an excluded blob fails
closed rather than fetching it.
"""
from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
import unittest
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
EXCLUDED_CASES = {
    "test_architecture.py": {
        "RealGraphTests.test_the_shipped_graph_is_valid":
            "roadmap validation requires the protected PS5UPDATE.PUP path to exist",
        "BuildIntegrationTests.test_tool_runs_as_a_program":
            "roadmap command validates an evidence path to protected PS5UPDATE.PUP",
    },
    "test_docs_check.py": {
        "RepositoryTest.test_the_real_tree_passes":
            "real-tree link validation resolves a link to the protected PS5UPDATE.PUP path",
    },
    "test_pc5_app_structure.py": {
        "BootDependencyMapTests.test_the_document_is_the_tools_own_output":
            "boot-dependency generator requires the protected PS5UPDATE.PUP path to exist",
        "BootDependencyMapTests.test_every_cited_evidence_path_exists":
            "boot-dependency map includes the protected PS5UPDATE.PUP path",
    },
    "test_roadmap_dependencies.py": {
        "DependencyOrderTests.test_the_graph_is_still_acyclic_and_valid":
            "roadmap validation requires the protected PS5UPDATE.PUP path to exist",
    },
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


def _flatten(suite: unittest.TestSuite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _flatten(test)
        else:
            yield test


def _run_module_cases(root: Path, name: str, *, quiet: bool) -> subprocess.CompletedProcess[str]:
    excluded = EXCLUDED_CASES.get(name, {})
    if not excluded:
        command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", name]
        if quiet:
            command.append("-q")
        return subprocess.run(command, cwd=root, env=os.environ.copy(), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)

    # Load this one module in a child process, remove only the explicitly restricted
    # test methods, and run all other cases unchanged through unittest.
    worker = r'''
import importlib, pathlib, sys, unittest
root = pathlib.Path(sys.argv[1]).resolve()
name = sys.argv[2]
quiet = sys.argv[3] == "1"
excluded = set(sys.argv[4:])
sys.path.insert(0, str(root))
module = importlib.import_module("tests." + name[:-3])
suite = unittest.defaultTestLoader.loadTestsFromModule(module)
all_cases = list(__import__("tools.safe_test_runner", fromlist=["_flatten"])._flatten(suite))
selected = []
for case in all_cases:
    suffix = case.id().split(".", 2)[-1]
    if suffix in excluded:
        print("NOT RUN — tests/" + name + "::" + suffix + " (protected-input policy)")
    else:
        selected.append(case)
result = unittest.TextTestRunner(verbosity=1 if quiet else 2).run(unittest.TestSuite(selected))
sys.exit(0 if result.wasSuccessful() else 1)
'''
    command = [sys.executable, "-c", worker, str(root), name, "1" if quiet else "0", *excluded]
    return subprocess.run(command, cwd=root, env=os.environ.copy(), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)


def run(root: Path, *, quiet: bool = False, selected_modules: list[str] | None = None) -> int:
    safe, found = modules(root)
    if selected_modules is None:
        selected = safe
    else:
        unknown = sorted(set(selected_modules) - set(found))
        restricted = sorted(set(selected_modules) & set(EXCLUDED))
        if unknown or restricted:
            raise ValueError(f"unknown modules={unknown}; restricted modules cannot be selected={restricted}")
        selected = sorted(set(selected_modules))
    print("SAFE SUBSET ONLY — this is not a full-suite result.", flush=True)
    print("Protected-input test exclusions (not run):", flush=True)
    for name in sorted(EXCLUDED):
        print(f"  NOT RUN — tests/{name}: {EXCLUDED[name]}", flush=True)
    for module, cases in sorted(EXCLUDED_CASES.items()):
        for case, reason in sorted(cases.items()):
            print(f"  NOT RUN — tests/{module}::{case}: {reason}", flush=True)
    print(f"Safe Python modules selected: {len(selected)} of {len(found)}", flush=True)

    environment = os.environ.copy()
    environment["GIT_LFS_SKIP_SMUDGE"] = "1"
    environment["GIT_NO_LAZY_FETCH"] = "1"
    os.environ.update({"GIT_LFS_SKIP_SMUDGE": "1", "GIT_NO_LAZY_FETCH": "1"})
    failed = []
    for name in selected:
        result = _run_module_cases(root, name, quiet=quiet)
        lines = [line for line in result.stdout.splitlines()
                 if line.startswith(("Ran ", "OK", "FAILED", "NOT RUN —"))]
        if result.returncode:
            failed.append(name)
            print(f"FAIL tests/{name} (exit {result.returncode})", flush=True)
            print(result.stdout, flush=True)
        else:
            summary = " | ".join(lines[-4:]) or "exit 0"
            print(f"RESULT tests/{name}: exit 0; {summary}", flush=True)
    if failed:
        print("SAFE PYTHON SUBSET FAILED: " + ", ".join(failed), file=sys.stderr, flush=True)
        return 1
    print(f"SAFE PYTHON SUBSET EXITED 0: {len(selected)} modules launched; "
          f"{len(EXCLUDED)} restricted modules and {sum(map(len, EXCLUDED_CASES.values()))} restricted cases NOT RUN; "
          "this is not a full-suite result", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository checkout to test")
    parser.add_argument("--quiet", action="store_true", help="run each module with unittest -q")
    parser.add_argument("--modules", nargs="+", help="run only these safe test module filenames")
    args = parser.parse_args(argv)
    return run(args.root.resolve(), quiet=args.quiet, selected_modules=args.modules)


if __name__ == "__main__":
    raise SystemExit(main())
