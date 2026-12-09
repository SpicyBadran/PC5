#!/usr/bin/env python3
"""The Campaign 34 documentation claim audit, as it was actually run.

One row per tracked Markdown file — `git ls-files -z -- '*.md'`, so a filename with a space in it
(`docs/original firmware ps5.md`) is a row and not two paths — and one column per thing the audit looked for:

* `lines` — the file's line count;
* `live-count-tokens` — how many sentences in it assert a number that a re-run could contradict (`Ran NNNN`,
  `NNNN tests|records|entries|directories|candidates|cases`, `skipped=N`, `NNNN host tests`);
* `anchor-state` — `anchored` when the file names at least one commit-shaped hash, date or section pointer that
  ties those numbers to a head, `UNANCHORED` when it does not. A live count in an unanchored file is the only
  combination this audit treats as a defect on its own; elsewhere it is a sentence to read;
* `last-touched` — the committer date of the last commit to touch the file, from `git log`;
* then one column per risk pattern, with the hit count, and zero-count columns omitted.

The categories are the ones the campaign had been burned on: a law stated as a law (`law`), a percentage that
would be a combined project score (`pct`), a rung promoted (`promote`), a claim that a PS5 ran (`ps5run`), a
cause asserted for the Windows provisioning delay from logs nobody can open (`cause`), the gate that was cited
but never written (`ghost-gate`), a merge that did not happen (`pr55-merge`), a release that was never published
(`published-release`), and a file count that no longer matches the index (`file-count`).

It reports, it does not judge. Every hit listed here was read in context before anything was changed, which is
why the pattern set is deliberately noisy: the point is that nothing hides, not that a hit is a finding. A hit
count of zero for every category in a file is also a result — it is what lets the section say what was checked
and found absent.

Usage: `python3 docs/evidence/2026-12-03-docs-audit/audit.py [--out FILE]`. Without `--out` it prints the
table. The two TSVs beside this file are the same command run twice: once before the corrections (named
`inventory-at-first-scan.tsv`) and once after (`inventory.tsv`).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

LIVE = re.compile(r"(Ran \d{3,4}|\b\d{2,4} (tests|records|entries|directories|candidates|cases)\b|"
                  r"\bskipped=\d+\b|\b\d{3,4}\s?host tests\b)")
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b|\b§\s?\d+\b|\bat `?\d{9}\b")

PATS = {
    "law": re.compile(r"\blaw\b", re.I),
    "pct": re.compile(r"\b\d{1,3}(\.\d+)?\s?%"),
    "promote": re.compile(r"\b(E[2-6])\b[^.\n]{0,70}\b(earned|achieved|reached|promoted|cleared)\b", re.I),
    "ps5run": re.compile(r"\b(PS5|PlayStation 5)[^.\n]{0,60}\b(boots|executes|ran|is running)\b", re.I),
    "cause": re.compile(r"(because|due to|caused by)\b[^.\n]{0,120}\b(choco|Chocolatey|feed|mirror|download|"
                        r"quota|congest)", re.I),
    "ghost-gate": re.compile(r"check_suite_total"),
    "pr55-merge": re.compile(r"PR #55\b[^.\n]{0,40}\b(merged|was merged|has merged)", re.I),
    "published-release": re.compile(r"\b(published|released|shipped)\b[^.\n]{0,40}\brelease\b", re.I),
    "file-count": re.compile(r"\b110 Markdown files\b"),
}


def tracked_markdown() -> list[str]:
    """Every tracked `*.md`, NUL-separated so a space in a name cannot split it into two paths."""
    out = subprocess.run(["git", "ls-files", "-z", "--", "*.md"], cwd=ROOT, check=True,
                         capture_output=True).stdout.decode("utf-8")
    return sorted(p for p in out.split("\0") if p)


def last_touched(rel: str) -> str:
    iso = subprocess.run(["git", "log", "-1", "--format=%ad", "--date=short", "--", rel], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.strip()
    return iso or "uncommitted"


def scan(rel: str) -> dict:
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    hits = {k: len(rx.findall(text)) for k, rx in PATS.items()}
    return {
        "file": rel,
        "lines": text.count("\n") + 1,
        "live": len(LIVE.findall(text)),
        "anchored": bool(SHA.search(text) or DATE.search(text)),
        "touched": last_touched(rel),
        "hits": hits,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="write a TSV here instead of printing the table")
    args = ap.parse_args(argv)

    rows = [scan(f) for f in tracked_markdown()]
    names = [k for k in PATS if any(r["hits"][k] for r in rows)]
    flagged = [r for r in rows if (r["live"] and not r["anchored"]) or any(r["hits"].values())]

    if args.out:
        head = subprocess.run(["git", "rev-parse", "--short=9", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
        lines = [
            f"# Campaign 34 claim audit inventory - one row per tracked Markdown file, 2026-12-03, HEAD {head}.",
            "# Generated by audit.py in this directory; the categories and what was made of them are read in",
            "# docs/TEST_RESULTS.md section 141. A category with zero hits anywhere is omitted, so a file with no",
            "# columns after `last-touched` carries no signal of any kind. This file is generated output: it is not",
            "# edited by hand, and a re-run at a different HEAD will produce a different row set.",
            "# file\tlines\tlive-count-tokens\tanchor-state\tlast-touched-by-git\t" + "\t".join(names),
        ]
        for r in rows:
            cols = [r["file"], str(r["lines"]), str(r["live"]),
                    "anchored" if r["anchored"] else "UNANCHORED", r["touched"]]
            cols += [f"{k}={r['hits'][k]}" for k in names if r["hits"][k]]
            lines.append("\t".join(cols))
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
        sys.stderr.write(f"audit: wrote {len(rows)} rows to {args.out}\n")

    unanchored = sum(1 for r in rows if r["live"] and not r["anchored"])
    print(f"files tracked: {len(rows)} | with any risk signal or live count: {len(flagged)} | "
          f"live-count-and-unanchored: {unanchored} | categories present: {', '.join(names)}")
    for r in flagged:
        if r["live"] and not r["anchored"]:
            print(f"  LIVE-COUNT, UNANCHORED: {r['file']} ({r['live']} tokens)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
