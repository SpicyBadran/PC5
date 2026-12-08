# Campaign 33 closeout: the fourteen-file battery and the fifteen-by-eleven invariant review

*Measured at `70ebeeb3d` and its filing `ca7abea`, re-measured at the head the Campaign 33 page landed on, and
re-measured a third time for the Campaign 34 closeout (see the addendum): counts below are from that pass, and
the mutation column carries the exact red-counts re-run against the current code. Case counts come
from `unittest.TestLoader().loadTestsFromName(<module>).countTestCases()` and from `grep -c "^\\s\\+def test_"`, both
run against this tree; they are not carried over from any earlier section. Two kinds of evidence are kept apart
throughout: **source-level** (a file imports the shared parser, a refusal exists) and **runtime** (a test ran, a
mutation reddened a named case, a record was filed from the API).*

## 1. The regression battery, fourteen files

Step 4's scope, recovered from the campaign's own wording — "El Torito shared parsing, ISO verify/manifest, PUP
pointer grammar + consumers, CI reporting/tally parsing, evidence records, bundle filing/verification, workflow
concurrency/permissions, host/app evidence" — and mapped onto the files that own those responsibilities. The fifteenth
file of step 5's review scope, `tools/presentation.py`, appears in section 2 only: it is a generator, and §132–§137
have repeatedly been caught out by editing what it generates without regenerating it, which is a currency failure, not
a regression in its own logic.

| # | file | production responsibility | callers | tests that exercise it | failure modes covered | mutations | result, and the limitation that remains |
|---|---|---|---|---|---|---|---|
| 1 | `tools/eltorito.py` | the single boot-catalog walk both the verifier and the manifest read | `tools/verify_iso.py:514`, `tools/iso_manifest.py` | `test_eltorito` (16) | malformed catalog, absent entries, contradictory sector counts | §130's duplication removal was adjudicated by test, not re-mutated this pass | satisfied at source and test level; **not re-mutated here**, so I8 for this file rests on §130's battery |
| 2 | `tools/verify_iso.py` | independent ISO verification, exit-coded refusals | the guest image path, `make check` legs | `test_eltorito` (16), `test_hybrid` (37), `test_release_esp` (21), `test_uefi` (41) | truncated input, bad catalog, mismatched manifest | same as row 1 | satisfied; its tally-facing behaviour is not this file's concern |
| 3 | `tools/iso_manifest.py` | the manifest a built ISO is checked against | `tools/guest_image.py`, release checks | `test_iso_manifest` (26), `test_scratch_isolation` (59 collected; `grep -c "^\s\+def test_"` answers 68, the extra 9 being fixture bodies built inside `CleanupLifecycleTest` factories and therefore not collected) | missing/duplicated entries, stale manifest, scratch escape | none this pass | satisfied at test level; runtime evidence for the manifest/verifier agreement is the hosted guest run, not a local case |
| 4 | `tools/pup_format.py` | the Git LFS pointer grammar, and the only `LFS_POINTER_RE` in the repository | `tools/pup_identity.py`, `PC5.Core` mirror in tests | `test_pup_format` (60) | pointer vs payload confusion, size mismatch, malformed OID | §132's duplication audit resolved the second copy | satisfied; the 135-byte pointer is a fact about this repository, never about a payload |
| 5 | `tools/pup_identity.py` | identity of a PUP from its pointer fields | `tools/mkpup.py`, release notes | `test_pup_format` (60, re-measured) covers it by name | absent identity, contradictory digest | none this pass | **unestablished at mutation level**: no decision branch here was red-re-tested |
| 6 | `tools/firmware.py` | what may and may not be said about firmware intake | release metadata, docs gates | `test_pup_format` (60), `test_uefi` (41) | refusal to fetch, refusal to decrypt | none this pass | satisfied as a *refusal* module; nothing here retrieves firmware, so no runtime claim is possible |
| 7 | `tools/ci_report.py` | the published one-line verdict, `suite_verdict()` | `tools/progress_record.py`, the workflow summary step | `test_ci_report` (41) | count with no verdict, joined form, annotation absent | §132 N-series | satisfied; the pair test is behavioural (round-trip), not a text match |
| 8 | `tools/ci_triage.py` | mapping failed paths to the gate vocabulary | `tools/ci_report.py`, `make check` reporting | `test_ci_triage` (16), `test_ci_report` (41) | empty changed-set, unknown path, contradictory conclusions | §132 N-series | satisfied |
| 9 | `tools/host_tally.py` | the one tally parser; `published_pair()` undoes the published join | `tools/ci_report.py`, `tools/validation.py`, `tools/progress_record.py`, `tools/buildmeta.py` | `test_host_tally` (16) | a count with no status line, caveat lines, the joined form | **R3** this pass: stop undoing the join → `TallyPairTests::test_the_published_form_round_trips_into_the_pair` red | satisfied; the first attempt at R3 was a whitespace-only no-op and is recorded as such in §138 |
| 10 | `tools/progress_record.py` | filing hosted runs, and `push_head()`'s rejection recovery | the maintenance workflow, `tools/evidence_bundle.py` callers | `test_completion` (149), `test_evidence_bundle` (21), `test_tools` (30), `test_validation` (16); `FilingPushRetryTests` 12, `RecordToolTests` 15 | zero-job cancellations, unfinished runs, `action_required`, a mid-flight stamp, a rewritten branch | **M18** (completion invented from `updated_at`); **R4a** `--force` -> 7 of 12 red; **R4b** `--force-with-lease` -> 1 of 12 red; **R4c** ancestor guard disabled -> 3 of 12 red; **M-G** cancelled counted as failed -> 1 of 15 (`test_a_runner_ceiling_is_not_recorded_as_a_failing_step`) | satisfied. Campaign 33 recorded **R4** (`--force-with-lease` added) as a survivor, and that is what it measured: `test_a_tip_that_dropped_our_base_is_not_a_race_to_rebase_over` (:1919) already rewrote the branch *without* fetching, so a stale-lease mutant failed the push for the same reason clean code does and nothing distinguished them. See §138 for why the gap was real. It is closed at §139/§140: R4b now reddens exactly the fetched-rewrite fixture, and the guard itself is reddened three ways when disabled (R4c). |
| 11 | `tools/completion.py` | the dashboard rows, the newest-tallied rule, `_when()` | `tools/presentation.py`, `make presentation` | `test_completion` (149) | untallied later records, plural later runs, null completions, reversed stamps | **M19**, **M20** this pass (both caught by the symmetry case), plus §134's N14–N17; **not re-run at Campaign 34**, so their cells rest on §134's measurement | satisfied |
| 12 | `tools/evidence_bundle.py` | bundle collection, publication and verification, the census rule | the filing job in `build.yml`, `tests/test_evidence_bundle.py` | `test_evidence_bundle` (21) | coordinated deletion, a member outside the census, pre-rule manifests, empty witnesses | **R1** (`KEEP_IF_EMPTY` ignored → 2 cases red) and **R2** (undeclared-member sweep removed → `test_a_member_no_census_entry_asked_for_is_refused` red), on top of §133's P1–P7; both re-run at the Campaign 34 closeout with the same red-counts | satisfied |
| 13 | `tools/app_evidence.py` | what the application's own runs prove and refuse to claim | `windows-app.yml` steps, `test_pc5_app_structure` | `test_app_evidence` (49), `test_ci_annotations` (36), `test_pc5_app_structure` (148) | missing annotations, over-claimed steps, the 40-minute ceiling shape | none this pass | satisfied at test level; **the app-guest job has produced no evidence at five consecutive heads** (`3d52b44b2`, `70ebeeb3d`, `a06e6623d`, `49ef2f3a6`, `b6b8331c3`), each cancelled at the job's 40-minute ceiling with `Provision QEMU` holding 39m43s-39m48s of it; the last green run is `46836792434` at `bbf333bc9`. A runtime gap no local test can close, and no workflow edit was made on an unverifiable guess about its cause |
| 14 | `tools/validation.py` | gate records: `summarise()`, `counts()`, the gate vocabulary | `make check` legs, `tools/buildmeta.py` | `test_validation` (16) | a red gate's count line, a key set other than `{passed,total,skipped}` | §132's N-series | satisfied; its remaining regexes are its own vocabulary, not a second tally parser |

## 2. Fifteen files against eleven invariants

The eleven invariants are **restated here**, each with the section that established it, because the campaign brief's
verbatim list lives in the brief and not in the repository: inventing a softer list would be the exact failure mode the
brief forbids. Statuses: **S** satisfied with the cited evidence, **V** violated, **U** unestablished by anything in
this tree. Where a cell is S on source evidence only, the footnote says so; a static text match never earns a runtime
claim.

| file | I1 one parser | I2 gap not success | I3 job ≠ workflow | I4 append-only | I5 no cross-SHA inference | I6 count beside its measurement | I7 behaviour not text | I8 mutation or proof | I9 refusal names its input | I10 ceiling intact | I11 nothing cited that is absent |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `eltorito.py` | S shared by 2 readers | S | U | S | S | S | S | U (§130's battery not re-run) | S | S | S |
| `verify_iso.py` | S | S | U | S | S | S | S | U | S | S | S |
| `iso_manifest.py` | S | S | U | S | S | S | S | U | S | S | S |
| `pup_format.py` | S one `LFS_POINTER_RE` | S | U | S | S | S | S | U | S | S pointer never payload | S |
| `pup_identity.py` | S | S | U | S | S | S | S | **U** | S | S | S |
| `firmware.py` | S | S | U | S | S | S | S | **U** | S refusal is its function | S | S |
| `ci_report.py` | S via `host_tally` | S | S | S | S | S | S round-trip test | S §132 N-series | S | S | S |
| `ci_triage.py` | S | S | S | S | S | S | S | S | S | S | S |
| `host_tally.py` | S five readers, one parser | S | U | S | S | S | S | S R3 (re-run: 1 red of 16) | S | S | S |
| `progress_record.py` | S | S files `in_progress`, `jobs: []`, `action_required` (two records at `2840e6f3f`) | S refuses to call a run green; a cancelled guest job is not its run's verdict | S kept a stale record instead of overwriting; 8 rows appended at three heads with no edit to a predecessor | S | S | S refused to re-file over the mid-flight record | S M18, R4a, R4b, R4c | S | S | S |
| `completion.py` | S | S `_has_tally` gate, exercised by the null-tally cancelled records at `49ef2f3a6` and `b6b8331c3` | S | S | S newest *tallied* record, named others | S | S | S M19, M20 (§134, not re-run) | S "carrying no suite tally" | S | S |
| `evidence_bundle.py` | S | S census `absent` | U | S | S | S | S | S P1–P7, R1 (2 red), R2 (1 red) | S three refusals | S | S |
| `app_evidence.py` | S | S the five cancellations are filed with a null tally, never a zero | S the cancelled guest job is reported as cancelled | S | S | S | S | **U** no mutation of this file has been run in either campaign | S | S | S |
| `validation.py` | S own vocabulary only | S | U | S | S | S | S | S §132 | S | S | S |
| `presentation.py` | S | S refuses a stale block | U | S | S | S generated, never hand-typed | S | **U** | S | S | S |

**The non-S cells, in one list.** Four files have no mutation evidence of their own (`pup_identity.py`,
`firmware.py`, `app_evidence.py`, `presentation.py` — the last two are covered by other files' batteries rather than
their own), and rows 1–3 and 6 of section 1 have I8 as **U** for the same reason: §130 and §133 established their
behaviour, and this pass did not re-mutate them. Six rows show I3 as **U** because those modules report on a workflow
rather than being one, so the invariant does not reach them — recorded as unestablished rather than "not applicable",
since the distinction is exactly what the brief asks to keep. And one genuine weakness surfaced rather than being
hidden: **R4**, adding `--force-with-lease` to `push_head`'s argv, was **not caught** by any `push_head` fixture. The
property "this tool never force-pushes" is therefore held by the absence of the flag and by §132's
`tip_carries_filing()` byte comparison, not by a test that would notice the flag's presence. Closing it needs a
scenario where a rebase cannot rescue the push — an `origin` whose tip does not contain the filing commit's parent,
so the only way the mutant can succeed is by overwriting history — and §138 states the blocker: the tool's guard on
that path is `remote_branch_state()` plus the `base` comparison, and which of them fires first (refusal versus a
legitimate fast-forward after the rebase) was not established from the fixtures in the time this pass had. A test
written without knowing that would assert whichever behaviour the author happened to observe, which is how a green
suite comes to certify the wrong law.

---

## Addendum — measured at Campaign 34 §139 (`49ef2f3a6`), not a restatement of the pass above

Everything above records what Campaign 33 measured, and it stays as measured. Two things it left open are now closed,
and they are written here because this file is the one a reader consults for the battery's status.

**R4 is closed, and the question this file left unanswered has a code answer.** On a rewritten `origin`, the guard that
fires is the `base` comparison inside `push_head()` — `remote_branch_state()` never sees the rewrite at all, since its
only job is `present` / `absent` / `unreadable` for `refs/heads/<branch>` and a rewritten branch is `present`. The
sequence, read from `tools/progress_record.py`: an unflagged push is attempted, git rejects it `non-fast-forward`,
`REJECTION` (`:56`) matches, the branch is fetched, and only then `_descends(base, origin/<branch>)` refuses with
`origin/<branch> does not contain <sha>, the commit this filing was made on top of … Nothing was pushed` — so a rewrite
is refused *before* any rebase is attempted, and there is no race between "refusal" and "a legitimate fast-forward
after the rebase" to adjudicate. That is why the pair of fixtures is written the way it is: `test_a_rewritten_origin_is
_refused_and_its_history_is_left_alone` catches `--force` (the push succeeds, so the guard is never reached and
origin's `main` answers with the tool's history instead of the human's), and
`test_a_rewritten_origin_is_refused_even_when_a_lease_would_have_performed` fetches first so the remote-tracking ref
matches the remote exactly — the one condition `--force-with-lease` is built to satisfy, and the reason the mutation
survived the fixtures this file was written about. Both assert on the repository, not on the message.

**Row 10's counts, re-measured:** `test_completion` is 149 cases and `FilingPushRetryTests` is 12, up from 147 and 10
by exactly the two fixtures above. The local suite at that head is `Ran 1891 tests … OK (skipped=141)`. One wording
correction belongs here, because this file is read as the battery's status: the rewrite scenario was *not* new at
§139. `test_a_tip_that_dropped_our_base_is_not_a_race_to_rebase_over` (`tests/test_completion.py:1919`) had already
force-pushed an orphan over `origin`, asserted the `does not contain` refusal and asserted `origin_log(1)` unchanged.
What §139 added is the merge-base assertion that the filing commit is not an ancestor of the tip, a second route in
through `commit_update`'s own staging rather than a hand-staged commit, and above all the fetched variant. The
measured difference between the three is the finding: the older fixture reddens under `--force` and is **indifferent**
to `--force-with-lease`, which is the whole of why R4 survived it, while the fetched fixture reddens under
`--force-with-lease` and only under it.

**The battery, re-run against the current code at the Campaign 34 closeout (`7ee418247`).** Seven mutants, each applied
to a copy of the live file, each restored from `/tmp` and hash-verified with `md5sum -c` before the next one began;
`FilingPushRetryTests` / `test_evidence_bundle` / `test_host_tally` re-collected clean afterwards (`Ran 49 … OK`).

| mutant | where | red | which cases |
|---|---|---|---|
| **R4a** push gains `--force` | `push_head()` `tools/progress_record.py:529` | **7 of 12** | the two §139 fixtures, the §133 rewrite case, and the four race / already-upstream cases that a force-push silently satisfies |
| **R4b** push gains `--force-with-lease` | same line | **1 of 12** | `test_a_rewritten_origin_is_refused_even_when_a_lease_would_have_performed`, and nothing else |
| **R4c** `_descends` guard disabled | the `if base and not _descends(…)` after the fetch | **3 of 12** | both §139 fixtures plus `test_a_tip_that_dropped_our_base_is_not_a_race_to_rebase_over` |
| **R1** `KEEP_IF_EMPTY` ignored | `tools/evidence_bundle.py:151` | **2 of 21** | `test_an_empty_witness_is_filed_and_an_empty_noise_is_excluded`, `test_the_tools_self_test_passes` |
| **R2** undeclared-member sweep removed | `tools/evidence_bundle.py:329` | **1 of 21** | `test_a_member_no_census_entry_asked_for_is_refused` |
| **R3** published join left un-undone | `tools/host_tally.py` `published_pair()` | **1 of 16** | `TallyPairTests::test_the_published_form_round_trips_into_the_pair` |
| **M-G** `cancelled` counted into `steps_failed` | `tools/progress_record.py:314` | **1 of 15** | `test_a_runner_ceiling_is_not_recorded_as_a_failing_step`, on its assertion line `1 != 0 : a job killed by the runner's ceiling has no failing step` |

R4b's single red is the property the whole exercise was for: a mutant that only *one* case can see is a mutant that
only *one* case was written to see, and that case is a real push against a real bare origin, not a text match. R4c is
recorded because it separates the two guards the earlier prose conflated — disabling the ancestor check reddens three
cases while the tool still has no force flag anywhere, so those three are not "grep for the flag" tests. **M19**, **M20**
(`completion.py`) and §133's P1–P7 were *not* re-run at this closeout, and their cells say so; the counts quoted in
the tables above are from `countTestCases()` on this tree, with `test_scratch_isolation` now written as 59 collected
against 68 `def test_`, the nine extra being fixture bodies built inside `CleanupLifecycleTest` factories.

**What the filing between the two commits did to the counts.** This addendum is rebased onto `29e7a46b9`, the bundle
commit that `49ef2f3a6`'s push run (`47032698666`) filed after §139 was written, so the live inventory at this head is
70 `docs/evidence/real-guest/` directories, 6 of them carrying a census of 22 candidates each (`ea9fd745a`,
`e3357dd9d`, `3d52b44b2`, `70ebeeb3d`, `a06e6623d`, `49ef2f3a6`), and `verify` exits 0 on the newest with
`e2_earned=True (11/11 criteria met)`. §139's 69 and 5 are that section's own head, `49ef2f3a6`, and are not stale —
they are the count as of the commit the section was filed at, which is the only anchoring that keeps such a sentence
checkable.

**Re-counted once more at `7ee418247`, for the record.** 71 directories, 7 with a census of 22 candidates each — the seventh
being `b6b8331c3`, which `2840e6f3f` filed from that head's own push run (`47033689382`, the `real-guest` job's
`File the guest evidence bundle in the repository`). Nothing was reordered and no older census changed: a head with a
`real-guest` verdict that concludes without the filing job ever running leaves no directory behind, which is why
`7ee418247` itself is not counted. `python3 tools/evidence_bundle.py verify --bundle
docs/evidence/real-guest/b6b8331c3` exits 0 with `e2_earned=True (11/11 criteria met)`.

## Campaign 35 follow-up — I8 evidence for two historical U cells

The matrix above preserves the Campaign 33/34 measurements. In particular, at its Campaign 34 remeasurement head
`7ee418247`, I8 was `U` for `tools/app_evidence.py` and `tools/pup_identity.py`: neither file had yet been mutation-
tested in that pass. That historical status is not rewritten as though the later tests had already happened.

`docs/TEST_RESULTS.md` §144.2 subsequently records eight reversible, single-branch mutations: three against
`tools/app_evidence.py` and five against `tools/pup_identity.py`. Each named test went red once; the edit was restored
and the original file's SHA-256 checked after each mutation. The recorded final clean suites were 49 app-evidence tests
and 60 PUP-format tests. This continuation reran those suites separately at `2f2749c` with the same 49/60 results and
confirmed that both production files and both test files are unchanged between `7ee418247` and `2f2749c`.

| file | Historical I8 at `7ee418247` | Follow-up evidence | Current qualified I8 verdict |
|---|---|---|---|
| `tools/app_evidence.py` | U — no mutation evidence in that pass | APP-ZERO-PASS, APP-MARKER and APP-WINDOW; §144.2 names the exact tests, one failure each, the three mutant hashes and the restored-file hash | **S for those three named branches only**; not a full-file mutation score |
| `tools/pup_identity.py` | U — no mutation evidence in that pass | PUP-INDEX-IDENTITY, PUP-LOCAL-PAYLOAD, PUP-SIZE-ATTESTATION, PUP-HISTORY-THRESHOLD and PUP-STORE-OBJECT; §144.2 names the exact tests, one failure each, the five mutant hashes and the restored-file hash | **S for those five named branches only**; not a full-file mutation score |

This follow-up changes no other cell. The four paths' unchanged content closes the version-scope question: the later
mutations apply to the same clean production/test revisions that the matrix had evaluated. The U cells in the earlier
table remain correct as historical snapshots; this addendum does not imply that the other I8 `U` cells were tested,
nor that a local Python mutation run is a Windows runtime or guest result. The experiment itself is documented at
§144.2; its temporary mutant edits were not committed as source changes.
