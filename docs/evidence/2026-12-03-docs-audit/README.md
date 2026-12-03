# Campaign 34 documentation claim audit — 2026-12-03

**What this directory is.** Campaign 34 was told to audit *every* tracked Markdown file for stale or unsupported
claims, not a sample of them. The sample question is easy to answer dishonestly — "I read the important ones" — so
this directory holds the instrument instead of a description of it: `audit.py`, its two output tables, and this
README. `docs/TEST_RESULTS.md` §141 is the narrative and the verdicts; the tables are what a reader can re-run.

**The corpus.** `git ls-files -z -- '*.md'` — 108 files at HEAD `7ee418247`, one row each; **109** once this README is
tracked, which is why the two tables beside it do not have the same number of rows and why every count in this
directory carries the head it was measured at. The `-z` matters once and
it matters hard: `docs/original firmware ps5.md` has spaces in its name, and the first version of this script split
`git ls-files` on whitespace and died with `FileNotFoundError: docs/original`. A file that cannot be opened is not a
file with nothing in it, and an audit that quietly skips one is worse than one that did not run.

**One row per file, six kinds of column.** `file`, `lines`, `live-count-tokens`, `anchor-state`, `last-touched`, then
a column per risk pattern with the hit count (a category with zero hits anywhere is dropped from the header, so a row
that ends at `last-touched` carries no signal of any kind). `live-count-tokens` counts sentences asserting a number a
re-run could contradict; `anchor-state` says whether the file names a commit, a date or a section that ties those
numbers to a head. **A live count in an unanchored file is the only combination this audit treats as a defect on its
own** — everywhere else it is a sentence to read, which is what the "read in context" part of the job meant.

**The two tables, and why both are here.**

| File | When | Categories present (hits / files) |
|---|---|---|
| `inventory-at-first-scan.tsv` | walked while the defects were still in the tree | `law` 21/6 · `pct` 44/19 · `promote` 17/6 · `ps5run` 22/13 · `cause` 3/1 · `ghost-tool` 1/1 · `combined-pct` 2/2 |
| `inventory.tsv` | regenerated after the five corrections landed, 109 rows, this README included | the same nine columns, with four more hits in `docs/TEST_RESULTS.md` and one in each of `README.md` and this file — **no totals are printed for this run**, because writing a category's name in a Markdown file is itself a hit for `law`, `ps5run`, `pr55-merge` and `published-release`, so any number quoted here would be wrong by the number of times it was quoted |

`inventory-at-first-scan.tsv` is pinned by hash in §141 (`1c405a6881602b21…`) and never regenerated, which is also why
its totals are the only ones printed above: it was computed from a tree that did not yet contain this README, so no
sentence here can change it. The shipped `inventory.tsv` is deliberately **not** quoted by hash or by column total, because the scanner reads `docs/TEST_RESULTS.md`,
and the section that reports the audit lives inside it: a hash of the table would move every time a sentence in the
report moved, and a report that cannot be quoted without invalidating itself is worth nothing. The reproducibility
claim is the command, not the checksum:

```
python3 docs/evidence/2026-12-03-docs-audit/audit.py --out /tmp/inventory.tsv
```

Run it at this head and the row set matches; the counts that differ from the table above are the ones whose hits are
§141's own sentences — which is also why several of the "hits" in the shipped table read as negations. That is not a
bug to fix by excluding this file: an audit that hides its own report from its own scan is exactly the thing this
project keeps catching itself doing.

**What the scan found (five things, all corrected, none replaced wholesale).** The `E2` grantor misattributed to the
hosted Windows job in `docs/architecture/HOST_PS5_SUBSYSTEM_MAP.md` (the grantor is `tools/real_guest_evidence.py`,
invoked only at `.github/workflows/build.yml:769`, in the `real-guest` job on `ubuntu-24.04`); the `+22`
hosted/local delta described as a "law" with "no exception yet" in two `docs/CHANGELOG.md` bullets that §136 had
already disproved; three sentences in `docs/TEST_RESULTS.md` whose phrasing made the git blob hash of the
`PS5UPDATE.PUP` LFS pointer (`f76e9560542a…`) look like the hash of a payload nobody has — the declared object is
`oid sha256:42ea0e5a…`, 1,423,697,408 bytes, absent; `docs/architecture/PS5_BOOT_DEPENDENCIES.md:56` asserting "a
walk with 65 cases" with no source, now naming the source (`app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs`, 34
`[Fact]` + 31 `[InlineData]`); and `tools/docs_check.py` itself, whose `SKIP_DIRS` did not exclude `.arena`, so the
gate reported `110 Markdown files` by counting this agent's own scratch files as documentation. The generator behind
the boot map, `tools/boot_dependencies.py`, was annotated at the same time as the document, because the document is
that tool's output and a hand edit would have been overwritten by the next `--write`.

**What the audit left alone, on purpose.** §138–§140's verbatim `DOCS OK: 110 Markdown files` quotes — those are the
record of what the gate printed at those heads, and the correction belongs to the tool, not to the history. The 21
remaining `law` hits — dated, attributed accounts of a rule some campaign was following, which is what "law" means
in that register. The two percentages in `README.md` and `docs/ABOUT.md` (23.4% criteria-weighted, 23.3% by
criterion count, printed side by side by `tools/presentation.py` from `docs/roadmap.json`, with `make check`
reporting that the two agree): a roadmap-workflow statistic with its formula printed, not a combined score for the
project. No document turns it into one, and the two measurements stay separate. The `ghost-gate` hits — all of them
sentences recording that `tools/check_suite_total.py` does not exist; `git log -- tools/check_suite_total.py` is
empty, so no gate was ever quietly deleted, it was never written.

**What this audit does not establish.** It is a reading of text. It cannot say a hosted job ran, a suite passed, an
image booted, or a rung was earned: those come from `docs/evidence/ci/`, `docs/evidence/real-guest/` and
`docs/evidence/2026-11-29-app-launch/record.json`, and the audit's only power is to make a document stop claiming
more than that evidence says. A zero in every column of a row is not a clean bill of health either — it means none of
these nine patterns fired, and the pattern set is a list of the mistakes this project has actually made, not a
proof of the absence of mistakes it has not made yet. Ceiling as recorded here and everywhere else in the tree:
`application-builds (E1)`; no genuine PS5 operating system has executed; nothing was published by this campaign (the
pre-existing `pc5-0.1.0` release object, re-queried at this head, still carries 0 assets).
