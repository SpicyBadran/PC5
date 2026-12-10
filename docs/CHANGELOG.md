# Changelog

What PC5 has actually done, newest first. Entries record delivered changes with their commit
or run; they do not record intentions. The generated progress figures live in the README and
`docs/ABOUT.md`, not here.

## Unreleased — Campaign 40, continuing recovered Campaign 38/39 work

The historical entries below include work from PR #55, which fresh GitHub queries report as merged at
`147158746171b20e5c8714e514b0c12cbf5aa314`; no open PR currently exists for this head despite the
session note saying `pr_open`. Campaign 40 preserves the recovered Campaign 38/39 changes, tightens
malformed guest-CPUID event counting, and revalidates the local suite. The Windows harness, host-only
CPUID inventory, and generic-QEMU profile changes remain uncommitted and have no exact-current-SHA
Windows PowerShell, C# build, xUnit, or artifact inspection result. `M23`/`M24` status is unchanged;
genuine Sony PS5 OS execution remains not demonstrated.

Every bullet in this section carries a `§` number, and that is the only locator it has: the paragraph that
used to introduce these entries by position — "the newest `### Added`", "the two bullets below the newest one",
"six bullets now sit above those" — was found rotted on 2026-12-01 while fixing something else, and is gone.
It had rotted twice over. Three `### Added` entries (`The CPU row became a measurement`,
`The boot catalog's last-section indicator`, `PupContainer.VerifyIntegrity has a caller`) and one `### Changed`
entry (`The runs between two campaigns are now in the record`) were filed above the items it enumerated, and the
enumerated items — the container reader in both languages, the readiness matrix whose `ready_to_boot` has no
derivation, the store measurement that separates an echo from a record, the roadmap rows whose blockers were
re-measured, the app probe that could not see its own input, the inverted `final` byte in a manifest writer — were
written by a cycle with no hosted run and no compiler, which is *itself* the fact those sentences carried. They are
true when read as `§111` and `§114` claims about specific bullets, and unreadable as arithmetic about a list
that grows at the top. Nothing in this file will locate a bullet by position again: the gate that checks the file's
structure is `LaunchEvidenceTests.test_the_changelog_is_a_list_of_bullets_under_one_heading_each`, and the finding
is `§116`.

The hosted runs that answered three of these entries are named inside them — `841b7d4` for the fixture that
`8b6cb62` could not build and `56e6f38` lost an assertion in, the 31m51s second reading of the job budget against
24m48s at `768ec8895`, and the El Torito reader that agreed with its own fixture instead of with the format. An
entry that no run answered says so instead of being silent, which is why no commit id is quoted for the compilerless
ones: the commit that files them is the first thing they describe.

### Added
- **A bounded, synthetic-tested Windows artifact verifier** (§145.20). `tools/windows/PC5-Windows-Acceptance.ps1` caps recursive entry/file/byte counts and metadata sizes, rejects reparse points, unsafe Windows paths, case-insensitive duplicates in the manifest or actual file tree, unlisted files, and non-object provenance roots; checks full source SHA/run ID/attempt provenance; and re-verifies the bundle before launch. `tests/windows/Test-PC5-Windows-Acceptance.ps1` exercises read-only success and refusal paths using synthetic bytes that are never executed; the workflow runs it against the staged harness before upload. Local Python/static gates pass, but neither Windows PowerShell parsing nor the synthetic PowerShell suite has run here.
- **A bounded host-only CPUID inventory, not a guest CPU model** (§145.20). `HostCpuInventory` reads only x86/x64 leaves advertised by the basic/extended roots, reports raw host registers separately from JIT-enabled ISA classes, and carries an explicit no-guest/no-compatibility ceiling. `cpu-features` remains unknown for the genuine system's unpublished requirements; the generated boot-dependency map and host subsystem map now say so. Synthetic xUnit cases cover leaf bounds, decoding and unavailable architectures, but the C# has not been compiled or run in this environment.
- **A record-bound generic QEMU CPU profile and guest-side observation, not PS5 compatibility** (§145.21). The image record selects `q35`/`tcg`/`EPYC-Rome`; the app carries and checks those exact arguments, while the initramfs payload reports selected CPUID leaves bound to the image nonce and guest boot id. The evidence parser counts malformed tagged lines as reports so a valid-plus-malformed pair cannot pass. These changes are covered by Python fixtures and source tests; no current-SHA QEMU run or genuine CPU-requirement comparison is established.
- **A non-developer Windows acceptance harness with exact-run checks** (§145.19). `tools/windows/PC5-Windows-Acceptance.ps1` verifies the executable, the full checksum-manifest file set, and provenance for the selected source SHA, workflow run ID, and attempt before creating any evidence or launching PC5. `.github/workflows/windows-app.yml` packages and hashes the harness, then uses Windows PowerShell 5.1 to parse it and run `-VerifyOnly` against the staged bundle before upload. The interactive path uses disposable homes, retains all files, records measured process/settings facts separately from self-reported screen observations, and never kills a lingering process or marks M23 accepted. Static Python gates pass; the Windows parser/artifact-verification run remains pending.
- **`tools/eltorito.py`, the El Torito boot catalog's one reading** (§128). Three files used to hold a meaning
  for the same 32 bytes: `tools/mkiso.py` writes the catalog, `tools/verify_iso.py` judged it with an inline
  `while offset + 64 <= SECTOR and catalog[offset] in (0x90, 0x91)` walk, `tools/iso_manifest.py` described it
  with a second, differently-shaped one, and no gate anywhere compared the two. Mutating one byte of the shipped
  image's own catalog sector made them disagree on every case. The new module owns the pair — `0x90` promises
  another header and is never final, `0x91` ends the walk — and returns `entries`, `sections` and `problems`,
  with the problems split into `REFUSED` (the entries cannot be trusted, so the manifest raises) and `REPORTED`
  (a sentence the manifest is obliged to say rather than tidy away: a reader that normalises a broken indicator
  is repairing the image it was asked to describe). Sixteen cases in `tests/test_eltorito.py`, twelve over
  synthesised bytes and four running `tools/verify_iso.py` as a subprocess against `iso_manifest.boot_catalog`
  over the same mutated images, so the agreement is a property of the two shipped tools and not of an in-process
  call that shares a helper by construction.
- **`tools/host_tally.py`, a suite-tally reader that cannot mispair** (§127). `build.yml`'s `Host tool tests` step
  published its annotations with `tail -n 3 build/logs/host.log` and its job summary with
  `grep -E "^(Ran |OK|FAILED)"` over the whole log. Measured against this repository's real log: the last three
  lines are the destructive-scope guard's own stdout (`refusing to overwrite /dev/sda2: …`, `nothing was written`),
  because `unittest` writes its summary to stderr while a test's `print` goes to stdout and the streams interleave
  by buffering; and an independent grep pairs any count with any verdict, which is how `OK (skipped=13)` came to be
  quoted on a job whose later leg was red. The new tool takes the last `Ran N` line and the status line *adjacent to
  it* (one blank tolerated), says so when no verdict belongs to the count, flags `Ran 0 tests` as §121's
  class-level-skip shape, appends to `$GITHUB_STEP_SUMMARY` instead of replacing it, and exits 0 whatever it finds —
  §122's rule, applied to the reporter that rule produced. Fifteen cases; five mutations, reddening 1, 1, 2, 2 and 3.
- **A generated row that reads the clone can be reddened by a fetch, so `Release readiness` no longer reads it**
  (§127). `tools/completion.py`'s `release_state` used to interpolate `git tag --list` into the `note` that the
  README and About tables print; it now returns `note` (tree-only) and `ambient` (this clone's census) apart, and
  `tools/completion.py tags` prints the census under a heading that says what it describes. The census is not a
  rumour: `git clone --shared` of this repository at `82e64bfa3` reported `CLEAN`, `make citation-refs` (a
  `git fetch` of PR heads) raised the tag count 4 → 5, and `presentation.check()` returned
  `README.md: the generated completion block does not match the data — run make presentation` — the hosted failure,
  reproduced with no tree change. `AmbientRefIndependenceTests` (3 cases) pins the row byte-identical across a
  tagless, a one-tag and a 19-tag fixture, keeps §31's classification tested in `ambient`, and forbids the census
  clause in both committed documents; re-interpolating it reddens 4 cases.
- **`Hosted CI` names the ref it measured** (§125, §127). `hosted_summary()` now prints
  `run <id> **SUCCESS** at <sha> on \`arena/5e36f38b-pc5\`` and `docs/evidence/ci/46788679989.json` is filed from the
  Actions API, so the row can be stale and remain legible; `docs/PROGRESS.md` rows 9 and 10 say outright that run
  `46102447128` at `a79df48` verified those milestones and is not a statement about main's tip, which has no run.
- **Four readers of the pointer grammar, reduced to one answer the README can be generated from** (§123).
  `tools/pup_format.py` owns `pointer_state`, `LFS_POINTER_MARKER` and the three states a pointer-shaped file
  can be in (`pointer`, `pointer-marker-refused`, `not-a-pointer`); `tools/firmware.py`'s `identify` and
  `tools/presentation.py`'s `pup_facts` classify through it instead of through `startswith` prefixes of two
  different lengths, and `tools/pup_identity.py` lost a byte-identical second copy of the grammar that its own
  comment called "one place". Before: 10 of 15 adversarial blobs — reordered fields, an uppercase object id, a
  `size` line with trailing text, a repeated declaration, CRLF endings, the version line alone — were reported as
  pointers by the generator whose table also printed `declared object | **none**`, and `identify` said "the bytes
  hash the object id" about bytes naming no object. After: `identify` has a `git-lfs-pointer-refused` kind whose
  sentence quotes the reason, `pup_facts` carries `pointer` *and* `marker` so the middle state has a row
  (`**not a readable pointer** — pointer-shaped, grammar refused`), and `pup_identity` records
  `index_blob_pointer_state` plus a refusal detail. A refusal describes shape and never echoes the rejected
  bytes — the first draft quoted the offending line and put the refused declaration back into the row that
  denies it. Four cases in `PointerReaderAgreementTests` hold the pair, mutation-checked by restoring each old
  reader in turn (11 subtests, 8 subtests, the ownership case, the no-echo case). Two documents were corrected
  against the measurement while it was being taken: `docs/FIRMWARE_ANALYSIS.md` never listed a pointer kind, and
  `docs/PS5_SYSTEM_SOFTWARE_TARGET.md` still said `kind unidentified` for the tracked file where
  `tools/firmware.py analyze --input PS5UPDATE.PUP` prints `kind git-lfs-pointer`.
- **The CPU row became a measurement** (§115). `app/src/PC5.Core/Diagnostics/HostInstructionSetSurface.cs`
  reads the instruction-set classes the runtime has enabled for *this process* — `X86Base`, SSE2, SSE4.2,
  Popcnt, AES, AVX, AVX2, BMI1/2, and the ARM pair on an ARM process — and `RuntimeHostProbe` reports them as
  `host-instruction-sets` with `Supported = false`: not "unmeasured, ask later" but "asked, and PC5 has no
  CPUID surface to give a guest". `cpu-features` keeps its null and its sentence that CPUID is not queried, now
  naming the measurement beside it. The ceiling is one `const` quoted by the report and the gate alike, and a
  foreign architecture is reported as not-applicable rather than as thirteen refusals. Five xUnit cases pin
  shape, not host: coverage of the eleven names, the ceiling's wording, evidence-line stability, and no
  assertion that any particular flag is present. Four new gate cases in `HostCpuSurfaceGateTests` read the
  probe, the surface and the boot map together, and all four were mutation-proved with `python3 -B` — including
  the map's prose, which the same run turned red a second time through the generator-currency gate.
- **The boot catalog's last-section indicator, audited against three sources that are not the reader** (§115).
  `tests/test_iso_manifest.py` gained three cases around the `0x90`/`0x91` pair whose inversion §110 filed: a
  trailing `0x90` is reported as `final: False` with the entry list unchanged (the reader reports a malformed
  indicator, it does not repair the image), a BIOS-only catalog carries no `final` key at all, and the
  catalog sector is walked as raw bytes accepting only the five indicators the format defines — a check that
  never calls `iso_manifest.boot_catalog`, because a parser cannot be the authority on what it parsed. The
  writer (`tools/mkiso.py`), `tests/test_uefi.py:327` and the C# reader's two named constants all say what
  the fixed Python reader says, so nothing was reclassified and no filed manifest was re-derived. Mutation
  proved, twice: the first run's two survivors were the bytecode cache, not weak tests, and `python3 -B`
  turned them into five red cases across two files — the rule is now written into the pipeline's step 5.
- **`PupContainer.VerifyIntegrity` has a caller in the shipped app, and the boundary behind it did not** (§115). Campaign 30 tested the API and found nothing in production calling it; `WindowsHostProbe` composes a third
  firmware row, `ps5-container-integrity`, from `PupContainer.Probe` and
  `PupContainer.VerifyIntegrity(path, settings.FirmwareExpectedSha256, probe)`: one probe result feeds both
  rows, so they cannot disagree about whether the file was opened; the row's ceiling is `integrity.Ceiling`
  rather than a sentence the report invented; and `not_requested`, `not_computed` and `not_a_payload` render
  `unknown` each with its own meaning arm, one per member of `PupIntegrityState`. The expectation arrives
  through `Pc5Settings.FirmwareExpectedSha256`, absent by default and shape-checked in `Problems()`, and
  `tools/pup_format.py::inspect` keeps `expect_oid` keyword-only with no default — neither reader can fill an
  expectation in from the `oid sha256:` the inspected pointer declares, because a digest computed from a file
  and checked against that file's own claim can only agree with itself. `app/tests/PC5.Core.Tests` gained
  `TheSequenceTheApplicationRunsKeepsTheFourConfigurationsApart` and
  `AFirmwareExpectationRoundTripsAndAMalformedOneIsRefusedAtTheBoundary`; `tests/test_pup_format.py` gained
  `WiringCoverageTests` (3 cases) and `PupContainerGateTests` three more, including the gate that reads the
  call site rather than the API. `make check` suite `Ran 1751` → `Ran 1760`, the nine Python cases accounted
  for and the hosted `Ran 1773` at the previous head deliberately left unreconciled (§115). The two hosted xUnit
  cases are claimed only as pending: this sandbox has no compiler, and §113 is the reason.
- **Ten states became twelve, in both readers at once** (§114). `tools/pup_format.py` and
  `app/src/PC5.Core/Firmware/PupContainer.cs` now distinguish `unreadable` — a path that exists and will not
  open — from `absent`, and carry five integrity states (`not_requested`, `not_computed`, `not_a_payload`,
  `match`, `mismatch`) in which a pointer's string agreement is explicitly *not* a payload verification. A
  `header-readable` verdict ships a `coverage` block saying how many table entries the 64 KiB window actually
  reached and how many bytes sat past it. `MAX_HASH_BYTES` / `MaxHashBytes` are `1 << 26` in both grammars and
  both readers take the bound as an argument, so `tools/pup_fixture.py` drives a case through the refusal: the
  generated table is 22 cases carrying `expected_oid_sha256`, `computed_sha256`, `hash_ceiling_bytes` and
  `integrity_state`, including `digest_mismatch_2013`. Local suite 1727 → 1751, `test_pup_format.py` 38 → 50,
  `PupContainerGateTests` 9 → 11, and `docs/engineering/PUP_INSPECTION_PIPELINE.md` §4 grew three rules.
- **A PUP container reader in both languages, and the fixture that stops them disagreeing** (§111).
  `tools/pup_format.py` probes the *two* mutually exclusive public layouts of `slb2` instead of adopting either —
  the 2013 unpacker's 512-byte-block table at `0x20`, and the 2026 breakdown's 64-bit-offset table at `0x30` with
  three flag bits, written up from a `.PUP.dec` file and therefore not a description of a retail package's readable
  region at all. Verdicts are `absent / pointer-only / present-not-a-pup / present-pup-header /
  present-pup-table-unreadable / present-pup-opaque-table / present-pup-truncated`, and the opaque one is
  first-class because that is the expected shape of a real 1.4 GB retail payload: entropy measured over the whole
  readable region past the fixed header, ≥ 4096 bytes before the word *ciphertext* is allowed. The runtime twin is
  `app/src/PC5.Core/Firmware/PupContainer.cs` — in `PC5.Core`, because `FileStream` is forbidden in `PC5.App` — and
  its tests are not written from itself: `tools/pup_fixture.py` runs the **Python** reader over 21 blobs (both
  layouts, nine refusals, the repository's own pointer, pointer-shaped near-misses) and *emits*
  `app/tests/PC5.Core.Tests/PupCrossLanguageFixture.cs`, blobs travelling as base64-of-gzip because the app tree
  gates every file at 64 KiB and raw base64 blew through it at 136 KiB. `make pup-fixture` regenerates, `make
  pup-fixture-check` fails on drift, and `tests/test_pup_format.py` re-renders the file and byte-compares it, so
  editing a C# expectation to match a C# change turns the Python suite red on any host. 33 cases, ten of them
  mutation-proved: a dropped rule must fail exactly one case, and the harness refuses to report a result when its
  own substitution matched nothing. **The C# has never been compiled here** — `dotnet`, `mono` and `csc` are all
  absent from the sandbox that wrote it — which the fixture and the gates constrain and no sentence on this page
  may upgrade.
- **`docs/architecture/COMPATIBILITY_READINESS.json`, a machine-readable answer to "is it ready", and the refusal
  to derive the one field that matters** (§111). Ten dimensions, each with acceptance criteria, evidence paths, a
  next dependency and a ceiling; twelve *thing-that-is-true → thing-it-does-not-establish* pairs; a
  `ready_to_boot` field whose `value` is `false` and whose `derivation` is the string `none`, present so the
  refusal to compute it is visible rather than implied. `CompatibilityReadinessGateTests` (7 cases) is what makes
  it data instead of prose: it checks every evidence path exists, that each dimension still carries the
  `application-builds (E1)` ceiling the ceiling owner holds, that the `pup_verification` dimension cannot read more
  favourably than the record it cites, and that no `=> true` arrow has crept into the file. Two dimensions moved,
  eight did not, and the ones that moved moved in *availability*, not in understanding. Alongside it:
  `docs/research/PUP_FORMAT_FINDINGS.md` (what is measured, what is permission to look, and the corrections),
  `docs/research/SOURCE_LEDGER.md` (fourteen graded claims, one quarantined, three falsification commands),
  and `docs/engineering/PUP_INSPECTION_PIPELINE.md` (the path from tracked file to filed record, step by step,
  with the rights each step needs and the sentence each one must not be used to say).

- **The head where the C# half went green on both triggers, and the two counts §107 had carried forward** (§108,
  Entry 82). `841b7d4` is `completed success` for `windows app` on push (`46598314079`) and pull request
  (`46598325085`), all five jobs on each: `164 of 164 tests passed (0 skipped)` where `56e6f38` had one red case,
  the packaging job printing `launch record: verified` / `process created=True pid=9464 exit=0` at version
  `1.0.0+841b7d423e50…`, and the pull-request guest job green with `QEMU emulator version 11.1.0
  (v11.1.0-12130-ge470268ff4)` from a provisioning step this repository never touched — entry 79's runner reading
  confirmed by an identical workflow and a different answer, with the refusal step left load-bearing and the
  negative-control leg still refusing inside the green job. The naming instrument built for the nameless red
  (`tools/app_evidence.py --name-failures`, `if: always()` in both build jobs) printed its green sentence on the
  hosted run, and the claim carrier reported its own cap: 24 lines / 2735 bytes / sha256 `A46770C1…`. Two prose
  counts were stale and are now derived in place: 38 real-guest bundles verifying 38/38 at `49f8098` (not 35 —
  `941f33c`, `209eb35` and `49f8098` filed three across the drafting of this cycle, which is why the head
  is quoted with the number), and `git ls-files app/` = 49 (45 at `025b8c3~1`, 47 at `025b8c3`, 49 at
  `8b6cb62`), §107 having attributed the parser's +2 to a head that predated it. `level` stays
  `application-builds (E1)`, `not_proven` stays ten, PR #55 stays open, and no milestone is moved by a green check
  mark.

- **The launch step now prints PC5's own reason lines, and the emulator's stdout/stderr tail for every leg, which is
  how `serial-frames=0` stopped being a mystery about the serial stream** (`docs/TEST_RESULTS.md` §97, §98, entry
  71). For nineteen attempts the step selected `pc5.guestboot.result` out of `pc5.log`, printed the failed check
  *names*, and filed the sentences beside them into `verdict-<leg>.txt` — a path in an artifact this project has
  never been able to open. One notice per leg turned the next attempt into an answer: the emulator leg reported
  `the guest process exited with code 1 before writing PC5-GUEST-BOOT-COMPLETE; last guest line: the serial log is
  empty`, so the empty serial log is the consequence of a failed emulator start rather than a lost marker, and the
  refused leg reported PC5 refusing a record by `kernel.kind` in its own name. The tail is hoisted out of the
  missing-verdict branch so QEMU's own words reach the annotation stream on all three legs, and the `FAILED:` text
  beside it is byte-identical, so the eight-line shape stays comparable across attempts. The `Say` fix was
  confirmed by the run that carried it: `46548785276` / `46548780185` print all three notices whole, `image record
  'D:\a\PC5\PC5\build\guest\guest-evidence.json'` included, with the eight reds unchanged.

- **A kernel identity mode, so that "is this file a kernel?" has exactly one answerer.** `--identify-kernel` in
  `tools/guest_image.py` prints one JSON line naming the file handed to `--kernel`: the version and source
  `kernel_identity` produces, the size a reader can stat, and the SHA-256 of the bytes as they are now. It accepts
  the weaker identities a build accepts (a version in the file name, a version from a module directory holding
  byte-identical bytes) and refuses where a build would have to record a placeholder -- so a CI step can stop two
  stages earlier with the URL still in the message, without inventing a stricter rule of its own. It builds,
  compiles and boots nothing, and it is not evidence about a guest.

- **A verdict step that cannot be read is a verdict that was not filed.** `Say what this job proved, and what it
  did not` now writes each of its lines as a `::notice::` annotation instead of log output, with `%` escaped for
  the annotation grammar. Run `46480709648` proved the difference: the derived stage ladder Entry 59 introduced was
  fully present in the log and wholly absent from the annotations API, which is the one channel this repository's
  records can cite (EXP-T). Each stage the run reached is now readable from the run itself, and a percent sign in a
  quoted path cannot silently truncate a line into two annotations.

- **A job's verdict step became a measurement instead of a recitation, and two gates were added to keep it one.**
  The `app-guest-boot` verdict step existed to say what the run proved; run `46461278388` showed it said so from
  string literals, whether or not any stage had run. It now derives each line from the conclusion or output of the
  step that would have earned the claim, and prints the absence — `STOPPED AT`, `NOTHING was proved about a guest` —
  when there is nothing to claim, which turns the question this record exists to answer (how far did the run get,
  and what did each stage file) into something readable from the log rather than inferred by whoever is left
  holding it. Two gates hold the shape: `LaunchEvidenceTests` (29 to 30 cases) over the parseable structure of
  every `pwsh` block, and `WiringTests` (15 to 16 cases) over the verdict step's indentation. Both were checked
  against the commit that carried the bug, and fail there.


- **A gate that recomputes the evidence README's closing count sentence.** That line has always advertised that
  every number in it is derived from `record.json`; by `b6d959b3c` it said `7 commits with the marker line filed
  and 20 with a process creation` while the file held 10 and 23, because the counts were written once and the file
  kept growing underneath them. `test_the_readmes_closing_count_line_is_recomputed_not_remembered` now parses the
  sentence and re-derives all seven of its numbers - the PR/push/entry counts, and entries-and-distinct-heads for
  each of the two needles - so the line is regenerated rather than edited, and a derived claim in prose costs
  somebody a red gate if it drifts. `GuestEvidenceTests` moved 12 to 13 cases in the same bookkeeping step.

- **An eighth case for the reader's fallback, and a gate that counts the reader's cases.** *(This heading
  first said "ninth", counting from a case list it had not read; `GuestImageRecordTests` holds 8 `[Fact]`s
  and the file held 7 at the head before, which is the arithmetic Entry 54 files.)*
  `AnOriginThatIsNotRecordedNamesTheRecordAndNotAProvenance` loads a record with `kernel.origin`
  removed — it is deliberately not a required key, because a builder that wrote no sentence about
  where its bytes came from still has a loadable record — and asserts the fallback with
  `Assert.Equal($"declared by the record at {path}", origin)`: equality and not prefix, so a
  clause cannot be added to a provenance sentence without someone deciding to. Alongside it,
  `test_pc5_app_structure.py` gained `test_the_image_record_reader_has_its_own_cases_enumerated`,
  naming all eight reader cases and pinning `[Fact] == 8`, and `record.json`'s `gates_added` entry
  for `GuestEvidenceTests` moved 11 → 12 in the same commit — that record compares its gate counts
  in both directions, by number *and* by name, which is what makes "an edit swallowed a test
  method" a red gate instead of a quietly smaller suite. The gate exists because the first
  compiled run of this project produced two failures that no local check could have reached.
- **A filed evidence bundle taught its own author a rule, and a compiler found the line this
  workspace could not read.** Two changes came out of reading `docs/evidence/real-guest/704f3defc/`
  after `file-guest-evidence` filed it. The first is `KEEP_IF_EMPTY = frozenset({"emulator_after"})`
  in `tools/evidence_bundle.py`: the bundler excluded zero-byte members with the reason `empty (…)`,
  which is right for a `build.err` that had nothing to refuse and backwards for the post-stop
  process list, where `qemu-after.txt` being empty *is* the finding (`leftover processes: 0` in the
  `shutdown_classified_and_clean` criterion). Empty witnesses are now filed and empty noise is
  still excluded, `self-test` writes one of each and asserts they are treated differently, and
  `test_an_empty_witness_is_filed_and_an_empty_noise_is_excluded` holds the same rule through the
  public `build`/`verify` interface. The next hosted run confirmed the rule from the other
  side: `5c6451a` filed `docs/evidence/real-guest/937d48b3d/` with 20 members where `704f3defc`
  had 19, and the single added file is `qemu-after.txt` — zero bytes, filed at last. Two
  manifests in the tree, one per head, showing the rule before and after it existed.
  The filed manifest at `704f3defc` is *not* amended to match the
  newer tool — rewriting a bundle so it agrees with its writer's later version is the substitution
  the tool exists to refuse. The second is `EmulatedGuestBackendTests.cs`: the three-argument
  `Assert.Equal` message became a comment above the assertion, and the three analyzer findings the
  run's own `boot-1/run.log` named on the new files were fixed rather than waved through
  (`CA1068` — `RunAsyncCoreAsync` takes its `CancellationToken` last; `CA1869` — one cached
  `JsonSerializerOptions` per process instead of one per record; `CA1861` — the constant refusal
  array is a `static readonly` field). `TreatWarningsAsErrors` stays `false` in
  `app/Directory.Build.props`, and the pre-existing warnings stay: silencing a build by editing the
  setting would make the green tick mean less, not more. One sentence in this file's previous
  entries also moved, because a documented command that does not parse is a documented command
  nobody can use: `evidence_bundle.py verify` takes `--bundle`, and the prose now says so.

- **The bytes behind a green guest run got a directory in the repository, and the tool that files
  them refuses to invent one.** Entry 50 filed `E2` from a step table and recorded that the 70 MB
  `pc5-real-guest-<sha>` artifact behind it was unreadable here — an artifact download redirects to
  `productionresultssa*.blob.core.windows.net`, outside this workspace's network allowlist, and
  `gh run download` answers `EOF` — so the verdict was reported while the evidence was not
  inspected. `tools/evidence_bundle.py` closes that by refusing to be a second opinion: it *copies*
  the text a boot writes (`e2-record.json` and `verdict.log`, each boot's `serial-<nonce>.log`,
  `backend.log`, `guest-evidence.json`, `run.log`, `build.err`/`build.exit`, the host facts, the
  emulator's `--version`, both `pgrep` witnesses, the gate log) into
  `docs/evidence/real-guest/<short sha>/`, binds every member to a sha256 and the directory to a
  run id, job id, commit and event, and caps what may be filed at 512 KiB per member and 4 MiB per
  bundle, naming anything it excludes. Three rules with teeth: a file the run did not write is
  recorded absent rather than created, a run directory with no verdict exits 3 with no bundle at all,
  and `verify` fails on a file in the directory that the manifest does not list — a bundle that
  cannot notice an addition cannot notice a substitution. `build.yml` gained the filing half:
  `real-guest` builds and uploads the bundle, and a new `file-guest-evidence` job
  (`needs: real-guest`, `contents: write`, `if: github.event_name == 'push'`, because a fork's
  pull-request token is read-only by GitHub's rule and must stay that way) downloads it and commits
  it through `tools/progress_record.py commit --apply`, so the evidence-marker guard sees every
  commit that touches `docs/evidence/`. `tests/test_evidence_bundle.py` carries thirteen cases, and
  the tool has a `self-test` that files, tampers with and refuses a bundle in a temporary
  directory. The directory could only be created by a hosted run of the job that files it, and that
  is what happened the same cycle: run `46380934160` at `704f3defc` produced
  `docs/evidence/real-guest/704f3defc/` and `file-guest-evidence` committed it as `0ea6b68`, so
  `verify --bundle` on it now exits 0 here with `19 member(s), verdict e2_earned=True (11/11
  criteria met)`. The PR twin's filing job is `skipped`, which is the `if: github.event_name ==
  'push'` guard doing its job on a read-only fork token rather than a check that went missing.

- **A guest lifecycle that needed a Windows GUI process to exist was a lifecycle no emulator could
  reach: `GuestSession`, `GuestLaunchPlan`, `GuestEngineFactory` and `GuestSessionRecord` moved from
  `PC5.App` into `PC5.Core`.** The session's four rules are unchanged — one lifecycle per
  `SemaphoreSlim`, a live process is not a booted guest so only the engine's `ExecutionStatus`
  reaches the record, a cancellation kills on the way out (the token is cancelled *before* the gate
  is taken, which is the difference between "stopped during a boot" and "hung until the boot timed
  out"), and the record is written in every ending — and its dependencies shrank to four Core
  contracts plus an optional log and the builder's record read. `HostComposition` now builds it in
  one expression, `test_app_guest_lifecycle.py` asserts that there is exactly one such expression
  because two sessions would be two gates, and `--guest-boot` and the window drive the same object.
  `app/src/PC5.Core/Execution/GuestImageRecord.cs` is the reader that makes the chain non-circular:
  only a builder's `guest-evidence.json` can supply an image's digest, path and kind — required keys
  are listed as `(dotted key, refusal reason)` pairs, problems are collected and never thrown, and a
  `kernel.kind` naming PS5 material is refused at read time citing §6 of
  `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md` — because an application that hashed the file itself
  would turn `EmulatedGuestBackend`'s digest comparison into a tautology. Eight
  `GuestImageRecordTests` cases and two `EmulatedGuestBackendTests` cancellation cases arrived with
  it. **None of this had been compiled or executed when the bullet was written** — there is no
  `dotnet`, no `qemu` and no Windows in this workspace — and the hosted twins at the same commit
  answered half of that: `PC5.Core` built on Linux with warnings only and `PC5.exe` built on
  Windows, so the moved types compile; the one error was `CS1503` in a test file of mine
  (`Assert.Equal` with a message in its third argument, which this xunit reads as a comparer), and
  it reddened `Unit tests` on both `windows app` twins while `real-guest` stayed green at
  `Failed: 0, Passed: 2`. The session has still never been *run*: no ceiling moved, and the
  application stays `application-builds (E1)`.
- **A guest booted for the first time, and what completed the boot was a progress line: the
  matcher, the payload, the builder, the decider and the reporter were all told what a completion
  is.** At `66bebb9` (jobs `141641674685` PR, `141641646091` push) §73's archive fix was confirmed
  by absence — four boots, no `Kernel panic`, no `VFS: Unable to mount root fs`, no call trace —
  and the backend logged `exec.014 completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` on
  every one of them. The string it logged is the guest's *pre-completion notice*, which had been
  spelled `MARKER_PREFIX "-INIT-RUNNING"`: a superstring of the awaited marker, and the await was
  a containment test. `Failed: 1, Passed: 1, Skipped: 0, Total: 2, Duration: 20 s` per twin, with
  the negative control passing on real hardware for the first time and the positive test refusing
  the false completion on `Assert.Contains(nonce, completion.ObservedLine)` — a check written to
  tie a marker to an image, which is the only reason the level was not promoted on a progress
  message. Five changes across four tools and the harness, because one layer is how this happened:
  `EmulatedGuestBackend.CarriesMarker` requires the marker as a whole word (letters, digits, `-`
  and `_` extend a token, punctuation does not, so a quoted marker still matches) and the rule is
  stated on `ExecutionConfiguration.BootMarker`; `tools/guest_init.c` prints
  `PC5-GUEST-INIT-RUNNING`, spelled independently, with `tools/real_guest_evidence.py` asserting
  the non-substring relation at import; `tools/guest_image.py` gained `marker_collisions` and
  refuses to write an archive whose payload can print any other marker-shaped string (the bare
  `PC5-GUEST-BOOT-COMPLETE` that `printf` assembles the event from is allowed, a longer one is
  not), proved by a mutation that swaps in a stub compiler building the old notice — exit 2, the
  string quoted, no archive and no record left; the decider judges the notice by byte precedence
  and requires the `exec.014` quote to carry this image's nonce, so a backend that logs a notice
  refuses itself by name; and `tools/ci_report.py` learned the `real-guest: [UNMET] <criterion>`
  shape it mirrors, replacing `No gate log held a verdict (real-guest.log=22302B)` with the
  refusals themselves while still calling a truly empty log empty. The job counts the two guest
  events apart (`guest lines notice=N completion=M`, completion matched by the same whole-word
  rule) and says so when a guest printed its notice and never its completion; five synthetic logs
  drove that block under `set -euo pipefail`, including the old colliding spelling, which reads
  `completion=0`. `PC5.Core.RealGuest.Tests` asserts `StartsWith(MarkerPrefix + " nonce=")` on
  the observed line, so the shape of a completion is refused at the caller as well as in the
  matcher. Nine python cases arrived (3 decider, 2 builder, 4 reporter) and two C# cases with them
  — `EmulatedGuestBackendTests.cs` moves 22 → 24, and those two have executed only on CI, because
  no host here has `dotnet`: the local check is a line-for-line transcription of the matcher over
  eleven inputs plus a brace balance, and it is filed as that. `docs/TEST_RESULTS.md` §74, entry
  47 of the launch record; no evidence level moves, because `tools/real_guest_evidence.py` exited
  1.

- **EXP-BG's third contact locates the guest's death, and the job gains two witnesses it can actually be read
  through.** At `57a36f1` (jobs `141630230102` PR, `141630202783` push) the mirrored serial tail showed the panic
  trace in both twins with independent timestamps: `PID: 1 Comm: swapper/0 Not tainted 7.0.0-1018-aws`,
  `Hardware name: QEMU Standard PC (Q35 + ICH9, 2009)`, `Call Trace: … mount_root_generic+0x1a4/0x350`,
  `mount_root+0x98/0x100` — the kernel reached `mount_root` and panicked there with **no init executed**, which is
  a different failure from an init that starts and exits, and different again from a silent console. The
  `exited with code 0` that looked courteous is our own `panic=-1` in `qemu.append` combined with `-no-reboot`.
  Two facts about the channel came with it: GitHub Actions keeps **ten `::error::` annotations per step**, so the
  previous cycle's twenty-line dump spent all ten on boot 1 and left the second boot and the backend's
  `exec.012`–`exec.015` lines with nothing; step 5 now annotates three named serial lines and one backend line
  per boot, with the refusals in the remaining slots and the full text still mirrored into
  `build/logs/real-guest.log`. Second, `tools/guest_image.py` had been the only reader of the newc archive it
  wrote, so the job now runs the host's independent implementations over it — `gzip -t` and
  `cpio --newc --list --verbose`, statuses captured before printing (a bare failing pipeline inside a
  `{ …; } | tee` group ends the step under `set -euo pipefail`) — and `cpio` is installed as a witness, not a
  dependency, so a runner without it reports "no second reader" instead of blaming a format nobody tested.
  Four shapes of that block were exercised locally with a stubbed `cpio`: absent, agreeing, refusing, and a
  truncated stream; each leaves the step at exit 0 and annotates only a real refusal. `docs/TEST_RESULTS.md`
  §72; no evidence level moves, because a located failure is not a booted guest.

- **EXP-BG's second hosted contact: the gated assembly executed, and a booted kernel stopped before its
  payload spoke.** At `bfb9e1e` the `real-guest` twins (`141625698590`, `141625677089`) copied the kernel with
  the new `sudo install` step, built the image, and ran `dotnet test` on `PC5.Core.RealGuest.Tests.dll (net8.0)`
  to `Failed: 2, Passed: 0, Skipped: 0, Total: 2` — the first execution of that assembly anywhere, with no
  skips. Both failures read `the guest process exited with code 0 before writing
  `PC5-GUEST-BOOT-COMPLETE`; last guest line: [    2.063403] Kernel Offset: 0x2ae00000 …`, and the twin's
  second boot reported `[    2.055597] Kernel Offset: 0x6800000 …`: a real Linux kernel, two seconds into a
  boot, that never heard from `/init`. The job therefore stops guessing — step 5 mirrors the serial's first and
  last 40 lines into `build/logs/real-guest.log` and annotates its **last 20** as
  `::error::boot $boot serial tail: …` whenever the marker is absent, plus the backend's own `exec.012`–`exec.015`
  lines. One correction in the same change is mine: the negative control asserted `Pc5ErrorCategory.Capability`,
  which is the timeout refusal, while a guest that dies early is refused with `Unknown` by design — so it was
  testing the runner's kernel instead of the claim, and it now asserts the marker, state, level, completion and
  orphan count while bounding the category to the two refusals a marker-less run can produce. No level moves.

- **A probe re-filed for EXP-BG corrected the firmware track's central blocker** — the LFS batch API answers
  `HTTP 200` with `objects[0].actions.download` for `PS5UPDATE.PUP`'s `oid sha256:42ea0e5a…063fb`
  (`size 1423697408`) on 2026-11-30, where the same unauthenticated POST on 2026-11-29 answered
  `{"code": 404, "message": "Object does not exist on the server"}`. The pointer in `main` is unchanged, the
  blob host is outside this sandbox's egress (`curl -sI` → `http=000`), and **no byte was fetched**: reading a
  1.42 GB proprietary recovery package into a working tree is the firmware track's decision with the
  authorization question answered first, not a discovery made by a probe. `PS5_SYSTEM_SOFTWARE_TARGET.md`,
  `research/PS5_SYSTEM_SOFTWARE_MAP.md`, `research/PS5_FIRMWARE_AND_PUP.md` §Third instrument and B-1 in
  `PROGRESS.md` are re-labelled from *absent* to *available and unread* with both measurements dated and kept;
  `docs/TEST_RESULTS.md` §70 carries the verbatim pair. No evidence level moves.


- **EXP-BG's guest, and a program that decides whether it booted** — `tools/guest_init.c`,
  `tools/guest_image.py`, `tools/real_guest_evidence.py`, `tests/test_real_guest_evidence.py`,
  `app/tests/PC5.Core.RealGuest.Tests/RealGuestBootTests.cs`
  — a gated suite in its own assembly, referenced by nothing and built only by the job that provisions an emulator, so
  the portable job's `76 of 76` cannot be tempted into a skip — and a fifth CI job, `real-guest`. The guest is
  deliberately unremarkable — the runner's distribution kernel plus a 100-line static C payload — because the
  rung under test is *a generic guest boots*, and nothing about a PlayStation is involved or implied. The
  payload's marker carries two identifiers with different sources: a nonce compiled in with
  `-DPC5_GUEST_NONCE`, which makes the line a property of the image, and `/proc/sys/kernel/random/boot_id`
  read after mounting procfs, which makes it a property of the running kernel and therefore not producible on
  the host that built the image. `tools/guest_image.py` writes the newc cpio and gzip itself (no `cpio` binary
  exists here), copies the kernel, records both digests, and offers `--check`, `--self-test` and `--print-env`
  so a CI step reads its environment out of the image's own record instead of restating it.
  `tools/real_guest_evidence.py` holds the verdict: eleven criteria over the artifacts, its exit code becoming
  the step's, refusing a marker whose `bootid` is the building host's, a log that cannot be attributed to the
  built kernel, a stale or repeated marker, a missing backend `exec.012`/`exec.014` pair, a pid the runner's
  process list never saw, a drifted image, an unclassified stop, a surviving emulator, one boot instead of two,
  a `TestWorkload` image described as a guest, and any string from `FORBIDDEN_CLAIMS`. The `real-guest` job
  provisions through `tools/ovmf_setup.sh` and **fails rather than skipping** when `qemu-system-x86_64` or a
  kernel is missing, boots twice, and pipes `IExecutionEngine` → `EmulatorGuestBackend` only. 22 gate cases
  drive the decider over fixtures with no emulator; the strongest of them compiles the payload, runs it on
  this host, and requires a refusal. **Nothing booted and no ceiling moved**: the sandbox's apt index has no
  QEMU at all (`apt-get install -s qemu-system-x86` → `E: Unable to locate package qemu-system-x86`), so the
  boot belongs to the first `real-guest` run, and `E2` is retained as unmet — see `docs/TEST_RESULTS.md` §69. That run happened: jobs `141610878696` and `141610837480` cleared emulator
  provisioning, host facts, kernel provisioning and the SDK — and then failed in `shutil.copyfile`, because
  `/boot/vmlinuz-*` is mode 0600 root on the runner and `Path.is_file()` says yes to a file you cannot read. So
  `tools/guest_image.py` answers that state with exit 4 (`EXIT_UNREADABLE`, naming the mode and the remedy)
  instead of raising a traceback; the job copies the kernel with `sudo install -m 0644` and passes it to
  `--kernel`; the job mirrors its facts into `build/logs/real-guest.log`, because `actions/artifacts/<id>/zip`
  is unreachable from a sandbox; and the bzImage version reader no longer swallows the NUL padding after the
  version field, which would have made a *successful* boot fail the attribution criterion by recording a string
  containing bytes the guest never prints. 8 cases in `tests/test_guest_image.py` pin all four.
- **EXP-BF's instrument: an emulated-guest execution backend that cannot promote itself** — compiled and
  tested green at `9f83fda` (runs `46310451956` / `46310447018`: `76 of 76 tests passed (0 skipped)`,
  `ceiling: application-builds (E1); no guest of any kind ran here`), written on a host that has no compiler. `app/src/PC5.Core/Execution/GuestProcess.cs` puts exactly one seam between PC5 and an
  emulator — `IGuestLauncher`, implemented by `ProcessGuestLauncher` and by a test fake, so "the guest ran"
  stays tied to something that started a guest — and `EmulatorGuestBackend.cs` recognises a boot *only* when
  a line containing `configuration.BootMarker` is read back from the serial file the guest wrote, after the
  image's size and SHA-256 are re-measured against the record. A `Ps5SystemSoftware` image is refused with a
  pointer to the dependency analysis; `PauseAsync`/`ResumeAsync` throw rather than simulate a freeze; a guest
  that survives `Kill()` is filed as a suspected orphan. 22 xunit cases drive the lifecycle against a fake
  launcher that writes a real file. **Nothing was booted and no ceiling moved:** no host here compiles C# and
  none runs an emulator (see `docs/TEST_RESULTS.md` §66 for the measurements), so the compile and the 22 cases
  belong to the first hosted run, and the gates that do run locally pin the *shape* rather than the result.
- **The test backend's ceiling is now a limit, and its claim is a separate number.** `Pc5TestBackend` keeps
  `MaximumEvidenceLevel => GenericGuest`, because that is what `M24` requires it to declare, and its
  *earned* level — the one a claim sentence is built from — is `ApplicationBuilds`. Before this it was
  `guest == TestWorkload ? GenericGuest : ApplicationBuilds`, which let a tick loop print the shipped E2
  sentence `a generic guest ran under test-backend`; `StartupSelfCheck` gained
  `ceiling-is-a-limit-not-a-claim` so the app can no longer certify the collapse of the two.

- **The PUP entry is now *identified*, from metadata alone** (`M25`). `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md`
  §1 registers the package-metadata model the official update flow uses — `updatelist.xml` as the authority on
  currency, the download path's `<YYYY_MMDD>/<TYPE>_<SHA256>` where `TYPE` is `sys`/`rec`/`sys_ex`, the long
  version format `YY.SS-MM.mm.nn.nn-UU.UU.UU.U.b` — and then looks our own pointer's `oid` and `size` up in that
  registry: `rec_42ea0e5a…` is a **recovery** PUP, long version `26.07-14.22.00.00-00.00.00.0.1` (short
  `14.22.00`), build date `2026_1027`, 1,423,697,408 B exactly as declared, and **not** the latest recovery — a
  14.23 recovery (`6d3a9525a68c349b…`) was published 2026-11-17. Two independent public listings agree on the
  hash→version mapping, so no payload, no download and no bypass was involved, and the pointer's bytes stay as
  `bff449e` wrote them. Structure, entries and every firmware internal remain unmeasured: this is a research
  milestone in dimension 4 and deliberately not one in dimension 5.
- **The boot-chain requirement, written down instead of wished for** (`M25`). §4–§6 of the same file maps the five
  layers (hypervisor → secure loader → kernel → filesystem/package → system services) against what PC5 has, and
  the dependency graph names the earliest lawful milestone as *reading* `Secure_Loader`/`Safe_Mode`/`Kernel` plus
  one SVM capability experiment on real hardware — because the PS5 hypervisor is where the architecture, not our
  schedule, puts the wall: 17 hypercalls, AMD SVM nested paging, CR0/CR4 write filtering, and `xotext` enforced
  through bit 58 of the nested PTEs. Pages not yet read are recorded as `not read`, and experiments EXP-BB…EXP-BF
  are proposed with their pass criteria stated before any of them runs.

- **A clean-host procedure for the one claim CI cannot make** (`M23`). `docs/engineering/WINDOWS_VALIDATION.md` §1
  said the Windows App Runtime *must* be installed — true of the framework-dependent build, false of the
  self-contained one, and either way a statement about deployment that no hosted run has tested. §1 corrected, and
  **§1b** added: eight numbered steps for a Windows 11 host that has never installed a runtime (`Get-AppxPackage
  -Name *WindowsAppRuntime*` must print nothing first), a table separating self-contained-unpackaged from
  framework-dependent-unpackaged from the packaged `M29` route by what is *on the machine*, the launch `--diagnostics`
  switch named as `StartupSelfCheck.Argument` rather than guessed, repeat launches and a reboot, clean shutdown
  checked by `Get-Process PC5` returning nothing, and what to capture when there is neither window nor dialog (the
  apphost's `--diag` redirection and mini-dumps are recorded as dead ends, not retried). The section states plainly
  that a mock shell, a relabelled headless type-resolution, or a console that printed text is not a window — the row
  moves only when a person has clicked the thing, with the screenshot, the log, the PID list and `winver` filed.

- **Run 22 filed: the launch step's colour became its own verdict, and it is green** (`M23`, `M24`). Run
  `46283211830` at `00fecdf` — and its push twin `46283207163` — reports step 12 `Launch PC5.exe headlessly and
  read its own verdict` as `success` with **zero failure-level annotations** among its 30, `launch record:
  verified`, marker `2026-11-29T16:21:26.4910961+00:00 INFO  [selfcheck] pc5.selfcheck.result ok`, `process
  created=True pid=8152 exit=0 timedOut=False`, `PC5.exe: 280576 bytes, sha256 6E320A254147EB11`, `launch step
  parses: 827 lines, 5246 tokens`, and the sentence the instruments were built to produce: `the step's own state:
  started=True exit=0 timedOut=False initialized=True marker-chars=75 record=True`. The record files run 38 and
  `mechanism.the_step_colours_itself`; `not_proven` loses its "awaits a run that shows it" and gains the honest
  replacement — the red branches have never been seen on a runner. Nothing above `application-builds (E1)` moved,
  and the same notice repeats `ceiling: application-builds (E1); no guest of any kind ran here`.
- **The PUP's missing payload, proven with a second instrument** (`EXP-BA`). `docs/research/PS5_FIRMWARE_AND_PUP.md`
  rested on a CI smudge failure; it now rests on the LFS protocol itself. A `download` batch request for the
  pointer's own `oid sha256:42ea0e5a…` / `size 1423697408` returned `HTTP 200` with
  `objects[0].error = {"code": 404, "message": "Object does not exist on the server"}` **both unauthenticated and
  with the repository-scoped credential** — no `actions.download` offered either way. So the store never held the
  payload: not a missing LFS client, not a credential scope, and nothing an authorized actor could see that this
  checkout cannot. No size, hash, `SLB2` header, package type, firmware version or build date is knowable from
  here, the pointer's bytes are untouched as `bff449e` wrote them, and no claim about the ceiling changes.
- **The child's stack names the call, and the managed entry point is proven** (`M23`, `M24`). Run
  `46263647769` and twin `46263642577`: `control frame-lines=5` (twin `3`), `parked child status=reported
  frame-lines=3`, `child top: 'Microsoft.WindowsAppRuntime.Bootstrap.Net!…DynamicDependency.Bootstrap
  .TryInitialize(...)'` — identical on both runners, so `startup_sequence`'s `managed entry point reached` is
  `proven` and the wait has a place: the Windows App SDK dynamic-dependency bootstrap, one call before any WinUI
  type resolves. A frame is a *where*, so no fix is claimed: `claims_kept_apart` files "the bootstrapper is the
  cause" as insufficient, and `blockers` bars any `app/` SDK-wiring change until the body text arrives.
- **The notice is now part of an instrument's definition.** The same run printed 34 `Say` lines into a
  30-annotation channel and its composed notice was cut at 4,092 characters mid-frame-text, so
  `tools/app_evidence.py` leads with the stack and dialog clauses, rebalances the budgets that starved them
  (trace tail 1200 -> 800, SDK lines 1200 -> 500, retired log clause 600 -> 120), prints
  `notice cut at 4000 characters` instead of being silently truncated, and is gated by a padded worst-case
  fixture that asserts both stack tops survive. `mechanism.notice_channel` files the caps.
- **Instrument G ships against the known next question**: the refusal box's *body*, read at the same deadline by
  walking its child controls with `GetWindow`/`GetWindowText` — no enumeration callback, which is the part this
  host cannot marshal — filed as `dialog_body_status`/`dialog_child_count`/`dialog_body_texts` with four
  pre-registered readings, including `access failure:` as a broken reader rather than an empty dialog.
- **A witness that can name a frame, shipped with its own calibration** (`M23`, `M24`). The launch step now installs
  `dotnet-stack` into a step-chosen directory *before any target exists* and reads one pid into a status, a count of
  frame-like lines and six of their texts — for the control while it holds, for the apphost child at the deadline
  before it is killed, and for the parked route before its kill. The control reading is what makes the other two
  mean anything: instrument B reported nine runs of `absent` because nothing proved the tool could have seen a log,
  and a stack reader fails the same way, so `tools/app_evidence.py` prints an unavailable tool, a blind tool and a
  real reading as three different sentences. The control's `--hold` moved from 4000 ms to 15000 ms because an attach
  is not instantaneous, and the gate pins the figure with its reason. Filed as `mechanism.stack_instrument`,
  `installed, statically gated, unexecuted`; `dotnet-dump` is recorded as *not implemented* rather than implied.
  Local only: 99 tests in the two launch modules, `Ran 1514` in the suite, `make check` green.
- **Run 46260500831, and the apphost is out of the story.** The route instrument's answer came back as
  `status=no answer in 120 s exit=not run self-check marker=not looked`, identically on twin `46260496864`, while
  the apphost child still held its box — now printed as `child-window='PC5.exe - This application could not be
  started' (a box, not the application's window)`. So the native header is cleared, the refusal sentence is a
  symptom of the same park rather than a verdict about packaging, and the open question is which frame the process
  is waiting in. The record files runs 27/28, a sixteenth `startup_sequence` stage at `unknown` for that frame, and
  `next` = one stack instrument with its own control calibration.
- **The child was found sitting in a box that says it could not be started**: fifteenth run (`M23`, `M24`). Run
  `46258872821` at `3b73570`, twin `46258868620`: `what was on screen at that instant: status=ok count=1
  child-window='PC5.exe - This application could not be started'` on both runners — the first named failure text
  this investigation has produced, and the reading that supersedes §54's: fifteen 300 s waits were a modal box on a
  desktopless session, not a startup proceeding slowly. Windows Error Reporting is excluded by ownership (the
  window belongs to `PC5.exe`; the session's only other titled window is the runner's terminal); the caption's
  author is not established, so nothing is called a cause. `startup_sequence` gains the box as `proven` and keeps
  `the application's own window shown` at `unknown`, with `window_shown` still false — a titled window owned by a
  process is the opposite of a composed window. The same commit installs the instrument that can name the author:
  `dotnet <dir>/PC5.dll --diagnostics` with no apphost, filed as `dotnet_route_*` and printed with its own
  collection status (`no dotnet on PATH`, `no answer in 120 s` are instrument findings), and the notice was seen
  carrying §54's retirement correctly (`an absent log here is a property of the instrument`). `gates_added` now
  files `case_names` per launch gate after two edits this session consumed their own anchors — the second hid
  behind a compensating count (`EXP-AT`, §55). Numbers: 42 modules and `entry-assembly=yes winui=no
  names=PC5.dll` reproduced, `child cpu at the deadline: 453.125 ms` (twin `562.5`), `pid=9472` (twin `8468`),
  223,313 trace bytes for an eleventh run, `launch step parses: 624 lines, 3979 tokens`, `152064` bytes at
  `sha256 46AE823206577263` against the twin's `9649355241923889` — twenty-one outputs, twenty-one digests.
  `Ran 1511 tests OK (skipped=148)`; core 54 of 54 on both hosts. No launch observed, no marker from PC5, no
  application window, no guest; ceiling `application-builds (E1)`.
- **The control entered managed code, wrote nothing, and retired the log; the child had opened `PC5.dll`**:
  fourteenth run (`M23`, `M24`). Run `46256975019` at `a9c8a7c`, twin `46256970107`.
  `the positive control: built=ok run-exit=0, managed-entry marker yes, so DOTNET_LogFile on this runtime is void`
  — a retail `coreclr.dll` does not honour the variable, so six runs of `state=absent bytes=0` are measurements of
  an instrument that cannot fire, not evidence about PC5, and the startup-log witness is retired rather than
  quarantined (§51's calibration, run through). `what the child had opened: entry-assembly=yes winui=no
  names=PC5.dll` on both runners — the entry assembly is mapped, which is `coreclr_execute_assembly`'s work after
  `coreclr_initialize` returned, so `coreclr initialisation` is now `proven` on a load; `Microsoft.WinUI.dll`,
  `Microsoft.UI.Xaml.dll` and `PC5.Core.dll` are not mapped, and that absence counts because the pattern named them.
  The working diagnosis is thereby wrong in a useful direction: the stop is between the entry assembly being opened
  and the first WinUI type being needed, i.e. inside PC5's own managed startup path — not above PC5 in the SDK
  bootstrap. `managed entry point reached` stays `unknown`, because a mapped file is not a running thread.
  Instrument D was added for the one hypothesis left that fits fourteen created-parked-silent runs: a modal
  Windows Error Reporting dialog owned by another process — the child's `MainWindowTitle` and every titled
  top-level window in the session at the deadline, filed with `host_window_status` so `count=0` and `not attempted`
  stay different findings (`EXP-AS`, §54). A new gate refuses a `proven` `startup_sequence` row that cites a key no
  listed run filed, and it was checked by mutation. Numbers: `child cpu at the deadline: 703.125 ms` (twin
  `718.75`), `pid=1312` (twin `1616`), 42 modules, 223,313 trace bytes for a tenth run, `launch step parses: 589
  lines, 3764 tokens`, and `152064` bytes at `sha256 24B55575799991D4` against the twin's `D4BE6C1FFF102694` —
  nineteen outputs, nineteen digests. `Ran 1509 tests OK (skipped=148)`; core 54 of 54 on both hosts. No launch
  observed, no marker from PC5, no window, no guest; ceiling `application-builds (E1)`.
- **The flags turned out to be the host's, and the control had never compiled**: thirteenth run (`M23`, `M24`).
  Run `46253068873` at `0a97dc0`, twin `46253062810`. The module names came back — `loaded=hostfxr.dll,
  hostpolicy.dll,coreclr.dll,clrjit.dll, sdk=Microsoft.WindowsAppRuntime.Bootstrap.Net.dll,
  Microsoft.WindowsAppRuntime.Bootstrap.dll` — and they undo §52's reading: those are the bootstrap shims, which
  `hostpolicy` maps from `deps.json` before any managed code runs, so `WindowsAppRuntime=yes` records what the host
  resolved and not what PC5 did; and the absence of `Microsoft.WindowsAppRuntime.dll` or `Microsoft.UI.Xaml.dll`
  from the list proves nothing, because the patterns never asked for them. The snapshot now asks:
  `child_modules_entry_assembly`, `child_modules_winui_mapped`, `child_modules_entry_names`, printed as
  `what the child had opened:` — a mapped dependency is the host doing its job, a mapped `PC5.dll` is the runtime
  going looking for an entry point. The control answered `built=failed exit=1 exit=not run`: the fixture could not
  compile (top-level statements under a file-scoped namespace CS8803; `RuntimeInformation` with no
  `System.Runtime.InteropServices` CS0103), so the run read as an inconclusive measurement when the instrument had
  never been switched on; it is now explicit C# with declared usings, read locally by a test that stands in for the
  compiler this host lacks, and the notice says `built=… run-exit=… the build's own words: …` while a record whose
  instrument failed without its `control_build_tail` audits as incomplete (`EXP-AR`, §53). Numbers: 42 modules
  reproduced on both runners, `child cpu at the deadline: 468.75 ms` (twin `937.5`), `pid=8652` (twin `8988`),
  223,313 trace bytes for a ninth run, `launch step parses: 570 lines, 3657 tokens`, and `PC5.exe: 152064 bytes,
  sha256 2AACDB3AA43A6CCF` against its twin's `DCD12F2EA62AB46F` — seventeen outputs, seventeen digests. The
  `build` workflow's PR run `46253068857` at this commit was cancelled in its gate step while its push twin passed,
  which is recorded and not explained. `Ran 1504 tests OK (skipped=148)`; core 54 of 54 on both hosts. No launch
  observed, no marker, no window, no guest; ceiling `application-builds (E1)`.
- **A module list answered the question a log could not: `coreclr.dll` is in `PC5.exe`'s process**: twelfth run
  (`M23`, `M24`). Run `46251321443` at `91e4d36`, twin `46251317924`, with three instruments in the launch step at
  once: `the module snapshot taken from outside the child at its deadline: coreclr=yes hostfxr=yes hostpolicy=yes
  WindowsAppRuntime=yes total=42 status=ok` — identical on both runners, `status=ok` rather than an access failure.
  The boundary moves from "hostfxr never launched the runtime" to "the runtime is mapped into the process and the
  stop is at or after its initialisation, with the Windows App SDK's native side already present", and the
  startup-log witness (`state=absent bytes=0` on four runs) is superseded rather than repaired, because reading a
  process's images asks nothing of the code inside it. `record.json` gains `startup_sequence` — twelve stages, each
  with the key that decides it: seven `proven` (creation, image mapping, hostfxr, framework and TPA resolution,
  hostpolicy, the `coreclr.dll` load, a Windows App SDK module), three `unknown` (`coreclr` initialisation, managed
  entry point, window), application initialisation `not reached on the evidence available`, clean shutdown `no` — and
  no stage promoted because a later-looking string appeared. Instrument A failed informatively-but-not-informingly:
  `managed-entry marker not looked` with its `control_project_build`/`control_exit` fields filed and unprinted, so
  an instrument that could not report its own failure was indistinguishable from a subject that did nothing; the
  notice now leads with `built=<status> exit=<code>`, the module names are filed beside the flags,
  `build/pc5-home` is uploaded with the artifacts, and `MEASUREMENT_KEYS` refuses a blank `child_modules_status` or
  `control_log_instrument` (`EXP-AP`, `EXP-AQ`, §52). Numbers: `launch step parses: 559 lines, 3573 tokens`,
  `child cpu at the deadline: 812.5 ms` (twin `796.875`), `pid=1332` (twin `9180`), 223,313 trace bytes for an
  eighth run, and `PC5.exe: 152064 bytes, sha256 10BFFFF61E21AE3D` against its twin's `B7A77DC6458A0B68` — fifteen
  measured outputs, fifteen digests. `Ran 1502 tests OK (skipped=148)`; core 54 of 54 on both hosts. No launch
  observed, no marker, no window, no guest; ceiling `application-builds (E1)`.
- **The runtime was asked for a log and wrote nothing, and the record refuses to over-read it**: eleventh run
  (`M23`, `M24`). Run `46249003046` at `d96144e`, twin `46248998558`: `launch step parses: 336 lines, 2007 tokens`,
  and the witness installed one commit earlier answered on both runners — `CoreCLR's own startup log: 0 bytes,
  SDK/load-error lines: none, last: 'no log' — the runtime was never launched, so the wait is inside hostfxr`. That
  is the first statement about the handover that does not rest on how a host phrases itself, and it is held to the
  measured fact: no positive control has run, so a retail `coreclr.dll` that ignores `DOTNET_LogFile` would look
  identical, and `0 bytes` cannot tell an absent file from an empty one because the step's `coreclr log: exists=…`
  notice was one of four tail notices the annotation channel lost again (`EXP-AO`, `EXP-AM`). §50's relabelled
  clause executed as written: the `managed` count is still 8 and is now printed as a loose count, and the TPA
  predicate — computed from the assembly-list line alone — answered `yes` on both runs. The reproduction is the
  strongest line in the record: 223,313 trace bytes for a sixth run, and the quoted SDK clause byte-identical at
  1,157 characters across five notices from five processes and five different binaries, while
  `Property HOST_RUNTIME_CONTRACT` differs in every one. `child cpu at the deadline: 734.375 ms` (twin `609.375`),
  `process created=True pid=8364` (twin `pid=7376`), and `PC5.exe` at 152064 bytes with digest `8689DB46EDDDD07D`
  against its twin's `B678463ECE8294D5` — thirteen measured outputs, thirteen digests. Next: the control,
  `coreclr_log_exists`, and a module list taken from the child at the deadline, which measures the handover without
  asking the runtime's permission. `Ran 1497 tests OK (skipped=148)`; core 54 of 54 on both hosts. No launch
  observed, no marker, no window, no guest; ceiling `application-builds (E1)`.
- **Hostfxr finished its own work for the fourth identical byte count, a probe was retired for saying more than its
  pattern could see, and one commit built two different binaries**: tenth run (`M23`, `M24`). Run `46246196080` at
  `1449566`, gate green (`launch step parses: 290 lines, 1717 tokens`): hostfxr processed `[Microsoft.WindowsAppSDK,
  1.6.240829007, runtimes/win-x64/native/Microsoft.WindowsAppRuntime.Bootstrap.dll]`, matched that DLL in the deps
  directory and printed `Property TRUSTED_PLATFORM_ASSEMBLIES = …` (which contains this build's
  `Microsoft.WinUI.dll`) before its breadcrumb block — at 223313 bytes, as in the three runs before it, from four
  different processes. `child cpu at the deadline: 765.625 ms` on the PR run, `734.375 ms` on its twin. The probe
  this commit installed to answer "was managed code entered" failed usefully: `managed lines in the trace: 8, WinUI
  named: yes` counted the host's assembly-list dump, the longest line in the file, so the notice now calls itself a
  loose count, quotes its match, and the handover moved to `DOTNET_LogFile` (CoreCLR cannot write a startup log
  before it is started), filed as four record keys and never yet executed. The twin is what made this run worth
  reading twice: same commit `1449566`, same 152,064-byte `PC5.exe`, **different digests** (`5C616DD6165BFBB7` against
  `8008AB01B2982506`), and traces that part at offset 150 over a per-process `HOST_RUNTIME_CONTRACT` address — so
  what is deterministic is the stopping point, not the bytes, and a digest identifies an output rather than a
  commit (`EXP-AM` for the notice channel, `EXP-AN` for the probe). Tests hold both: `LaunchEvidenceTests` pins the
  pattern-to-claim tie and the refusal phrases; `LaunchRecordTests` requires a zero-byte runtime log to be read as
  "the wait is inside hostfxr", never as a verdict on PC5. `Ran 1497 tests OK (skipped=148)`; core 54 of 54 on both
  hosts. No launch observed, no marker, no window, no guest; ceiling `application-builds (E1)`.
- **The loader found the runtime and the child parked anyway**: the eighth run, a retired explanation, and a
  channel property measured twice (`M23`, `M24`). Run `46242258185` at `921041d` came back with the gate green
  (`launch step parses: 244 lines, 1384 tokens`) and the recorder's notice carrying hostfxr's own words: `the
  .NET host wrote 223313 bytes of COREHOST_TRACE`, its tail naming `CoreCLR path =
  '…\Microsoft.NETCore.App\8.0.34\coreclr.dll'` before the 300-character slice cut it — so "the apphost could
  not find a runtime" is retired by the loader's log, not by inference, and nothing after that point is claimed.
  `child cpu at the deadline` read 62.5 ms and then 546.875 ms across the same 300 s bound with the same
  outcome, which is what makes it a discriminator between parked and working rather than a measurement of time.
  The step's two tail notices went missing on this run exactly as they did on the last one (`EXP-AK`), so the
  next fact is filed rather than printed: the trace's SDK probe lines are now grep-ed out into
  `corehost_sdk_lines` and the recorder quotes 1200 characters instead of 300. Eighth `PC5.exe`, same size,
  eighth digest (`4FFC6DB65131B88E`, run `46242258185`); core 54 of 54; suite `Ran 1494 tests OK
  (skipped=148)`. No launch observed, no marker line, no guest; ceiling `application-builds (E1)`.
- **62.5 milliseconds, and the first sentence about PC5 rather than about CI**: the seventh run, a decided
  question, and a channel that lost two lines (`M23`, `M24`). Run `46240557562` at `48afc6f`: parse gate green
  (`launch step parses: 201 lines, 1185 tokens`), then `process created=True pid=2336 timedOut=True`,
  `child cpu at the deadline: 62.5 ms`, `child stdout chars: 0`, and no `pc5.log` at `PC5_HOME`, at
  `%LOCALAPPDATA%\PC5\logs`, at `%APPDATA%\PC5\logs` or beside the executable. That decides both readings the
  previous run had left open: a child that used 62 ms across 300 s was parked rather than working, and a child
  that left no log anywhere PC5 would write one never reached the statement that opens its log — so the stop is
  above PC5's own code, while *what it waits on* remains unmeasured and unguessed. The next witness is the .NET
  host itself: `COREHOST_TRACE`/`COREHOST_TRACEFILE` on the child, its size and tail filed into the record and
  quoted into the recorder's notice (installed after that run, never executed). Two of the step's notices did
  not arrive at all, though the code that printed them demonstrably ran — cause not established — so the record
  audit moved into `tools/app_evidence.py`, where it is testable and its notice survives, and its key list is now
  checked against both files it describes after a from-memory version invented two keys. Suite: `Ran 1492 tests
  OK (skipped=148)`. Still no launch observed, no marker line, no guest; ceiling `application-builds (E1)`.
- **The launch step ran, the process existed, and PC5 said nothing**: the first hosted execution, plus a lesson
  about notices that print nothing (`M23`, `M24`). Run `46238536254` at `3fabb5e` came back with the parse gate
  **green** (`launch step parses: 149 lines, 867 tokens`) and the launch step **red as a measurement**:
  `start threw:` empty, `process created=True pid=3952 exit= timedOut=True`, `child stdout chars: 0`, no log at
  the `PC5_HOME` the step had set, and `tools/app_evidence.py` filing `launch record: failed: the launch step
  hit its timeout` from the step's own JSON — the first end-to-end working of the channel that replaced the
  unreachable artifact. The step had, until this commit, looked in one directory only, so the silence cannot yet
  be blamed on PC5: `Pc5Paths.Root()` honours `PC5_HOME` only when the child can see it, and the fallback roots
  are now searched and reported. Two more changes came out of reading that run: the recorder no longer lets a
  timeout unsay a marker (`initialized` is what the application printed, `state` is what the run did, so
  `initialized: true` beside `state: failed` is expressible), and the step audits its own record before filing it
  — because `bytes=` had printed no number at all, `$((if …))` being nothing in PowerShell. Suite: `Ran 1488
  tests OK (skipped=148)`. No launch has been observed, no guest ran, and the ceiling stays
  `application-builds (E1)`; `EXP-AJ`, `EXP-AI`, `EXP-AH` and §47 carry the reasoning.
- **The parse gate found the real cause, and it was a list**: five runs of launch silence, four defects (`M23`, `M24`). Run `46237827081` at `7fc3cdb` went `Build PC5.exe` green, core tests green at 54 of 54, deliverable green — a fifth build at 152,064 bytes with a fifth distinct digest (`B55A23FC52D9ADCF…B5921C0`) — and the new `Parse the launch step before letting it run` step **red** with three annotated errors: `launch step parse error at line 19 column 37 / line 90 column 25 / line 140 column 31: Variable reference is not valid. ':' was not followed by a valid variable name character. Consider using ${} to delimit the name.` The launch step reported `skipped` beside them, which is the first honest verdict it has ever produced. The cause was not the backtick alone: three message strings interpolated `$exePathFile:`, `$log:` and `$out:` inside double quotes, and PowerShell reads a colon after a name as the opening of a scope-qualified reference, so the parse aborted and the step — with all its instrumentation — never started. Fix: braces around the three interpolations, plus a local lint for the class that flags all three shapes and stays quiet on `$env:VAR` and the `::notice title=$label::` idiom (both directions probed by mutation, 3 cases). `EXP-AI`, `docs/evidence/2026-11-29-app-launch/`. Suite: 1484 OK (148 skipped). No launch has been observed: PC5 has been started zero times under measurement, and the ceiling stays `application-builds (E1)`.
- **Four silent red launch steps, and the character that caused them** (`M23`, `M24`). Run `46235456801` at `1663de9`: `Build PC5.exe` **green** with the headless path and the blocking `RunSelfCheck()` compiled in — the first hosted proof that this C# builds — `Test the core on Windows` green at 54 of 54, and `PC5.exe` measured again at 152,064 bytes with a fourth different digest (`832EBF10A4C5C251…702FC2`). The launch step failed *again* with one annotation, although its first statement files a notice and its result file was written before every guard: the script never started. PowerShell's backtick escapes a character and does not quote a string, so `-like ```*pc5.selfcheck.result ok*``` aborted the parse and discarded the whole step — including the instrumentation added to explain it. Operands are single-quoted now, and a new step runs the launch step's own script through the runner's `Language.Parser::ParseInput`, annotating every error and failing the job, so a step can no longer be silent for this reason. `EXP-AH`, `docs/evidence/2026-11-29-app-launch/`, `tests/test_pc5_app_structure.py::LaunchEvidenceTests` (10 cases; 9 new mutations of the gate, all caught, on top of the 36-case campaign in which 3 same-class misses remain and are named). Suite: 1483 OK (148 skipped). The launch itself is still unobserved and the ceiling stays `application-builds (E1)`.
- **`PC5.exe` compiled with the headless path, and the launch step's first failure taught two lessons** (`M23`, `M24`). Run `46209871954` at `867c0ca`: `Build PC5.exe` **green** — `AllowUnsafeBlocks` was the right call, and the reasoning plus its limits are filed in `PC5.App.csproj` — `Test the core on Windows` green at 54 of 54, and the deliverable asserted with its **full digest** (`sha256 1AD3B09245ADC2CB96F16B964E3B7420968AFC8CAC5473E5FD54EA79E5DFD9E1`, 152,064 bytes). That is the third build at that size with a different digest, which is why size is never read as identity here. The launch step went **red** and annotated one line, because it printed its knowledge into the unreachable log body and wrote its result file *after* its guards. Both halves were fixed: PC5's headless path now runs synchronously so the process cannot exit before its marker is written, and the step files every fact through a `Say` helper that annotates as it prints, with the record written first and read back. `EXP-AF`, `docs/evidence/2026-11-29-app-launch/`, `tests/test_pc5_app_structure.py::LaunchEvidenceTests` (8 cases, checked against 27 mutations of the step and `App.xaml.cs`, 24 caught; the 3 missed reword a guard's annotation while keeping its `-Bad` and its `exit 1`, so they change what a reader sees and not whether the step can fail). Suite: 1481 OK (148 skipped).
- **The Windows job now launches `PC5.exe`, and can tell two failures apart** (`M23`, `M24`). `PC5.exe --diagnostics` runs `Pc5.App.Diagnostics.StartupSelfCheck`, which composes the shipped `HostComposition` — log, settings, service registry, test backend, Windows capability probe — without touching XAML, writes `pc5.selfcheck.result ok` into PC5's own log, and exits 0 / 4 / 3. The CI step records `process created` and `application initialized` as separate columns, requires the marker (an exit code alone cannot distinguish `exited 0` from `killed after 300 s`), caps the wait at 300 s with a `Kill`, treats a timeout as a failure, and writes `window_shown=$false` because a runner has no interactive desktop; `tools/app_evidence.py` refuses any record that claims otherwise. `Confirm the deliverable` now files the **full** 64-hex SHA-256 alongside the 16-hex prefix and passes it to the record, since two builds of this project have already shared a size while differing in hash. The ceiling stays `application-builds (E1)`. The first hosted attempt, run `46207792409` at `691bdf8`, is **red at `Build PC5.exe`** — nine `CS0227 Unsafe code may only appear if compiling with /unsafe`, annotated against `.github` because an unresolved `file=` re-anchors to the workflow (`EXP-AD`) — while `Test the core on Windows` stayed green at 54 of 54 and both the deliverable and launch steps correctly reported `skipped`. No cause was claimed at the time, because the compiler's words arrived and its address did not: MSBuild's console logger wraps a long diagnostic, and the half carrying the file name matched no pattern. The channel was fixed before the code was — `tools/app_evidence.py` now folds the wrapped lines into logical ones and files the compiler's sentence as `build_diagnostics`, from the record step, which runs on `always()`. Two rules came with it: a build that prints errors can no longer record a `passed` dimension even when its tests are green (the tally stays verbatim in `status_reason`, because it is also true), and a clean log cannot lift a red tally; an absent log is `build_log_found: false`, never a defect and never a pass. Only then was a remedy applied: `AllowUnsafeBlocks` for `PC5.App` alone, the documented setting for a WinUI 3 project whose generated projection sources contain `unsafe`, and scoped away from `PC5.Core`, which has none (`EXP-AE`, `tests/test_app_evidence.py::BuildLogTests`). `EXP-AC`, `docs/evidence/2026-11-29-app-launch/`, `tests/test_pc5_app_structure.py::LaunchEvidenceTests`, `tests/test_app_evidence.py::LaunchRecordTests`.
- **The Windows job now launches `PC5.exe`, and can tell two failures apart** (`M23`, `M24`). `PC5.exe --diagnostics` runs `Pc5.App.Diagnostics.StartupSelfCheck`, which composes the shipped `HostComposition` — log, settings, service registry, test backend, Windows capability probe — without touching XAML, writes `pc5.selfcheck.result ok` into PC5's own log, and exits 0 / 4 / 3. The CI step records `process created` and `application initialized` as separate columns, requires the marker (an exit code alone cannot distinguish `exited 0` from `killed after 300 s`), caps the wait at 300 s with a `Kill`, treats a timeout as a failure, and writes `window_shown=$false` because a runner has no interactive desktop; `tools/app_evidence.py` refuses any record that claims otherwise. `Confirm the deliverable` now files the **full** 64-hex SHA-256 alongside the 16-hex prefix and passes it to the record, since two builds of this project have already shared a size while differing in hash. The ceiling stays `application-builds (E1)`. Not yet: any hosted run of this path — the C# is uncompiled until the next `windows app` run says otherwise. `EXP-AC`, `docs/evidence/2026-11-29-app-launch/`, `tests/test_pc5_app_structure.py::LaunchEvidenceTests`, `tests/test_app_evidence.py::LaunchRecordTests`.
- The Windows record in `docs/evidence/2026-11-28-app-windows-build/` is now keyed to `f24f471`: `54 of 54`
  on both hosts, `Build PC5.exe` green, and `PC5.exe: 152064 bytes, sha256 0D5088735EFED696`. The previous
  build at `9876f72` is kept beside it — same size, different hash, because the linked `ServiceRegistry.cs`
  changed — with an explicit note that no reproducibility claim is made: byte-identical output has not been
  measured, and equal file size would not have proved it if it had. `EXP-AB` records the run; the record's
  own `not_proven` list gained the reproducibility line so the gap is in the machine-readable half too.
- `tools/docs_check.py` — a table-shape rule, added because the file's other rules are all indifferent
  to a pipe. It reports a row whose cell count disagrees with its own delimiter row (in *both* readings:
  raw, and with code spans removed) and a row that lost its closing `|`, and it stays quiet inside
  generated blocks and under `evidence/`. Seven tests in `tests/test_docs_check.py` pin it, including
  the two tolerances and the reason for each: a `|` inside quoted tool output (`usability=ok|unsupported`
  in `docs/ARCHITECTURE.md`) is a GitHub rendering quirk whose fix would stop a quote being verbatim,
  and a dated findings record must not be repaired by inventing a cell.
- `app/tests/PC5.Core.Tests/ServiceRegistryTests.cs` — the assertion M24 names and this repository did
  not have. `ServiceRegistry.Register<T>` has always refused a second owner for a contract
  (`Pc5Exception`, `Category.Internal`, a next step that says which registration to remove), and
  nothing tested it: the only check was a Python gate over `App.xaml.cs`, which can see whether the
  composition root registers a contract twice but not whether the registry would catch it. Four cases
  now pin the refusal, that first-registration-wins is *first* rather than *last*, that
  `TryResolve` agrees with `Resolve` instead of encoding a second policy, and that a null service is
  refused before it can become a silent owner. It cannot be compiled here (no `dotnet`), so the next
  hosted run is the check, and the failure mode is bounded: a C# error in this file reddens the two
  *test* steps and leaves `Build PC5.exe` green.
- `docs/evidence/2026-11-28-app-windows-build/` — the hosted record behind this branch's first green
  Windows job, filed as a prose README plus `record.json`: the executable's name, byte length and hash
  prefix (`PC5.exe: 152064 bytes, sha256 93702DE9C9606B79`), 50/50 tests on `windows-latest`, the
  toolchain the run actually used (`MSBuild.exe` from Visual Studio 18, `MSBuildExtensionsPath` inside
  SDK `8.0.428`, both PRI properties empty), each requirement marked `verified` / `partial` /
  `unverified` with the command that returns it, and an explicit `not_proven` list. `M23`'s
  `evidence[]` now points at it.
- `docs/EXPERIMENTS.md` `EXP-X` — the row that separates "the build step is green" from "the file
  exists", with the annotation that settles the second and the reason the first could not: existence was
  unprovable one commit earlier because the checking step could not fail.
- Two gates over that record (`tests/test_pc5_app_structure.py`): `APP_WINDOWS_EVIDENCE()` extends the
  PlayStation-claim ban to the evidence directory, and
  `test_the_windows_record_agrees_with_itself_and_does_not_overclaim` requires the JSON and the prose to
  carry the same numbers, forbids a `verified` row sourced from "no run", and pins the ceiling at E1 and
  the outcome at `partial`. Both proved by injection: a planted claim sentence and a byte count of 999
  each reddened a test, and the module reads `Ran 33 tests … OK` after restoring both files.
- `Build PC5.exe` has succeeded on a Windows runner for the first time in this branch's history
  (run `46160858859` at `e1ef973`: all thirteen steps of `app-windows` green, `core-portable` and
  `structure-gates` green on the same commit, `Test the core on Windows` green in its sixth run).
  `docs/EXPERIMENTS.md` `EXP-W` carries the verdict and, more usefully, what a green build step does
  *not* certify.
- The Windows deliverable step files `PC5.exe`'s byte length and hash as an annotation, and the
  evidence-record step files its own headline numbers, because both facts otherwise live only in a
  log body and an artifact this sandbox cannot fetch: the run's `pc5-app-windows` artifact exists at
  10,234,414 bytes and `…/actions/artifacts/15270295453/zip` answers 302 to
  `productionresultssa18.blob.core.windows.net`, where the TLS handshake fails.
- Two gates that read the workflow instead of trusting it (`tests/test_ci_annotations.py`):
  `test_the_app_builds_with_a_discovered_msbuild_not_a_hardcoded_one` requires the `Build PC5.exe`
  step to take its MSBuild from the discovery step's output, not to call `dotnet build` on
  `PC5.App`, to fail with a `::error::` naming the missing toolset when nothing is discovered, and
  to end on the tool's own `$status`; `test_no_host_path_is_baked_into_the_project` forbids a
  `Program Files` literal anywhere under `app/`. Both were proved by re-introducing the violation.
  The first also caught a regression in this branch's own tooling: a later insertion had silently
  *replaced* the earlier `PublishProfile` gate, so the workflow had been checked by one fewer test
  than its history claimed.
- `docs/EXPERIMENTS.md` `EXP-V` — the runner interrogation that answered its own question:
  `MSBuildExtensionsPath = C:\Program Files\dotnet\sdk\8.0.428\`, `VisualStudioVersion = 17.0`,
  `PriToolsPath` and `AppxPackageDir` both empty, and exactly one
  `Microsoft.Build.Packaging.Pri.Tasks.dll` on the image, under the Visual Studio 18 tree.
- `docs/SECURITY.md` §5b — the Windows application's host surface, stated as written rather
  than observed: settings file, log file, the single read-only registry key, `WinHvPlatform.dll`
  loadability, packaging, and the two rules that bind anything added under `app/`.
- `CONTRIBUTING.md` — "Working on the Windows application (`app/`)": the four commands, the
  core/shell boundary as a rule, the backend ceiling declaration, and the sentence that
  nothing under `app/` may be called working on Windows from a Linux build.
- `docs/TRANSFORMATION_BASELINE.md` §12 — a dated follow-up on the debt register, appended
  rather than edited into §5, because a baseline that rewrites itself stops being a baseline.
- `docs/TRANSFORMATION_BASELINE.md` (`2e5d39f`) — the frozen measurement of `main` at
  `9b20228`: inventory, what works with its evidence, roadmap states, and debt `D-1`…`D-10`.
- `docs/research/PS5_FIRMWARE_AND_PUP.md` (`2e5d39f`) — the firmware input measured as a
  135-byte Git LFS pointer with no object behind it, plus the public format reports with
  reliability tiers and the owner's verification procedure.
- `docs/architecture/EXECUTION_FEASIBILITY.md` (`2e5d39f`) — path verdicts for genuine
  execution, with the 2026 field evidence and the legal line.
- `docs/architecture/ARCHITECTURE_DECISION_RECORD.md` (`2e5d39f`) — ADR-028…ADR-035,
  continuing `docs/TECHNICAL_DECISIONS.md`.
- `app/` (31 files) — the Windows application tree: `PC5.Core` (lifecycle state machine,
  settings store, file log, capability model, execution contracts with the E0–E6 ladder,
  firmware-integrity probe, service registry, build-info ceiling), `PC5.App` (WinUI 3 shell
  whose window holds no policy, Windows-only host probe, composition root), and
  `PC5.Core.Tests` (behaviour tests). Source exists; it has **not** been compiled, because this
  environment has no .NET SDK — see the `Windows application` row of `docs/PROGRESS.md`.
- `.github/workflows/windows-app.yml` — the `app` evidence dimension: portable core build +
  tests on Linux, Windows build + MSIX packaging + hashes on `windows-latest`, artifacts
  uploaded, limitations printed. It cannot write to the repository (`contents: read`).
- `tools/app_evidence.py` + `tests/test_app_evidence.py` — derives the app dimension's
  evidence record from a TRX file; refuses `passed` over zero executed tests; cannot be
  talked into a guest-execution claim. 8 tests pass on this host.
- `tests/test_pc5_app_structure.py` — the boundary, naming and claim gates for `app/` that run
  without a .NET toolchain (20 tests).
- `docs/engineering/WINDOWS_VALIDATION.md`, `docs/research/VIRTUALIZATION_BACKENDS.md`,
  `docs/audit/COMPONENT_INVENTORY.md`, `docs/PRODUCT_VISION.md`, `docs/PROGRESS.md`,
  `docs/EXPERIMENTS.md`, `docs/AGENT_HANDOFF.md`, `app/README.md`, `AGENTS.md` — governance,
  the owner-executable Windows procedure, the component inventory with a reusability verdict
  per component, and the M2 backend comparison.
- `docs/architecture/roadmap.json` — workstream `WS14` (the Windows host application), the
  role `application-engineer`, and milestones **`M22`–`M29`** carrying the owner's directive
  `M0`–`M7` (ADR-036). Published scope moved **down** from 26.7 % to 23.4 % because eight
  milestones of undeclared-until-now work entered the denominator.
- `tools/completion.py` — `app_summary()`: the README's new **Windows application** row, read
  from `docs/evidence/app/*.json` and printed as "no record filed" while none exists, so the
  application dimension is visible as an absence instead of being inferred from the legacy row.
- `tools/completion.py` — `tag_facts()` and `publication_facts()`: release state is now
  *derived* from the filed CI record and the tag store, with `unknown` when neither speaks
  (closes debt D-6).
- `tools/guest_image.py` — three things that make the builder usable on a host that is not the one whose
  kernel it was told to copy: `--cc` is split by `compiler_command()` (non-POSIX `shlex`, so backslashes in a
  Windows path survive and `--cc "zig cc -target x86_64-linux-musl"` is one command rather than a program plus
  arguments the operating system never hears about), `--kernel-origin` replaces `kernel.origin` verbatim for the
  case where the kernel was downloaded instead of found in `/boot`, and `host_identity()` falls back to
  `platform.uname()` *labelled as such* when the host has no `uname(1)`. `os.getuid` is reached through
  `getattr` inside the unreadable-kernel refusal, and `init.compiler` records the command line that produced the
  payload. Four new gates in `tests/test_guest_image.py` (12 cases → 16), one of which pins the default origin
  sentence byte for byte because three documents quote it.
- `.github/workflows/windows-app.yml` — a fifth job, **`app-guest-boot`**, which is the repository's only answer
  in waiting to the question RUN 29 left open: does `PC5.exe` itself start a guest, observe its completion line,
  hold the session and stop it? It depends on `app-windows`, re-derives `PC5.exe`'s SHA-256 from the downloaded
  artifact and refuses unless that digest appears in the packaging job's own `app-hashes.txt`, provisions QEMU /
  a third-party Alpine netboot kernel / a cross-compiler (refusing, not skipping, when any one of the three is
  unavailable), builds the guest image with `tools/guest_image.py --kernel-origin`, and then runs the shipped
  launcher **three times** — the negative control on the shipped `test-backend`, the negative control on a builder
  record whose `kernel.kind` names PS5 material, and the positive run — before judging its own verdict out of
  each run's `pc5.log`, its serial file and its `PC5_HOME/reports` JSON. `on.push.paths` and
  `on.pull_request.paths` gained `tools/guest_image.py` and `tools/guest_init.c`, because the job runs both and a
  change to either must be able to redden it. It has never run; nothing it will report is claimed here.

### Changed
- **Main's two red cases, measured where main actually runs** (§125). `origin/main` at `9b20228ed` was checked
  out into a shared clone and its gates executed: `Ran 1360 tests in 135.456s`, `FAILED (failures=2,
  skipped=148)`, and `make check` aborting in the `suite` leg so that docs, citations, presentation and brand
  never run on main at all — though all four pass when run directly (`DOCS OK: 84 Markdown files, 48 make
  targets`, `CITATIONS OK: 263`, presentation and brand current). The two failures are
  `AlwaysSucceedsTests.test_exit_zero_when_a_log_is_unreadable` and
  `test_a_truncated_log_is_distinguished_from_an_absent_one`: at that head `tools/ci_report.py` pastes the raw
  output of `python3 -c 'import unicorn'` into its `### runner environment` block, and where the package is
  absent that output is a `Traceback (most recent call last)`, which the report's own test forbids. One file
  accounts for all of it — main's tests with this branch's `ci_report` are `Ran 33 tests … OK (skipped=9)` — so
  main is red because `6a83af9`/`9dc51a9` have not reached it, not because of anything main does differently.
  The hosted half is the part a reader gets wrong: main's most recent `build` run is `46102447128` at
  `a79df489e`, and every one of its ten newest runs is a `skipped` `refresh the progress dashboard`, so the
  README's `Hosted CI … SUCCESS at a79df48` line is true about a predecessor of main and says nothing about
  main. Its arithmetic closes too: `1360 + 22 = 1382`, the hosted figure the README quotes, so the red is not a
  moved total. The table also records that main is an ancestor of this branch (211 commits, fast-forwardable)
  and that neither §123's single pointer grammar nor §124's `cancel-in-progress: false` has reached it.
- **The xUnit tally for a green run, and the two counters that were typed instead of regenerated** (§121, §122).
  `check-runs/<job>/annotations` returns an application run's per-case sentence for jobs that concluded
  `success`, so the record can now quote `212 of 212` at `83e1180d6`/`52cfd605f` and `214 of 214 … 0 failed` at
  `1faa85421`/`3c677c077`/`91fae4494` as readings rather than inferences — and the `+2` is exactly the two
  `FirmwareArtifactTests` cases the pointer-contradiction refusal added, which is the strongest form of that
  claim available from this side of the egress line. Entry 99 and Entry 100 file the four runs behind those
  readings, the 54th bundle (`8e181a39c`, `docs/evidence/real-guest/91fae4494/`, committed while its own host
  suite was mid-walk), the `action_required` pair the bot's filing commit produced, and the two
  `build and verify` jobs, which concluded `failure` on a case this repository wrote for itself; the record's closing line now reads 139 PR runs, 86 push twins,
  2 dispatched, 227 entries, 20 marker rows across 17 heads and 28 process-creation rows across 26, recomputed
  by `test_the_readmes_closing_count_line_is_recomputed_not_remembered` rather than typed — the failure §121
  records about its own sentence, in the entry whose subject is counting.
- **The runs between two campaigns are now in the record, including the ones that decided nothing** (§115).
  `docs/evidence/2026-11-29-app-launch/record.json` gained thirteen rows covering `3983a5b40`, `9f29bd9ad`,
  `2417581c2`, `6bfbcb218` and `e1a09aa50`: four `cancelled` by the branch's concurrency group, four
  `action_required` with zero jobs, five that concluded — among them `46688499010`, whose `Ran 1773 tests in
  456.711s` / `OK (skipped=13)` and 48th bundle (11 of 11, `e2_earned: true`) are the evidence Campaign 30
  left unread and Campaign 31 inherits. The pull-request twin `46688516309` reached the same test count and
  came back with its filing job **skipped**, one bundle per head: the reason a count of green jobs and a count
  of bundles are different numbers here, said before anyone needs to notice. Entry 90's addendum, which had
  to call `46686031071` `in_progress`, is left as written and corrected in Entry 91 rather than edited.
  `docs/architecture/PS5_BOOT_DEPENDENCIES.{json,md}` carries 12 components over the 11 numbered steps of
  `docs/playstation/BOOT_FEASIBILITY.md`, each with the eight attributes the campaign specified, and the CPU,
  memory, GPU and storage rows carry a capability block whose fourth key is `forbidden_inference`. It is
  generated by `tools/boot_dependencies.py`, mirrored by 10 cases in `BootDependencyMapTests`, and three of
  those clauses do the work: evidence paths must exist, a row needing console silicon *and* a Sony secret may
  not be `lawfully_reproducible: yes`, and a key walk against `{totals, score, percent, percentage, progress,
  completion, summary}` refuses the file any aggregate.
- **Three ceiling sentences, now one string in two grammars, plus the map that refuses to guess** (§112, Entry 86).
  `tools/pup_format.py` gained `CEILING`, a verdict→sentence lookup applied by a wrapper, so a verdict added without
  its ceiling raises `KeyError` instead of shipping a clean-looking report, and the CLI prints
  `does not prove: …` because a warning that lives only in JSON is a warning nobody reads. `PupContainer.cs` names the
  same three strings as constants. `CeilingTests` (5 cases) proves each sentence is *reached* by a file that prints it
  and that both `Absent` flavours bound themselves as "not read"; `test_the_ceiling_sentences_are_one_string_in_two_grammars`
  reads the Python side with `ast.literal_eval`, the C# side with a regex over the `const` declarations, and compares
  the **values** — one drifted word is now a local red, not a hosted one eight minutes later. Four mutations, four
  catches, and one of the gates had to be strengthened first: its companion assertion counted `NotProven = Ceiling`,
  which stayed green through exactly the regression it named, because the pointer branch's ceiling is also a `Ceiling…`
  constant. `docs/architecture/COMPATIBILITY_READINESS.json` gained the two inference pairs this head makes
  reachable — 199/200 ≠ correct-about-firmware, and a green `build` alongside a red `windows app` ≠ a contradiction to
  resolve by picking the greener half — and `docs/research/PUP_FORMAT_FINDINGS.md` records that its own §7 claim
  ("every report carries it") had been written from intention rather than from a grep of both files.

- **What the store actually said, measured with a control instead of asked for an echo** (§111,
  `docs/evidence/2026-12-01-pup-identity/record.json`). This repository has three dated rows about whether the LFS
  object behind `PS5UPDATE.PUP` exists, and each read one signal: whether `actions.download` appeared. That signal
  cannot distinguish a server that looked the size up from one that repeated the size it was given, so
  `tools/pup_identity.py --probe-store` now asks three questions: declared oid at declared size → `200` with
  `actions.download` and no `error`; the same oid one byte larger → `422 Object 42ea0e5a… is not 1 bytes`; an oid
  that cannot exist → `404 Object does not exist on the server`. The middle answer is the finding — an endpoint that
  corrects a wrong size consulted its own record — so the object's existence and its `1423697408` bytes are now
  *attested by the store*, recorded as `size_attested_by_store: true` and decided by a pure function
  (`attestation()`, with its own case) so that no cooperative server is needed to test the rule. Slug
  capitalisation is irrelevant: `SpicyBadran/PC5.git` and `SpicyBadran/pc5.git` answer identically, which retires
  the hypothesis that an earlier 404-vs-200 disagreement was a URL typo. What has **not** changed is the half this
  project kept having to relearn: no payload byte has been read here, the presigned href's origin is outside the
  sandbox's egress, `git-lfs` is not installed, `.git/lfs` does not exist, and the record carries
  `payload_availability` naming that blocker instead of leaving it to be inferred. The URL itself is dropped inside
  `store_facts()` — a pure projection with a hostile-input case — and the committed file was grepped for the blob
  host and for `Authorization` before it was staged. `docs/PS5_SYSTEM_SOFTWARE_TARGET.md` gains a fourth dated row;
  `docs/research/PS5_FIRMWARE_AND_PUP.md` gains the instrument that explains why the first three could all be true.
- **The two roadmap rows whose blockers had gone stale, re-measured instead of quietly edited** (§111).
  M27's blocker read *"stays research until the bytes exist in the store"*; the bytes do exist in the store, so the
  blocker is now stated as what it is — this host's egress plus the owner's retrieval decision, not a missing
  object — and two of its four acceptance clauses are recorded as moved by shipped mechanism rather than prose.
  M25 gained the two documents that hold its first and fourth clauses (the graded ledger, the findings page that
  keeps a contradiction unresolved on purpose) and the machine record that holds its second. Both rows now list
  `PupContainer.cs`, `PupContainerTests.cs` and the cross-language fixture, and both say in their own notes that the
  C# is unverified on the host that wrote it. `updated` moved to 2026-12-01 and every derived block was regenerated rather than retyped — the figures in
  `README.md` and `docs/ABOUT.md` by `make presentation`, and the milestone block in
  `docs/architecture/PC5_MILESTONE_GRAPH.md` by `tools/roadmap.py sync`, which is the one the suite's
  `test_architecture.py` compares against the data and which this cycle's first pass forgot.

- **The observation behind a job budget grew a second reading, and the gate that holds the budget grew a wider
  eye** (§110, Entry 84). `tests/test_completion.py::WorkflowStructureTests` took its durations from the one line
  carrying `observed job time:`, so a measurement written on the next comment line was prose with no constraint on
  it; it now scans the whole comment block and refuses an observation reduced to a single reading. That matters
  because the block gained its second trigger: the push twin of `768ec8895` took **31m51s** for the job its
  pull-request twin cleared in **24m48s**, so the 40-minute budget is now held against a slowest reading of 31m51s
  plus the five-minute margin, with 8m09s to spare on the run that produced it. Mutation-proven in both directions:
  `timeout-minutes: 30` and `36` are red, `37` and `40` green, `45m9s` added on a later comment line is red at 40,
  and a lone quoted duration is red. `build.yml` gained no other change, and no evidence rung: a budget that stops a
  verdict being cancelled is a property of the harness, not of the application.
- **`build and verify`'s job budget, raised from the pair that proved it too tight** (§109, Entry 83). At
  `5701c42d1` the pull-request twin finished the job green in 24m46s while the push twin of the identical tree was
  cancelled at 30m16s by `timeout-minutes: 30` — a verdict lost to runner speed at a head that edited only
  documentation. The ceiling is now 40 and the comment above it quotes both durations, so the number and its
  evidence are read together;
  `WorkflowStructureTests.test_a_job_that_was_cancelled_at_its_budget_records_the_observation_and_leaves_headroom`
  requires an observation on a job that has timed out and at least five minutes of headroom over the slowest
  duration it names (red on `30`, red on a deleted comment, green on `40`), and states its own blind spot — an
  understated observation passes, because no local gate can re-measure a hosted job. The three kinds of
  `cancelled` this record has now distinguished by timestamps (auto-cancel at `8b6cb623b`, concurrency 110 s in at
  `841b7d423`, budget at 30m16s at `5701c42d1`) are filed with their numbers rather than their adjectives.


- **`permissions: contents: write` on the `release` job lost a comment that had become false.** It
  read "the only job allowed to publish"; `file-guest-evidence` is a second writer, so the comment
  now names both and says which half each one owns. The companion gate
  (`test_tools.py`'s `test_only_the_release_and_evidence_jobs_can_write`) had a worse bug than a
  stale comment: it searched the file for the string `contents: write` and reported the *first*
  match's owner, which is the release grant on both of them. It now collects every grant
  positionally and resolves the owning job by scanning back for a bare two-space `key:` line,
  stopping at `jobs:` — an earlier version read the grant's own key as a job, then read
  `workflow_dispatch:` in the trigger block as one. A textual search for "which block is this in"
  is the shape that produced the wrong answer twice; parse the structure.

- **`E2` moved from "refused" to "earned", and the evidence for it is a step table.** At `c01ef9e`
  (`46368227229` PR / `46368218888` push; jobs `141678787710`, `141678762046`) the `real-guest` job went
  green on both twins for the first time in eight contacts: `Failed: 0, Passed: 2`, and the step whose final
  statement is `tools/real_guest_evidence.py`'s exit code exited 0 — which in this repository is not a
  flourish about a boot but the definition of the rung, eleven criteria each answered `met` over artifacts the
  same run wrote. Four documents moved to agree with a runner rather than with their own earlier sentences:
  the claims row of `docs/PROGRESS.md`, the status cell of EXP-BG in `docs/EXPERIMENTS.md`, `docs/TEST_RESULTS.md`
  §76, and entry 50 here, whose four `not_proven` clauses about a guest that had not booted are prefixed
  `read and closed 2026-11-30` with the ids that closed them and whose `next` opens by recording that the
  question it poses was answered. What did *not* move is deliberate: this record's `level` stays
  `application-builds (E1)`, because the launch evidence it files booted nothing and the boot belongs to a
  test harness rather than to `PC5.exe`; `docs/architecture/roadmap.json`'s M24 acceptance lines speak about contracts, not
  about boots; and E3 (a PS5-related workload) is unreached and unreached-for. The limitation is filed with
  the claim: the 70 MB `pc5-real-guest-<sha>` artifact — `e2-record.json`, both serial logs,
  `qemu-version.txt`, `host-facts.txt` — and the raw job logs live on a blob host outside this sandbox's
  network allowlist, so the verdict is quoted from the job's steps and the archive is named, not read.

- `Confirm the deliverable is named PC5.exe and hash what was produced` went from `if: always()` with
  an unconditional exit 0 to `if: success()` with `exit 1` when neither `build/app-publish` nor
  `app/src/PC5.App/bin` contains the executable. It had printed `NOT PRODUCED` and passed, which is a
  verdict no reader can see and no check can enforce: M23's title is that file, so the step that
  speaks for it must be able to redden the job. The evidence-record step gained the same property
  (a missing `app-windows-evidence.json` is now an error rather than an absent file).
- `M23`'s `evidence[]` in `docs/architecture/roadmap.json` is no longer empty: the experiment
  register, the owner's validation procedure and the boundary gates are filed against it, and its
  note records which acceptance line the hosted run meets and why the state stays `in_progress`.
- `Build PC5.exe` builds with the Visual Studio `MSBuild.exe` the probe discovers, handed over as a
  job-level `PC5_MSBUILD` env at run time rather than written into `app/`. The reason is a resolution
  rule and not a preference: `MrtCore.PriGen.targets` loads `ExpandPriContent` from
  `<MSBuildExtensionsPath>\Microsoft\VisualStudio\<VisualStudioVersion>\AppxPackage`, `dotnet build`
  resolves that to the .NET SDK folder, and the SDK folder carries no such toolset. The version folder
  belongs to the MSBuild **host**, which is why the identical sentence named `v18.0` under SDK 11.0.100
  and `v17.0` under 8.0.428 while neither could ever be satisfied.
- The `Publish the application folder` step is removed rather than translated: `M23` asks for
  `PC5.exe` and a build produces it, while a published folder is an installation question that belongs
  to `M29` with a signing identity held outside this repository. The hash step now reports where it
  looked and reads `app/src/PC5.App/bin`, and the artifact list uploads the build output instead of a
  directory this workflow no longer creates.
- `docs/engineering/WINDOWS_VALIDATION.md` §2 — the rule for the next reader: an assembly path inside
  an MSBuild error names the host, not the SDK, and `MSB4062` on a WinUI 3 project is a missing Visual
  Studio toolset rather than a project property to adjust.
- `tools/docs_check.py` — the licence gate now reads a licence stated **in words**
  ("GNU General Public License version 2 only"), not only an SPDX identifier, across
  `README.md`, `docs/ABOUT.md`, `CONTRIBUTING.md`, `docs/BRAND.md`, `AGENTS.md` and
  `docs/SECURITY.md`; quotations and code spans stay exempt so a corrected mistake can still
  be written down (closes the gate half of debt D-4, with three new tests in
  `tests/test_docs_check.py`).
- `tools/ci_report.py` — a probe that fails for a missing dependency is reported as
  `not available (ModuleNotFoundError: …); the machine-model tests import it; pip install
  -r requirements-harness.txt`, never as a pasted traceback (closes debt D-8: two
  `test_ci_report` tests used to fail on any host without `unicorn`).
- `.gitattributes` — the inherited Unity ruleset (`## Unity ##`, `merge=unityyamlmerge` on
  `.mat`/`.unity`/`.asset`/`.meta`) is replaced by rules for the tree PC5 has (`.cs`, `.xaml`,
  `.csproj`, `.props`, `.sln`, `.trx`), keeping the file's line count so that no citation of a
  line number in it can drift. The `*.pup` / `PS5UPDATE.PUP` LFS routing is untouched (closes
  debt D-2).
- `README.md`, `docs/ABOUT.md`, `docs/assets/*.svg`, `docs/ROADMAP.md`,
  `docs/architecture/PC5_MILESTONE_GRAPH.md` — regenerated by their own tools
  (`make presentation-check` and `make roadmap` refuse a hand edit).

- `tools/ci_annotations.py` + `tests/test_ci_annotations.py` (16 tests) — quotes a build or
  test log's compiler errors as GitHub workflow annotations, so a hosted failure is legible to
  a reviewer who cannot reach the runner's log body. It always exits 0: a reporter must never
  become the verdict it is reporting.

- `tests/test_pc5_app_structure.py` — the tree-walking gates now skip generated output
  (`bin/`, `obj/`, `TestResults/`, `build/`, `.vs/`) through one `walk()` helper, and `.gitignore`
  declares those paths for `app/`. The first hosted run of the structure gates failed on
  `app/src/PC5.Core/obj/Debug/net8.0/AssemblyInfo.cs` — a file no human wrote, carrying no
  `namespace`, judged by a rule about human-written source. Proven by planting that exact path
  and watching the 24 gates pass.
- `.github/workflows/windows-app.yml` — `dotnet test` ran with `--no-build` on a test project
  that nothing had built (only `PC5.Core` was restored and built), so the *unit test* step of
  the first legible run died on the harness rather than on an assertion. Both jobs now restore
  and build the test project's needs (`--no-restore`, no `--no-build`). The invented packaging
  switches `-p:PublishProfile=Default` and `-p:RuntimeIdentifierOverride=win-x64` are gone: they
  were plausible guesses that no run had ever verified, and the Windows job now publishes the
  application folder with a documented `-p:RuntimeIdentifier=win-x64 --self-contained false`
  and states that **no signed `.msix` is produced here** — that is `M29`, and it needs a signing
  identity that deliberately does not live in this repository.

- `app/tests/PC5.Core.Tests/ExecutionStateMachineTests.cs` — the single failure in the first
  executed run (`46110109247`: 50 cases, 49 passed, 1 failed) was this test's own expectation: it
  read `history[1].Reason` and `history[1].From` as if the second recorded edge inherited the
  first one's reason and started where it started. The state machine had recorded both edges
  correctly. Now asserts every field of both entries and that the chain is continuous, so the test
  actually pins what its name claims — the fix tightens it rather than relaxing it (EXP-K).

- `tools/ci_annotations.py` — three defects that turned four real hosted failures into silence, all
  found by reading `46110354254`'s annotations (7 warnings, **no errors**, on a job that failed twice):
  it decoded logs as UTF-8 while PowerShell's `Tee-Object -FilePath` writes UTF-16; its compiler pattern
  required a `(line,column)` pair and a colon-free path, so a Windows-shaped
  `C:\a\…csproj : error NU1102:` line was invisible (the position is now optional and a drive-qualified
  path is matched); and the Windows `dotnet test` step never called it at all. It also takes
  `--status <exit code>` now, so a step that failed with nothing recognised **quotes the last lines of
  its own log** rather than producing the same output as a clean build — the ambiguity that hid all
  three. A passing step still emits nothing: `tools/ci_annotations.py` reports failures, never health.
- `.github/workflows/windows-app.yml` — the Windows `publish` step ran the reporter and then
  `exit $LASTEXITCODE`, i.e. python's 0, so **a failed publish would have been recorded as a green
  step**. Every pwsh step now captures `$status = $LASTEXITCODE` before the reporter runs and exits
  with it, and `tests/test_ci_annotations.py::WiringTests` enforces that per `run:` block (capture
  before, `exit $status` after, `--status $status` passed) instead of the old substring check that
  would have passed on the broken file.
- `app/src/PC5.App/PC5.App.csproj` — the comment above its `PackageReference` said the pinned
  `Microsoft.WindowsAppSDK` version had never been restored. Run `46110354254` restored it on
  `windows-latest` successfully, so the comment now records that, and records that the *build* of the
  same project failed for a reason this repository does not yet have in writing.

- `tools/ci_annotations.py` also reads `unittest`'s own output now — `FAIL: test_x (module.Class.test_x)`
  and the `AssertionError` beneath it are reported as one finding, `FAILED (failures=N)` leads it as the
  size of the failure, and a green `OK` run still produces nothing. `TAIL_LINES` went 5 → 8, because a
  `python -m unittest` failure block is exactly as long as the quote has to be for the assertion to land
  inside it. This exists because the one step of the app job that is pure Python — the structure gates —
  went red on the runner (`46111098559`, step 8) with `Process completed with exit code 1.` as its entire
  record, and every local simulation of a built tree gives 54 OK. Not reproducible is not the same as
  explained; the next run will say which gate and why, in words.
- `.github/workflows/windows-app.yml` — the structure-gates step now quotes its output to
  `build/logs/structure-gates.log`, cats it for a reader who can reach the run log, and passes it through
  the reporter with `--status`, exactly like the four `dotnet` steps. `WiringTests.annotated_blocks` stopped
  filtering to blocks containing `dotnet` for the same reason: the discipline belongs to annotated steps,
  not to .NET ones.
- **The hosted C# suite is green**: `46111098559` at `4496226` reports Restore, Build *and* Unit tests all
  `success` — 50 cases executed on a real runner — and step 9 filed `app-evidence.json` derived from the
  TRX, the `app` dimension's first passing evidence record. Artifact downloads were then tried and failed
  (`gh api .../actions/artifacts/15249048548/zip` redirects to a blob host this sandbox cannot reach), so
  the annotation channel is not a convenience: it is the only channel, which is what these two entries are
  for.

- `.github/workflows/windows-app.yml` — the structure gates moved out of `core-portable` into a
  `structure-gates` job of their own, because as a step they could redden the core job and skip
  `app-windows` on `needs`. Run `46111098559` is the demonstration: step 8 failed, so the one job
  that can measure `PC5.exe` never ran, and a repository-only python check decided whether the
  Windows half of `M23`/`M24` got any evidence (EXP-N). `if: always()` was removed with the move —
  keeping a step alive inside an already-red job is not the same as keeping verdicts separate — and
  the new job creates its own `build/logs`, since the first thing that breaks when a step moves to a
  fresh job is a directory it assumed existed. `WiringTests` now asserts both halves of that: no
  `needs` on the gates job, `mkdir -p build/logs` inside it, and no leftover copy of the gates in the
  .NET job.

- `app/src/PC5.App/PC5.App.csproj` — `<WindowsPackageType>` is `None`, and `EnableMsixTooling` is gone.
  Not a preference: the first Windows build that could be *read* (run `46153950435`) died inside the
  Windows App SDK's own targets with `Microsoft.Build.Msix.Packaging.targets(157,5): error : Improper
  project configuration: no AppxManifest is specified`. An AppxManifest needs package identity and logo
  assets; assets are binary; the app tree is source only; and the manifest, the package and the signature
  are `M29`'s, with the signing identity deliberately outside this repository. So `M23` builds and names
  `PC5.exe`, and two gates keep the milestones apart: `test_the_shell_is_the_deliverable_and_declares_its_platform`
  refuses an MSIX declaration (it used to *require* one — the requirement was the bug), and
  `test_the_app_tree_carries_no_package_inputs` refuses a manifest or an image under `app/`.
- `app/src/PC5.Core/Logging/Log.cs` — `FileLog` opens its writer and its read-back with
  `FileShare.ReadWrite`. On Windows an open handle denies whatever the sharing mask does not grant; POSIX
  locks are advisory, so the same code is well-behaved on Linux and broken on the platform the product is
  for. The evidence is a single xunit case: `SettingsAndLogTests.TheLevelFilterCountsWhatItRefused` failed
  on the Windows runner (`49 passed, 1 failed`) while all 50 passed on Linux. The product was changed and
  the test was left exactly as written, because the test was right and the sharing mask was not;
  `test_the_file_log_shares_its_file_the_way_windows_requires` now pins both handles, and refuses
  `File.ReadLines` (which asks for `FileShare.Read` and so conflicts with a live writer).
- `.github/workflows/windows-app.yml` — `core-portable` re-runs the structure gates after the build in a
  `continue-on-error: true` step. A clean checkout cannot answer whether source gates survive a real build,
  and the one runner that did have a built tree is where they failed (EXP-M); the question is now asked
  with the answer filed rather than enforced, and a gate that cannot skip `app-windows` a second time.
- `tools/ci_annotations.py` — two shapes it could not read, both from the same run: an MSBuild target error
  has **no diagnostic id** (`…targets(157,5): error : Improper project configuration: …`), which the pattern
  required, so the most important line of the Windows job arrived as a fallback quote instead of a
  finding; and xunit writes the failure's name and its `Error Message:` heading on separate lines, so the
  heading is now skipped by name (`RUNNER_LABELS`) and the assertion text two lines down is folded into the
  case's annotation, with the runner's `[42 ms]` kept as a timing rather than mistaken for a message and
  echoed twice.

- `app/global.json` — `rollForward` is `latestMinor` (pinned version unchanged at `8.0.100`), and both
  `setup-dotnet` steps in `windows-app.yml` now install the `8.0.4xx` channel. The reason is a sentence from
  the dependency rather than a preference: run `46154901478`'s `Build PC5.exe` failed inside
  `Microsoft.WindowsAppSDK.targets(76)` with *"This version of the Windows App SDK requires
  Microsoft.Windows.SDK.NET.Ref  or later. Please update to .NET SDK 6.0.134, 6.0.426, 8.0.109, 8.0.305 or
  8.0.402 (or later)."* — and `latestFeature` on a `8.0.100` floor **cannot select past feature band 1**, so
  the runner installed a current SDK and MSBuild correctly refused to use it. This is the mirror image of the
  defect that policy was chosen to fix (`latestMajor` let SDK 11.0.100 build a documented .NET 8 tree), and
  both were invisible to every host that was not this project's target platform. Two gates keep the pair
  honest: `test_the_sdk_floor_says_what_it_meant` requires the policy to be able to *reach* a floor the
  Windows App SDK names, and `test_the_ci_channel_and_the_tree_floor_cannot_drift_apart` reads the workflow's
  install channel as well as the tree's floor, because one is what gets installed and the other is what gets
  selected, and either can hold a build below a floor on its own.
- **The file log's Windows-only failure is fixed and verified on Windows**: `Test the core on Windows` is
  `success` at run `46154901478`, i.e. 50 of 50 xunit cases pass on `windows-latest` after `FileLog` began
  opening its writer and its read-back with `FileShare.ReadWrite`. The test that caught it
  (`SettingsAndLogTests.TheLevelFilterCountsWhatItRefused`) was not modified at any point in the exchange.
- `.github/workflows/windows-app.yml` — the post-build structure-gate step now runs all three app modules
  (`test_pc5_app_structure`, `test_app_evidence`, `test_ci_annotations`) rather than one. Run `46111098559`
  failed a step that ran all three on a built tree and the follow-up that ran one on the same tree passed,
  so the difference was never attributed; re-asking half a question would have kept it unattributed. The step
  remains `continue-on-error: true`, and the `structure-gates` job stayed green, so the answer cannot skip
  `app-windows` whichever way it lands.
- `docs/engineering/WINDOWS_VALIDATION.md` §1's .NET row said `rollForward: latestFeature`, which had drifted
  from `app/global.json` three commits earlier — a hand-corrected row corrected into a second drift, caught by
  reading the file rather than the prose.

- `app/src/PC5.App/PC5.App.csproj` declares `<TargetPlatformMinVersion>10.0.17763.0</TargetPlatformMinVersion>`.
  The evidence is a blank inside a sentence: runs `46154901478` and `46155580834` both failed inside
  `Microsoft.WindowsAppSDK.targets(76)` with *"This version of the Windows App SDK requires
  Microsoft.Windows.SDK.NET.Ref  or later"* — no version, because the targets derive the required reference pack
  from the platform minimum and this project declared none. The previous commit had applied that message's *other*
  remedy (the SDK floor) and the run came back identical, which is recorded rather than hidden: reading advice has
  a grammar, and picking one of two offered fixes is a hypothesis either way. One property per run, deliberately —
  applying both and getting green would teach nothing about which one worked.
- `tests/test_pc5_app_structure.py::test_a_platform_framework_states_its_minimum` — a `TargetFramework` carrying
  a platform version must state a `TargetPlatformMinVersion`, and the minimum may not sit *above* the framework's
  own platform. This is the arithmetic the SDK performs, now performed locally too, so the class of failure where
  a dependency prints a sentence with a hole in it is caught before a Windows runner is asked to read it aloud.
  It also caught its author three commits in a row: the comment written to explain this fix contained a `--`,
  which is the MSB4024 defect `MarkupTests` exists for — the gate has now failed its own author twice on the same
  page it was written to police.

- `app/src/PC5.App/PC5.App.csproj` declares `<WindowsSdkPackageVersion>10.0.19041.38</WindowsSdkPackageVersion>`,
  which is what the failure was actually asking for. After two runs the same sentence came back verbatim, this
  branch stopped adjusting versions and read the dependency's build logic instead: its
  `WindowsAppSDKVerifyCsWinRtVersions` target sets `Required = 10.0.$([System.Version]::Parse(<reference>).Build).38`
  over an item list populated from `WindowsSdkPackageVersion` **or** a resolved
  `Microsoft.Windows.SDK.NET.Ref` framework reference. With neither, the list is empty and the error text prints
  its own requirement as a blank — which is why raising the SDK floor changed nothing, and why the blank was the
  clue rather than the number. The 1.6 release notes give the consumer rule in prose (`*.*.*.38` or later, via
  `WindowsSdkPackageVersion`) and the worked value for a 10.0.19041 target, `10.0.19041.38`. `EXP-Q`'s inference
  (that the blank came from a missing `TargetPlatformMinVersion`) is marked superseded in place rather than
  rewritten: the property is part of the documented project shape and stays, but it is not the operative one.
- `tests/test_pc5_app_structure.py::test_the_windows_sdk_reference_pack_is_paired_to_the_target_platform` — the
  reference pack's build number must equal the target framework's platform build, and its revision must be ≥ 38.
  The arithmetic the SDK performs is performed locally too, so a future target-platform bump cannot leave the
  pairing broken — the exact state that cost three hosted runs.

- `WindowsSdkPackageVersion` **worked**: run `46156820577` contains no `Microsoft.WindowsAppSDK.targets` error at
  all, and `Build PC5.exe` failed instead on C# in this repository's own code — five compiler sentences, the first
  ever emitted for `PC5.App`, and every one of them now fixed:
  * `App.xaml.cs` assigned to and called through the name `MainWindow`. `Application.MainWindow` is a **WPF**
    property; `Microsoft.UI.Xaml.Application` has no such thing, so the identifier resolved to the type generated
    from `MainWindow.xaml` and produced `'MainWindow' is a type but is used like a variable` followed by
    `An object reference is required for the non-static field, method, or property 'Window.Activate()'`. The shell
    now keeps `private MainWindow? window`, assigned and activated — which is also the answer to the lifetime
    question a reviewer would have asked next, since a WinUI 3 window with no reference is a window the garbage
    collector may end.
  * `LifecycleViewModel.cs` called `host.Log.Info(...)` three times without `using Pc5.Core.Logging;`. The type
    `FileLog` resolved because it was reachable; `LogExtensions` is not, because extension-method lookup follows
    the *imported namespaces*, not the type's lineage — hence `'FileLog' does not contain a definition for 'Info'`.
    The `using` is added.
- `tests/test_pc5_app_structure.py::test_extension_methods_are_only_called_where_the_namespace_is_imported` — the
  CS1061 class of defect, caught where it can be: the rule is lexical, so the gate enumerates `PC5.Core`'s
  extension classes and requires any `PC5.App` file calling one of their names to import the declaring namespace.
  Proven by deletion — remove the `using` and the gate fails with the call sites named.
- `docs/EXPERIMENTS.md`: EXP-R's outcome recorded as measured rather than left pending, and EXP-Q's superseded
  inference still visible inside its own row.

- `tests/test_pc5_app_structure.py::test_the_shell_writes_winui_and_not_wpf` — WPF vocabulary is refused in
  `PC5.App`: `System.Windows.`, `Application.Current.MainWindow`, `MessageBox.Show`, `StartupUri`,
  `WindowStartupLocation`, checked over `code_lines()` so a comment explaining why `Application.MainWindow`
  is wrong is not itself flagged, plus a XAML rule that `App.xaml` carries no `StartupUri` (WinUI 3 opens
  its window from `OnLaunched`). This is the general form of the run `46156820577` lesson: the host has no
  C# compiler, so the classes of mistake a compiler would catch have to be caught lexically or they will be
  caught by a runner three commits later. Verified by writing the WPF assignment back into `App.xaml.cs`
  and watching the gate fail.

- `.github/workflows/windows-app.yml` — every `dotnet` invocation in both jobs runs from **inside `app/`**, and
  each job prints and judges the SDK it actually resolved. The cause is a property of `global.json` rather than of
  this repository's versions: the file binds to the invocation's *working directory*, not to the project file's
  folder, so `dotnet build app/src/PC5.App/PC5.App.csproj` from the repository root used the runner's default
  preview SDK — and run `46156820577` said so by naming an assembly under `sdk\11.0.100` (a `v18.0`
  `AppxPackage` toolset path) inside `MSB4062`, raised from `MrtCore.PriGen.targets(914)`. `setup-dotnet` had installed `8.0.4xx` every time; nothing consumed it. Note the
  direction of the error: `docs/engineering/WINDOWS_VALIDATION.md` §2 has always told a human to run these commands
  from `app/`, so CI had drifted from the procedure it documents, and the procedure was right.
- The five C# errors EXP-S lists are gone from the Windows job: `PC5.App` now compiles, and the failure that
  replaced them is the toolchain selection above — which is what makes this entry worth writing at all.

- `.github/workflows/windows-app.yml` — the Windows job gained a read-only diagnostic step, `Report the PRI
  toolset the failing target asks for`. After the working-directory fix the build fails loading
  `Microsoft.Build.Packaging.Pri.Tasks.ExpandPriContent` from `C:\Program Files\dotnet\sdk\8.0.428\Microsoft\
  VisualStudio\v17.0\AppxPackage\` — an `AppxPackage` toolset that ships with Visual Studio rather than with the
  .NET SDK, and the `dotnet build` this job uses resolves `MSBuildExtensionsPath` to the SDK's own folder. Three
  remedies are plausible and none is evidenced, so the job is now asked instead of the docs: it reads
  `MSBuildExtensionsPath,VisualStudioVersion,PriToolsPath,AppxPackageDir` with `dotnet msbuild -getProperty` (from
  inside `app/`, so the same binding rule applies), searches the SDK, both Program Files Visual Studio trees and the
  Windows Kits for `Microsoft.Build.Packaging.Pri.Tasks.dll` by name, and runs `vswhere` for an MSBuild carrying
  `Microsoft.Component.MSBuild`. Every finding is emitted as a workflow command, `if: always()` keeps it running
  after a red build, and nothing it does can fail the job. `docs/engineering/WINDOWS_VALIDATION.md` gains the
  reading rule; `EXP-U` records why a guess was not attempted.
- **`test_the_windows_job_cannot_be_erased_by_the_portable_one` now checks the jobs downstream of the measurement
  instead of banning them.** Its last assertion was `assertEqual(downstream, [])` — nothing may depend on
  `app-windows` — which was the right shape when the graph had no consumers and the wrong shape the moment one
  existed: the reason behind it (`a2a20c8`, a red job elsewhere leaving the Windows half `skipped`) is a reason a
  consumer must not be able to *inherit silence*, not a reason to forbid consumption. `app-guest-boot` is allowed
  exactly as far as that reason reaches, and the gate enforces the two things it needs: a job-level `if: always()`
  read from the four-space `if:` line (not a step-level one, which is what a lazy parse would have matched), and a
  step that reads `needs.app-windows.result` and refuses on it. Any other consumer is still an error.

### Fixed
- **The Hosted CI row waits for a measurement instead of a calendar entry** (§134). §132 narrowed the row to
  "the newest `build` record", and `95543bc`'s push run `46831248507` -- cancelled with **zero jobs** when a rebase
  superseded it -- is a build record and was the newest, so the row was one filing away from reporting
  "no suite tally in this record" where `1896 host tests OK` belonged. The figure is now the newest build record
  that *carries a tally*, and everything that filed after it is named, counted when there is more than one:
  `· a later build run (95543bc, cancelled) carrying no suite tally`. `_later_clause()` holds the one-versus-many
  grammar so it is a unit under test, and three cases join `HostedRowOrderTests` (eleven). Mutations: N14 drop the
  tally requirement → 4 cases; N15 silence the clause → 4; N16 remove the plural branch → 2; N17 accept any
  `host_tests` object → 1, caught only by the shipped-page currency gate, recorded as the weak spot it is.
- **The census rule's first production run, and a count that went stale three times** (§135). The bundle at
  `docs/evidence/real-guest/ea9fd745a/` was filed by CI with the amended tool -- 22 census entries, 22 `filed`
  names against 22 members, 2 `absent` (`build.exit`, both boots), 0 `withheld`, 0 unaccounted, `verify --json`
  printing `"census": "22 candidate(s)"` and exiting 0 -- while the 64 older bundles still verify on the
  "census undeclared" footing §133 promised them. §133's own "64 directories, 0 with a census" is left as
  measured and superseded in prose: three counts of that directory in one pass produced 63, 64 and 65, because the
  filing job adds a directory between a section being written and being read.
- **Six scored runs, and the `+22` observation, undefeated as far as it was tested at the time**: `1835→1857`, `1840→1862`, `1866→1888` (push and
  pull), `1874→1896` (push and pull), every one `OK (skipped=13)`, every one read from the annotation by job id.
  Filing the last of them produced a small lesson of its own: the ledger entry was first written with `kind`
  `"pull_request→push twin"`, and `LaunchRecordTests.test_no_run_is_filed_twice` refuses a fourth `kind` exactly so
  that the closing tally keeps adding up -- so a scripted edit that *looks* more informative is caught by the
  invariant, not by the reviewer. The record files raw `started_at`/`completed_at` pairs and no code here subtracts
  them, which matters because a *skipped* job can report `07:39:15 → 07:39:14`; `seconds` in a tally comes from the
  annotation, never from a duration.
- **The Hosted CI row reports the newest tallied build run, not the newest build run** (§134). §132 narrowed the
  row from "whichever record filed last" to "the newest `build` record", and filing the next four runs showed one
  step was missing: `95543bc`'s push run `46831248507` was **cancelled with zero jobs** (superseded by a rebase),
  it is a build record, and it was the newest — so the row would have replaced `1896 host tests OK` with a
  sentence about a scheduling event that measured nothing. The figure is now the newest build record that carries
  a suite total, and everything that filed afterwards is *named*, with a count when there is more than one:
  `run 46829355306 SUCCESS at e2a200f on arena/5e36f38b-pc5, 1896 host tests OK (13 skipped) · a later build run
  (95543bc, cancelled) carrying no suite tally`. The phrasing moved into `_later_clause()` so the one-versus-many
  grammar is a unit under test, and three cases in `HostedRowOrderTests` (eleven in all) hold it; mutations N14
  (drop the tally requirement) → 4 cases, N15 (silence the clause) → 4, N16 (always singular) → 2, N17 (accept
  any `host_tests` object) → 1, caught by the shipped-page currency gate and recorded as the weak spot it is.
- **Four more runs scored, and the `+22` observation confirmed on every one that concluded**: `fc10cedb4`'s push
  `46826043533` (`Ran 1888 tests in 510.397s`) and pull `46826052433` (`Ran 1888 tests in 525.185s`), both
  `OK (skipped=13)`, plus `e2a200f38`'s pull `46829355306` (`Ran 1896`, 1874 + 22) and the zero-job cancellation
  above — against `8c70743cd`'s `1857` (1835 + 22) and `bfc728c7d`'s `1862` (1840 + 22) from §132. The directory
  is 25 records (18 build, 7 application), 14 with a `host_tests` object and 11 carrying the annotation shape.
- **A real-guest bundle could lose a member and still verify** (§133). `tools/evidence_bundle.py verify` compared
  the manifest with the directory and the directory with the manifest, so a bundle whose member file *and* whose
  `members` entry were both gone agreed with itself: measured on a copy of the filed `fc10cedb4` bundle with
  `boot-1/guest-evidence.json` deleted, it exited 0 and printed `e2_earned=True (11/11 criteria met)` beside 21
  members where the run wrote 22. `collect()` now records a census — one entry per candidate it resolved, with
  the files that answered for it, what the text rule withheld, and what was absent — `build` writes it into the
  manifest, and `verify` requires every candidate to be accounted for, every `filed` name to exist, and every
  member to have been asked for. The census comes from the loop that reads `MEMBERS`/`PER_BOOT_MEMBERS`, so the
  required set stays a single list. The 63 bundles already in the tree declare none and are reported as such
  (`census undeclared (filed before the census rule, so completeness was not checked)`) rather than retroactively
  refused. A forged census is still a forgery: the tool re-checks copies, and says so.
- **One tally law for the record, the reporter, the gate records and the release metadata** (§132). Four tools
  read a suite's summary, and three of them disagreed with the one that owns the rule (§127).
  `tools/ci_report.py` judged whether a gate had failed with `any(line.startswith("FAILED"))`, so a test
  printing that phrase -- or an earlier leg's verdict in a multi-leg transcript -- marked a healthy gate as the
  culprit and pointed a reviewer away from the step that died; `suite_verdict()` now pairs through
  `tools/host_tally.py`. `tools/validation.py` ranked the count line above the status line, which made a red
  gate's committed record read `Ran 1840 tests in 170.0s` -- the shape of a pass -- and its totals came from
  the *first* `Ran N` in the log; both read the last pair now, and `make unit`'s
  `PASSED: 165 checks, 0 failures` line is finally parsed, through `tools/buildmeta.py`'s `UNIT_RE` instead of
  a third spelling. `tools/buildmeta.py`'s host-suite entry, which travels into release metadata, paired a
  first-leg count with `verdict: ok` if the word `OK` appeared anywhere; `host_tally_entry()` answers from the
  pair and says `unknown` when there is nothing to pair.
- **`already_upstream` is proved, not inferred, and the proof is tested** (§132). The comparison §131 recorded
  as untestable defence in depth is `tip_carries_filing()`: real blobs at the new tip, six cases including a
  whitespace near-miss and a deletion the branch has not applied, so deleting the comparison reddens three of
  them. Reaching for the unreachable path found a live one -- `git status --porcelain` collapses a new
  directory to `docs/`, so a first filing under a fresh path handed the proof a tree id where the claim is about
  a file; `commit_update` passes `-uall`.
- **Two generated rows stopped describing whichever run filed last** (§132). `windows app` runs finish minutes
  after a push and carry no `Ran N` line and no publish job, so the Hosted CI row was rendering an application
  run as the project's CI verdict -- with the test count silently dropped -- while Release readiness degraded
  from "nothing published: the `publish release assets` job in run N was `skipped`" to "publication unknown".
  `hosted_summary()` now reads the newest `build` record and *names* a later run from another workflow;
  `publication_facts()` walks to the newest record that has the job and counts the records it read otherwise; a
  count with no verdict renders as a sentence instead of `?`.
- **`push_head()` can no longer report a filing it did not make, nor write where it has no authority** (§131).
  Audited as production evidence-integrity machinery, the recovery from §130 had three holes and one bad
  classifier. (1) `git push origin HEAD:refs/heads/<branch>` *creates* a ref it cannot fast-forward, so a
  mistyped `--branch` or a tag-triggered run would publish a new branch under an automation's identity; the
  remote is now read first and a *readable* remote without the ref is refused before any push, while an
  unreachable remote keeps its own error instead of being reported as a missing branch. (2) `already_upstream`
  was inferred from "the rebase left nothing to push" — which is also what a commit that staged nothing
  produces, so a green run could report evidence nobody committed; each filed path is now compared
  blob-for-blob with the new tip, a path this commit never changed is refused, and a filing naming no path is
  refused rather than blessed. (3) The recovery rebased onto any new tip, including one that had dropped the
  commit the run was built from, which would have published a `run_id`/`commit` pair whose ancestry did not
  exist; ancestry is checked after the fetch and a rewrite is refused with nothing aborted and nothing pushed.
  (4) `! [rejected]` is git's word for every refused update, so a `GH006` protected-branch refusal was
  classified as a race and spent the one retry rebasing over a rule unrelated to ordering, reporting
  "was rejected 2 time(s)" where the remote had already said the reason; policy-shaped refusals now raise the
  remote's own sentence after a single attempt. Ten cases in `FilingPushRetryTests` against a real bare
  `origin` and two clones; five of six mutations caught, and the blob comparison is recorded as defence in
  depth because no fixture reaches it without tripping the staging guard first.
- **A filed CI record could not read its own verdict** (§131). `tools/progress_record.py build_record` parsed
  run annotations with two private patterns — a text containing `"Ran "`, and a text *starting* with `OK` —
  while `tools/host_tally.py --github` publishes the pair as one line, `Ran 1853 tests in 508.048s /
  OK (skipped=13)`, in the annotation `message` with `body` null. The synthetic two-annotation fixture matched
  the parser and not the API, so every record the hosted filing job wrote carried a count and no verdict, and
  the generated README row printed `1853 host tests ?`. `host_tally.published_pair()` now undoes the join
  beside the code that makes it, `build_record` calls the one parser, and a record additionally keeps the
  verbatim annotation line, its level, its `.github:2650` location and the job it came from; a count with no
  verdict beside it is filed as a stated `gap` and a `FAILED (failures=2)` keeps its details. Three cases in
  `RecordToolTests`, a round-trip case in `TallyPairTests`, four mutations, all caught. Seven runs at these
  heads (`46814124622`, `46814130300`, `46814130421`, `46813983500`, `46813988526`, `46815334889`,
  `46815335003`) were filed through that same CLI against the live API, including two `cancelled` and two
  `action_required` runs whose records hold empty `jobs` arrays and no tally.
- **A filing job that loses a race with a human push now rebases once instead of dying** (§130). At `e2e6deabc`
  the `build` walk passed its whole suite — `Ran 1848 tests in 504.405s`, `OK (skipped=13)` — and the run still
  concluded `failure`, because 67 seconds before its `File the guest evidence bundle in the repository` job
  started, I had pushed the next commit and moved the tip out from under it. `tools/progress_record.py commit
  --apply` refused to force, which is the rule this repository keeps: an evidence job that overwrites a human
  commit destroys the thing it exists to preserve. Refusing was right and useless at once — the bundle is still
  unfiled, 58 directories with `9da4b3467` newest, and a green walk was reported red. `push_head()` now separates
  the two kinds of push failure by git's own words: a rejection is fetched (`--no-tags`, so a filing job cannot
  move a tag census behind a reader's back, §127) and rebased once, and re-pushed; a conflict is `--abort`ed and
  refused for a person to read; any other failure is raised exactly as it arrived, because retrying an
  authentication error turns one clear message into two confusing ones. Three details came from the cases rather
  than the design: the reported sha is re-read after a rebase that rewrote it, a patch the new tip already carries
  is `already_upstream: true` with `nothing was pushed`, and the retry is bounded at two attempts with the
  artifact named in the refusal. Five cases against a real bare remote and two clones — mocking `git push` would
  have tested a belief about rejections instead of one — and twelve mutations, all caught, after one widened
  pattern survived the first version of the case meant to stop it.
- **A malformed boot catalog was accepted by silence, in both readers, in opposite directions** (§128). A section
  header advertising `0` entries and an unrecognised indicator byte each ended `verify_iso`'s inline walk without
  failing a single check — `every section advertises at least one entry` could not fire, because the walk had
  already dropped the section it was written to judge — while `iso_manifest` printed non-zero bytes parked past the
  `0x91` marker as a live boot section no firmware would consult. Both readers now consult `eltorito.walk`: the
  verifier files a failing check per problem code and vetoes its four named catalog checks with
  `code not in said`, the manifest refuses on `REFUSED` and publishes the rest. Nothing about a *good* image moved:
  the ten catalog lines `make verify` prints for `build/pc5.iso` are character-identical to the ones recorded here
  for a hundred sections, and the generated manifest diffs empty against the old reader (`boot_catalog identical:
  True`). Nine mutations, all caught, including a verifier re-fork that only added the `in (0x90, 0x91)` loop back
  without changing a value — invisible to any data comparison, and visible to the case that forbids a reader outside
  `tools/eltorito.py` from comparing a catalog byte against those two numbers. `make check` is `Ran 1826 tests`,
  `OK (skipped=141)`.
- **The host suite's verdict can no longer be paired with the wrong count, and a ref census can no longer enter a
  committed document** (§127). Both workflow legs at `82e64bfa3` went red in step 16 while step 9 was green on the
  same commit; the annotations' own message named the cause, and the three shipped-block tests are green again in a
  clone with 5 tags, with 4, and with none. `tools/host_tally.py` replaces the `tail -n 3` and whole-log `grep`
  readers, `WorkflowStructureTests` forbids both by name, and `make check` is `Ran 1810 tests`,
  `OK (skipped=141)` with `DOCS OK: 108 Markdown files, 50 make targets`, `CITATIONS OK: 263`,
  `PRESENTATION OK`, `BRAND OK` and `audit: OK`.
- **§123's number read off a wholly successful `build` run, and main's red attributed to this branch** (§125, §126).
  `build` push `46788673493` and PR `46788679989` at `2c4141b98` concluded `success` with `Ran 1813 tests in
  651.519s` / `Ran 1813 tests in 504.037s`, both `OK (skipped=13)` — the fourth consecutive hit of the
  sandbox-plus-22 rule across six heads (`1748 → 1763 → 1785 → 1787 → 1809 → 1813`), and the first time the tally
  came from a run that finished by itself instead of being rescued from a cancellation. The head's `windows app`
  PR run repeated the application's own readings (`214 of 214`, `control frame-lines=4`, a booted guest with
  `serial-frames=307`, `PC5.exe` 280576 bytes with a third new digest in three heads), and it is the head's *only*
  application run because `windows-app.yml`'s push trigger is path-filtered to `app/**` and the five `tools/`
  files the application jobs read — a silence that is the filter answering its own question, and the reason the
  app pair ran at `a53785762` instead. `origin/main` was checked out and run: `Ran 1360 tests`,
  **`FAILED (failures=2, skipped=148)`**, `make check` dead in its `suite` leg so docs, citations, presentation
  and brand never run there (each passes alone: `DOCS OK: 84 Markdown files, 48 make targets`,
  `CITATIONS OK: 263`), with the two failures traced to one file — main's `tools/ci_report.py` pastes raw
  `python3 -c 'import unicorn'` output into its own report, which this branch replaced with a mapped probe, and
  main's tests with this branch's tool are `Ran 33 … OK (skipped=9)`. main's tip has no `build` run; its newest is
  `46102447128` at `a79df48`, so the `Hosted CI` row in `README.md`, `docs/ABOUT.md` and `docs/PROGRESS.md` is a
  true statement about a commit two behind main — and `1360 + 22 = 1382` shows the totals agreeing anyway.
- **The build workflow was cancelling the verdicts the record exists to quote** (§124).
  `.github/workflows/build.yml` ran under `concurrency.group: build-${{ github.ref }}` with
  `cancel-in-progress: true`, so one push to a branch killed the host walk already running on it — and this
  campaign did that to itself three times: the `1faa85421` pair (`cancelled` on both triggers, guest and OVMF
  legs already `success`, no `Ran N` printed anywhere), `3c677c077`'s pull-request twin (filed `cancelled`, which
  is why the 52nd bundle had no host verdict beside it), and `a53785762` (`Host tool tests` had concluded
  `success`, its tally notice emitted, its bundle committed — then cancelled by the push that was waiting for the
  reading). `cancel-in-progress: false` makes a later push queue behind an in-flight walk instead of erasing it;
  `progress.yml` already chose `false` for the workflow whose job is a commit, and `windows-app.yml` has no
  concurrency block, which is why no application verdict was ever lost this way. The measurement also overturned
  a rule written earlier the same day: a cancelled job keeps what its *finished* steps filed — `Ran 1809 tests in
  749.978s` and `OK (skipped=13)` survived on that run and scored §120's prediction exactly — and loses the
  steps that had not run, which is where the `if: failure()` reporting lives. So an empty annotation list is a lag
  of minutes, not a missing number, and the two comments that said otherwise (in `build.yml` and in
  `tests/test_completion.py`) were rewritten against the reading. `WorkflowStructureTests` grew
  `test_the_build_workflow_queues_rather_than_cancelling_its_own_verdict` over all three workflows, matching
  settings with comment lines stripped — the comment above the switch quotes the value it forbids — and both
  mutations (flip `build.yml` to `true`, give `windows-app.yml` a `cancel-in-progress: true` block) redden it.
- **A green job's notice asserted a red that the job did not have** (§122). The naming step in both app jobs is
  `if: always()`, so `tools/app_evidence.py`'s empty-result branch printed
  `the result file holds no Failed case, so the red is not a test assertion` onto `PC5.Core builds and tests
  cross-platform` and `PC5.exe builds and packages on Windows` at `91fae4494` — both `success`, neither red —
  while the comment above the Windows step claimed the step "is silent" on green, which it had never been. The
  sentence now states the fact the file supplies and hands the verdict to the reader's own job status ("if this
  job is red … and if it is green this line means nothing was asserted by the tests"), the comment says what is
  silent (the verdict) rather than that anything is, and two cases hold the pair: a behavioural one that runs the
  tool over an all-`Passed` `.trx`, and a source-and-workflow one that reads `format_failures`, both naming steps
  and both triggers. The mutation that reworded the printed notice slipped past the second case for one run —
  its assertion matched a phrase the *comment* also contains — which is why the gate now matches
  `::notice::the result file holds no Failed case`: a gate over a function's prose passes through any mutation
  that leaves the prose. §122 also draws the line §120's retrieval lesson did not:
  `GET /repos/…/check-runs/<id>/annotations` answers for concluded jobs and `404`s for `in_progress` ones (and
  the `…/actions/check-runs/…` neighbour is not an annotations endpoint at all), so §120's `Ran 1807` stays a
  prediction while `Host tool tests` is mid-file — the step list is readable, the tally is not. The `findings-answer`
  count this cycle went looking for turned out to belong to the application, not to Python:
  `app/src/PC5.App/Diagnostics/StartupSelfCheck.cs` prints it from a live `IHostCapabilityProbe` call, so the
  `8 finding(s)` and `9 finding(s)` in the two documents are two heads of a Windows process and nothing was
  changed to reconcile them.
- **A diagnostic that counted six dependency skips as failures, and a total with no provenance** (§120).
  `tools/ci_triage.py`'s own docstring explained its `--only` narrowing with "Walking all 47 files in the
  firmware job reported `6 did not return 0`" — a file count two campaigns out of date (the suite has 57) and a
  diagnosis that left the six unexplained. They were unicorn-gated class skips, and the same dependency answers
  the question this record had carried since `6bfbcb218`: `TestLoader` counts `test_madt64`'s 16 and
  `test_apic64_kernel`'s 6 methods while `Ran` omits them when `unicorn` is missing, and `build.yml:104-122`
  installs `unicorn==2.1.4` so the hosted runner counts them — `1783 + 22 = 1805`, read off the green run's own
  annotation, and `1751 + 22 = 1773` at the older head. `tests/test_ci_triage.py::SuiteTotalProvenance` re-derives
  that 22 from the files on every `make check` and pins the walk's `ran %d of %d files … interpreter %s` line, so
  a sum can never again be quoted without saying what it saw; §120 states the prediction that scores the
  explanation (next hosted `Ran 1807`, `skipped=13`) instead of asserting it was right.
- **The README's package table re-implemented the pointer grammar, loosely** (§119).
  `presentation.pup_facts` read `PS5UPDATE.PUP` line by line with `startswith`/`split`, so it accepted a
  `size` that was not a number and handed it to `int()` in the renderer — a crash inside `make presentation`,
  from the one generator whose job is to keep the page honest; it printed whichever of two `oid sha256:` lines
  came last; and when the `size` line was missing it printed **no `declared object` row at all**, because the
  row sat inside an `if`, so an unreadable declaration and an empty file looked identical. It now calls
  `tools/pup_format.parse_pointer` — the anchored grammar the container readers already share, so the
  generator is no longer a fifth reader with its own rules — and `pup_markdown` emits exactly one
  `declared object` row every time: a declaration, a refusal naming what failed, or a stated absence. The
  rows for the tracked pointer are byte-identical and only the footer sentence changed, which is the proof
  that the fix alters failure modes rather than facts. `tests/test_presentation.py::PupPointerReadingTest`
  writes pointer bytes to scratch paths (a duplicated `oid`, a `size` with trailing text, a marker-only file,
  a missing file), and the tautological case it replaces asserted the generator's own output against itself;
  the constants in it are typed from `stat` and `sha256sum` now.
- **A build record that was read last-wins, in the one place that must not be** (§118).
  `iso_manifest.buildinfo_fields` folded a `BUILD.INFO` file into a dict with `fields[key] = value`, so a
  repeated key silently overwrote the previous one and two images whose only difference was a shadowed line
  compared equal under `differences()`. `buildinfo_parse` now keeps the events instead of choosing: an
  identical repetition is kept and listed in `duplicate_keys`, a conflicting one drops the field and lists every
  value in `conflicting_keys` (the public record for this file states no precedence, so picking a winner would
  be inventing one), and a line with no separator or an empty key goes to `malformed_lines` — which is what
  keeps "the record is unreadable" distinguishable from "there is no record", the latter still writing no
  `buildinfo` key at all. `differences()` compares the integrity facts, guarded by both sides having been read
  with the record in scope, because `manifest(bytes)` and `read(path)` are not the same function and an
  unguarded clause reports a difference between an image and itself. Five cases in `tests/test_iso_manifest.py`
  carry hand-typed expectations against images laid out by `tools/mkiso.py`; mutations M21 and M23 turned the
  last-wins fold and the disabled clause into four red cases and one red case, and both files restored
  byte-identically.
- **A Git LFS pointer can no longer name two objects** (§118). `LfsPointer.TryParse` is order-tolerant on
  purpose — `PupContainer.IsExactPointerText` is the strict reading a verdict needs — but its loop *assigned*,
  so a pointer with two `oid sha256:` lines parsed as whichever was written last while Python's anchored
  `parse_pointer` refused the same bytes outright. A repeated field that disagrees is now refused with both
  values in the message, and an identical repetition parses and reports itself through
  `LfsPointer.RepeatedFields`, so a hand-edited pointer is a fact a report can state. The C# half runs on the
  hosted runner (`APointerThatContradictsItselfIsRefusedRatherThanReadLast`,
  `AnExactRepetitionParsesAndReportsItself`); the gate that does not need a compiler is
  `PupContainerGateTests.test_a_pointer_that_disagrees_with_itself_is_refused_in_both_readers`, and its
  index-based assertion ordering is why M22 failed cleanly rather than erroring. `83e1180d6` and `52cfd605f`
  both concluded `windows app` **`success` on five of five jobs**, which is the digest-label fix from `§116`
  verified; no green `Passed: 212, Failed: 0` line is claimed, because a green run's per-case summary lives only
  in a job log this sandbox cannot fetch.
- **A generated dashboard row that counted every tag as a release, and a test file invisible to the walk**
  (§118). `tools/completion.py::tag_facts` listed whatever `git tag --list` returned on the
  `Release readiness` line, so the `recovery-*` tags Campaign 31 pushed to replace CI-triggering recovery
  *branches* appeared as release candidates — and the head went red on `test_presentation` and `test_completion`
  for it, twice, because `make presentation` was not re-run after the tags existed. The row now classifies tags
  by `on.push.tags` in `.github/workflows/build.yml`, parsed from the file rather than copied, and says plainly
  when the file cannot be read; the release-shaped ones are listed, the rest are counted and named as not
  release evidence, and nothing is dropped. Separately, `tests/test_tools.py` inserted `ROOT/tools` on
  `sys.path` but not `ROOT/tests`, so `import mbr_fixture` worked under `unittest discover -s tests` and raised
  `ModuleNotFoundError` under the dotted-name form `tools/ci_triage.py` uses — which is why the hosted walk
  printed `Ran 1 test … errors=1` at every head while the aggregate said nothing was wrong. Both numbers now
  reconcile exactly: per-file sum plus `test_tools`' 30 cases equals the discovery total, and the residual
  22-case difference between the runner's `Ran 1773` and a clean worktree's `Ran 1751` at `6bfbcb218` is left
  measured-and-unattributed, with the AST evidence that rules out conditional class definitions and the
  one command that would settle it.
- **A settings rule that stripped the label it promised to read** (§116). `Pc5Settings.IsExpectedDigestShape`
  found the first colon, threw away everything before it and then tested for sixty-four hex digits — so
  `sha1:42ea0e5aad…` was accepted as the value of `firmwareExpectedSha256`, while that method's own doc comment
  named `sha1:…` as the typo to refuse, the sentence it shows the user promised `sha256:<64 hex>` was the only
  labelled form, and `pup_format --help` had said `bare hex, or sha256:<hex>` since it was written.
  `46719632331`/`46719619157` said so as `Failed: 1, Passed: 211, Total: 212`. A prefix is now read rather than
  discarded at both boundaries: the C# settings rule refuses any label but `sha256`, and
  `pup_format.expect_oid_problem` refuses it in `main()` before a `--json-out` file is opened. The comparison
  primitives stay lenient on purpose and are documented so — `_integrity` and `PupContainer.VerifyIntegrity`
  compare the digits they are given, and `test_an_expected_digest_of_the_wrong_shape_is_a_finding_not_a_crash`
  requires that — because by the time either runs, the label is gone and a mislabelled expectation cannot be
  caught downstream. `PupContainerGateTests` gained a case that parses the method's body instead of checking
  that a validator exists, which is the distinction that let this through: the gate that should have caught it
  had a failure message reading *the report would then silently accept `sha1:`*.
- **A changelog that had lost a bullet and grown two headings** (§116). The integrity-wiring entry in this
  section had no `- **lead**` line at all: an anchored replacement in `b8808e67f` had swallowed it, leaving a
  one-space continuation that markdown renders as the tail of the previous bullet, and the section's own
  preamble then described a list that no longer matched it. `### Changed` and `### Fixed` each appeared twice in
  a row, from the same class of edit, giving the file two anchors named `#changed`. All three are repaired, the
  positional sentences are replaced by `§` numbers, and
  `LaunchEvidenceTests.test_the_changelog_is_a_list_of_bullets_under_one_heading_each` now refuses a lost bullet
  lead, an adjacent duplicate heading, an empty section and a position-locating preamble — four ways this file
  rots that no renderer complains about.
- **A three-argument `Assert.Contains` that the shipped xUnit does not have** (§115). The settings-boundary
  case asked for `Contains(collection, predicate, message)` and the compiler answered `CS1660` and `CS1503` on
  both `windows app` runs at `79a16b0dd` — the third argument binding to an `IEqualityComparer` overload that
  takes no lambda — so the refusal is now asserted as `Problems().Any(…)`, and every `.cs` file under `app/`
  was scanned for the same shape. An earlier cycle's lesson, applied to assertions: the overload set is a
  property of the runner's image, and this sandbox has none. The head that fixed it produced the next one —
  `CS0117` for `Vector128`/`Vector256`/`Vector512`.`IsSupported`, three members that do not exist — so the
  register width is derived from the ISA classes instead, and a fifth gate case refuses those three names
  anywhere under `app/src` at `make check`.

- **The boot map cited a CPU measurement that did not exist, and cited the wrong file for the one it meant**
  (§115). `cpu.capability.observed_here` claimed "the host reports the x86-64 long mode and the flags PC5's own
  guest needs" while the shipped probe's evidence said `not queried`, and `implemented_in_pc5` carried
  `tools/app_evidence.py` — the ceiling writer for hosted records, which has nothing to do with a CPU and
  passed the generator's check because the check only asks whether a path exists. Both halves now describe the
  code: the prose says what is read and what is still unestablished, the evidence names
  `HostInstructionSetSurface.cs` and `RuntimeHostProbe.cs`, and a gate refuses the old sentence and the old
  citation by name. The claim was narrowed and the measurement was written; neither was reconciled by deleting
  the other.
  `True` for a folder and `File.Exists` answers `False`, so `FirmwarePath` aimed at a directory read as
  `unreadable` from the analyst and `absent` from the app: one path, two findings, and the app's version sent
  the reader to their configuration about a file that was plainly there. `PupContainer.Probe` now checks
  `Directory.Exists` before the missing-file branch, `PupContainerVerdict.Unreadable` exists with
  `CeilingUnreadable` as the fourth shared ceiling sentence, and the C# table's `filesystemOnly` exemption is
  mirrored by a local gate that requires every exempt verdict to be proved by a filesystem case of its own.
- **A `const` referenced across classes without its class name, which took the real-guest evidence with it** (§113,
  Entry 87). The bullet below this one describes a fix that compiled as nothing at all: `Build PC5.exe` at `68517aaf4`
  printed `CS0103: The name 'CeilingContainer' does not exist in the current context`, because the three sentences were
  declared on `PupContainer` while the report record that defaults to one of them is an earlier, separate class in the
  same file — scope belongs to a class, not to a file. Nothing local could have found it by reading: the Python suite,
  the brace gate and the fixture agreement were all green, as they remain. So the qualification is now asserted *as
  text*: `PupContainerGateTests` reads
  `public string NotProven { get; init; } = (PupContainer.)?CeilingContainer;` and requires the prefix, red in 5 ms on
  this host — the same remedy this file recorded at §53 for a `CS0103` in a control fixture ("read locally by a test
  that stands in for the compiler this host lacks"). The cost was not confined to the app: `Real emulator guest
  integration` builds its boot-driving backend from this tree, so `cfd229f67` and `ddfb01efd` each filed a bundle
  reading `criteria_met: 5, criteria_total: 11, e2_earned: false` — the first two such bundles in 44 — with the boots
  named as `the backend wrote no serial file at all`. `PC5.Core` is on the boot path; a compile error in it is an
  evidence event. What held under that: the filing step committed the unflattering bundles rather than dropping them,
  and the refusal step restated the ceiling (`the ceiling stays application-builds (E1) until every line says met`) in
  the run that was failing.

- **The ceiling sentence the app printed for a file that does not exist, and the analyst that crashed on one**
  (§112, Entry 86). `d33fff428` is the head where `PupContainer.cs` was compiled for the first time — `Build PC5.exe`
  green, `Failed: 1, Passed: 199, Total: 200` — and the single red was `EveryVerdictCarriesACeilingInItsOwnText`:
  `Absent` had three branches and only two carried a ceiling, so pointing PC5 at a directory (or at nothing, which is
  what CI does before a package is configured) printed the report default, a sentence about a **container** that had
  been examined and was merely untrustworthy about versions. A ceiling is the one line of a container report a person
  can act on; that is not a missing caveat but a false one. `NotProven = CeilingNotRead` now covers the missing-path
  branch too, and the Python analyst — which reported `absent` for a missing file and raised `IsADirectoryError` for a
  directory, where its C# twin answered — got the same treatment: the read is wrapped and the sentence shape is shared
  ("the file could not be read: *TypeName*"), while the details are allowed to differ, because `File.Exists` and
  `open()` genuinely disagree about what a directory is and faking agreement would be the worse bug.
- **An app capability probe that could not see the file the user configured, and a manifest that called its last
  section not-final** (§111). `WindowsHostProbe.FirmwareInput()` called `FirmwareArtifactProbe.Describe(null)` — a
  literal `null` inside PC5's own capability report — and printed one constant `Meaning` for all six artifact states,
  so a packaged `PC5.exe` with a real 1.4 GB payload at `settings.FirmwarePath` would have reported that nothing was
  configured. Every reader of that report would have been correctly informed by a blind instrument. `App.xaml.cs` now
  passes the configured path through, each status composes its own sentence, and a **second** finding
  `ps5-container-structure` carries the container verdict and the entropy that decided it — separate on purpose,
  because *input present* and *structure readable* are different facts and merging them is how "verified" becomes
  "bootable" in someone else's summary. No XAML was touched: this host cannot compile the UI, and a report the app
  writes to its own `Reports` directory plus the self-check that runs the same services is what could be verified.
  `PupContainerGateTests` (7) pins all of that, including the window: the C# read window and the Python one are
  compared numerically across the two files, and the C# may never size its window from the file it opens. Two
  smaller ones from the same reading: `tools/iso_manifest.py` labelled a boot-catalog section header with
  `"final": head == 0x90`, the inverse of El Torito's `0x90` = more follow / `0x91` = last, so every manifest this
  repository files said its final section was not final while `tools/mkiso.py:396` writes `catalog[64] = 0x91` under
  the comment at line 395 that states the pair — now `final: true`,
  verified against the built image's own byte and pinned by a case that rewrites the catalog to hold *both*
  indicators, because the image alone cannot exercise the other branch; and the container reader's truncation rule
  measured the table from one layout's `0x30`, which is where a valid 2013 package's records had already been
  running for 16 bytes, so a good container could be reported truncated by a margin the format does not have.
  `docs/TEST_RESULTS.md` §110's "next cycle's first item" is this bullet's third clause, and it is done.

- **The El Torito reader was agreeing with its own fixture, not with the format: three field offsets, one media
  table and one section-header indicator corrected** (§110, Entry 84). `Iso9660ElToritoProbe` required bytes 1-29 of
  a catalog validation entry to be zero (that range holds the platform byte, the manufacturer ID string and the
  checksum word, so the rule contradicted the sum written beside it); looked for `55 AA` at 28-31 of every *boot
  entry*, where the format puts a selection-criteria type and a vendor key; read the boot image's load address from
  offset 12, which is the boot device address, so it reported a boot image at byte 0 of a 1.5 MB ISO while returning
  `VerifiedStructure`; numbered the media types one row apart, calling type 3 "hard disk" and refusing 4, which also
  moved what a sector count of zero means; and treated only `0x90` as a section header, refusing the `0x91` that this
  repository's own hybrid catalog uses to announce its UEFI section. The offsets are now the format's, the criteria
  pair is carried rather than refused, both header indicators are skipped and counted, and the platform byte and
  manufacturer ID are reported instead of rejected. `app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs` was rewritten
  to build its fixtures at the same positions — it had been written *from* the reader, which is why 39 hosted cases
  stayed green through a whole campaign of a wrong parser — and it is 43 methods / 65 cases now. The hosted run
  printed `Failed: 1, Passed: 169, Total: 170` on both hosts: the count, not the verdict, and the one red was a
  *pre-existing* case that had been aiming its maximum load address at entry byte 12, the device address the reader
  no longer reads, so the fix reddened a test that had been describing the bug. It targets `BootEntryLbaOffset`
  now. Four gates in
  `tests/test_pc5_app_structure.py::Iso9660ElToritoGateTests` consult neither file: they build a real ISO with
  `tools/mkiso.py`, execute the reader's published offsets against those bytes, pin the retired refusals as
  properties of the image, and hold the media table to `tools/iso_manifest.py`, this repository's other El Torito
  reader, which does not import the writer and was already correct. What is not claimed: no .NET SDK exists on this
  host, so the C# is reviewed text and arithmetic until a hosted run compiles it; and `iso_manifest`'s own inverted
  `"final": head == 0x90` is recorded as a finding for the next cycle rather than silently corrected in a shipped
  tool's output.

- **A hosted red that named nothing, and the two mechanisms that made it nameable and then explainable** (§107,
  Entry 81). At `56e6f38` both `windows app` twins failed `PC5.Core builds and tests cross-platform` with
  `Failed! Failed: 1, Passed: 163, Skipped: 0, Total: 164` — the `CS1503` was gone (the assembly compiled and 164
  cases ran, which is the evidence that widening `CatalogLbaField` was needed rather than cosmetic), and one
  assertion disagreed with the parser on `ubuntu-24.04` and `windows-2022` alike. The case's name could not be
  fetched: annotations carry the tally, `actions/jobs/<id>/logs` answers `EOF`/zero bytes, `gh run view --log`
  decodes to nothing. `tools/app_evidence.py --name-failures` now reads the `.trx` — `UnitTestResult` elements with
  `outcome="Failed"`, their `testName` and first message line printed as `::notice::`, an absent or unparseable
  file reported as an inability to read rather than as zero failures, exit 0 in every branch — and both build jobs
  call it from an `if: always()` step. `Iso9660ElToritoGateTests` grew the case that recomputes the fixture's four
  `[InlineData]` LBA products from the parser's published sector size, because the actual cause was a typed
  constant: `4294967295 × 2048` had been written as 8796092874752 instead of 8796093020160. The `CA1305` warning the
  same annotation set offered as an explanation is filed as refused, not fixed: warnings do not fail this build
  (`TreatWarningsAsErrors` is `false`), a culture reading predicts many reds rather than one, and the identical
  tally on two platforms is arithmetic. Two `8b6cb62` `build` rows were restated from `in_progress` to their
  measured `cancelled` rather than deleted, and the four `56e6f38` runs were filed, the two unfinished ones with
  the admitting words their own gate requires.
- **A read-only ISO 9660 / El Torito boot-structure walk, and the PR-vs-push failure traced to runner state rather
  than to a trigger condition** (§107, Entry 79). `windows app` was green on push and red on `pull_request` at the
  same head `bb8de6aa3`; `windows-app.yml` has no `github.event_name` condition anywhere and no `secrets.` reference,
  so the difference was read off the per-job step tables instead of inferred: PR guest job `142421673437` fails at
  step 7 `Provision QEMU (fail, never skip, when it cannot)` and skips steps 8–12 for the reason the job itself
  prints, while push guest job `142421546385` has all 16 steps green with `serial-frames=308` and
  `pc5.guestboot.result ok`. `choco` returned exit code 0 and placed nothing the step can execute on the PR runner.
  What was changed is the refusal's information content: the searched-and-absent locations are now named beside the
  rejected ones, the rejection list is deduplicated (the search runs twice, so one unusable binary printed twice),
  and `choco list --limit-output --exact qemu` is recorded in the sentence and exported as `choco_list`; the step
  still `exit 1`s, and `LaunchEvidenceTests` grew the case that pins all four properties, mutation-checked by
  dropping `-Unique`, dropping the export and deleting the refusal. The claim carrier is now measured on both
  outcomes — 24 lines / 2735 bytes / sha256 42294F5B… on the green run against 30 annotations, 22 / 2234 /
  FD692812… on the red one.
- **A numbering claim that had been filed as fixed, found false, and made a gate** (§107, Entry 80). Entry 79's
  §106 prose asserted "36 headings, contiguous `43..78`, all unique and ascending" after a renumber; the committed
  file actually held 37 headings with `77` twice and `78` three times and `65`/`66` naming nothing, because the
  shift raised old 65/66 onto numbers two blocks already held and never moved them. The repair is positional
  (38 headings `43..80`), asserted lossless by diffing every old block body against its new counterpart with
  `entry NN` references normalised, and it remapped 60 references inside the launch README plus 8, 12 and 7 in
  `docs/TEST_RESULTS.md`, `docs/CHANGELOG.md` and `record.json`; four sites whose old number had denoted two or
  three headings were fixed by reading what they pointed at, not by arithmetic.
  `GuestEvidenceTests.test_the_launch_read_entry_headings_are_unique_and_contiguous_by_position` (39 → 40) now
  derives the numbers from file order and was red on the committed file before the fix — the point being that a
  document may not assert its own consistency without a mechanism checking it.
- `app/src/PC5.Core/Storage/Iso9660ElTorito.cs` walks the volume descriptor set and the El Torito boot catalog and
  reports one of 16 `BootStructureStatus` values: `CD001` and version 1 at LBA 16 with the primary descriptor first,
  the volume space size's two-endian halves cross-checked, the `EL TORITO SPECIFICATION` record and its catalog LBA
  at offset 71, the validation entry's identifier, zero extension and 16-bit-zero checksum, then each boot entry's
  bootable flag, media type, load segment, sector count and load LBA with the format's two "zero means" cases
  expanded rather than multiplied, and the load range kept inside the length actually supplied. Every offset goes
  through `TryByteOffset`, which refuses an LBA that would wrap instead of computing it; reads are one fixed sector
  at a time, structures are capped, the file is opened `FileAccess.Read`, and no create/write/truncate mode appears
  in it. `FromVerifiedIntake` starts from a `SystemImageIntake` `Verified` verdict or not at all — `RefusedSource`,
  `PointerOnly` and the mismatch statuses return `IntakeNotVerified` without opening the candidate — and
  `AttachIntakeDigests` compares a before/after pair taken with the intake's own `DigestOf`, so a candidate that
  changes during the walk reports `ImageChangedDuringRead` instead of its structure.
- **Verification and its limit, stated plainly.** `app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs` adds 39 xUnit
  cases over synthetic images built byte by byte (including a write-nothing case and an ordering case that passes a
  real payload path and asserts the refusal carries no digests);
  `tests/test_pc5_app_structure.py::Iso9660ElToritoGateTests` adds 5 host-side properties — status coverage, no
  unbounded read or allocation, refusal-before-walk, vocabulary discipline, and the two arithmetic rules with a
  fixture refusing each. No .NET SDK exists here, so **neither C# file has been compiled locally**; a Python twin of
  the parser's control flow was run over the same fixtures instead and caught three real design defects (a
  reserved-padding rule that refused valid zero-filled images, a post-terminator probe that read a zero block as a
  contradiction, and an entry loop that treated catalog padding as a malformed entry) plus one fixture error,
  reaching 29/29 with a clean 32-byte validation-entry mutation sweep before any push. `make check` was at
  `Ran 1654 … OK (skipped=141)` with the bundle verifier at 35/35 before this section was filed, and the hosted
  compile then caught what none of it could: one `CS1503` at `Iso9660ElToritoTests.cs:297`, a `[Theory]` handing an
  LBA of 9999 through an `int` field, red in both build jobs on both triggers. Fixed by widening the field to
  `long` and narrowing once inside the bounds guard. Two follow-on rules came out of filing that red: `in_progress`
  is now admissible in `record.json` **only** beside words saying the row is not a conclusion
  (`LaunchEvidenceTests` 39 → 40, mutation-checked on an older row), and `M27`'s roadmap row lost a deliverable
  that never existed in any commit (`docs/PS5_UPDATE_SEMANTICS.md`), replaced by the files that do. `record.json` gains
  10 runs (97 → 107) and one `gates_added` row, and its rows were initially inserted into
  `deliverable_identification.same_commit_twice.pairs_filed_here` because an indentation-matched search hits that
  nested array first — repaired and re-asserted. Two remembered tallies were corrected by re-measurement rather
  than kept: the README's closing line (58/37/97 where the file held 59/37/98) and §106's `windows app` total (82 →
  83). No real PS5 image was parsed; no filesystem, path-table, UEFI-payload, Joliet or Rock Ridge reading exists; a
  verified boot entry is structure, not a bootloader, not a kernel, and not `M21` moving.

- **The guest job's claim block lost its tail in the annotation channel, and the fix is a carrier rather than a
  shorter sentence** (`docs/TEST_RESULTS.md` §106, entry 79). The Actions service keeps ten annotations per step, and
  the step that says what the guest run proved has more than ten lines to say, so every run — green or red — published
  a claim with its final items missing and nothing in the payload admitting it. The cause was checked before anything
  was changed: this repository's emitter does not cap (the guest step's `Say` prints one `::notice::` per call, with no
  counter), the tool that does cap (`tools/ci_annotations.py --limit`) is not what produced those lines, the API
  returned 29 annotations for the job at two different heads so no per-job ceiling is involved, and two unrelated
  steps each stop at exactly ten. The raw log holds the whole block and is unreachable from where the evidence is
  written. So `Say` now accumulates as the launch step already does, the step files the accumulation to
  `build/guest-boot/claim.txt`, a new step with fresh budget annotates its measured line count and SHA-256 (and
  refuses with `::error::` if a run said the block and filed nothing), and `pc5-app-guest-claim` carries the file.
  `LaunchEvidenceTests` grew a case pinning all four parts, mutation-checked by deleting the accumulator and by
  hardcoding the count as `14`; no annotation anywhere now claims to be complete. Filed with attempt 26's readings:
  both workflow families green on one SHA on one trigger at last (`46574569450` and `46574569444` at `7d23e3fce`, with
  the two designed skips named), the head's two PR runs `action_required` because the head is a bot commit, the
  recovery-ref creation shown to start its own `build` run at the same SHA on a different ref, four bundles verifying
  at `e2_earned=True (11/11)`, and the launch README's three colliding `Entry 64` headings repaired into a contiguous
  `43..78` with 36 references shifted and no content changed. `level` stays `application-builds (E1)`; the ceiling
  decision is set out both ways in §106 and made by the owner, not here.
- **The head of PR #55 had no `windows app` run, and the fix was a dispatch rather than an inference**
  (`docs/TEST_RESULTS.md` §105, entry 78). `windows-app.yml` fires on pushes that touch `app/**` or its `tools/`
  producers, so `267353907` — a bundle-filing commit — had none, while its PR runs awaited maintainer approval
  (`action_required`). Instead of reasoning from a previous SHA, the workflow was dispatched (`46570752266`): all
  five jobs `success`, `emulator: pid=5940 exit=0 timed_out=False serial-frames=307` with `pc5.guestboot.result ok`,
  both controls still refusing in their own names, and the result filed under a new `workflow_dispatch` tally in
  `record.json` so a re-run can never inflate a trigger's count. The run also settles why the boot claim's tail and
  the `did not prove` list never arrive: the job carries 29 annotations where the previous two heads carried 15, and
  two unrelated steps each stop at exactly ten lines (L92–L101 and L306–L324) — a per-step cap, not a short answer.
  The fix (claim as one annotation, caveats in their own step) is named for the next cycle rather than performed,
  because the raw log is unreachable here and the cap is inferred from the surviving channel. A third `PC5.exe`
  digest for the same 280576 bytes re-records the identity limit: a binary digest binds the run's artifact, not the
  commit.
- **The E2 grantor's `emulator_executed` criterion had never been scored in its refusal path, and mapping its eleven
  criteria for the owner's ceiling decision is what showed it** (`docs/TEST_RESULTS.md` §104, entry 78). Every case
  in `tests/test_real_guest_evidence.py` builds a fixture that supplies `qemu-version.txt`, so the criterion was met
  in all 26 and its absence was untested: a job that failed to record the emulator's own `--version` output would not
  have been shown to lose the level, even though the tool carries the sentence for exactly that case.
  `test_a_run_that_never_recorded_its_emulator_is_not_earned` deletes the file and requires exit 1,
  `emulator_executed` among the unmet criteria, and `e2_earned` false; the mutation was run against the tool (making
  the criterion unconditional turns the case red) and the tool is byte-identical afterwards. Filed together with
  attempt 25's verification: a third green guest job at `902584db1` on a commit that touched no `app/**` file, the
  `build` family green at the same SHA on the push trigger, the PR build there **cancelled** by the branch-level
  concurrency group and filed as a cancellation rather than read as a result, and the current head's `windows app`
  run obtained by `workflow_dispatch` because that workflow is path-gated and its PR runs await maintainer approval.
  One vocabulary change to the launch record's own gate is part of this: an entry may now report any conclusion the
  platform issued (`success`, `cancelled`, `skipped`, `action_required`, `failure`) because the record files both
  workflow families, while a green entry quoting the launch diagnostic still has to carry `exit=0` and its job id —
  and the pinned `application-builds (E1)` level, the `ceiling_refused` field and the ban on coining a rung are
  untouched. No ceiling moved here: `docs/evidence/real-guest/902584db1/` verifying at `e2_earned=True (11/11)` is
  offered as the assessment the owner decides on.
- **The guest job grepped for an outcome word the application has never written, so it could not go green even in
  the run where the guest booted** (`docs/TEST_RESULTS.md` §102, `record.json` runs 79–80). `46559496930` and `46559490383` at
  `bc2dae92c` both report `emulator: pid=9064 / 6536, exit=0, timed_out=False, serial-frames=308` with
  `pc5.guestboot.result ok` and QEMU echoing the `system_powerdown` PC5 sent it — the first boot this campaign has
  observed, after twenty-two attempts in which the serial log held nothing. The job is red on two `FAILED:` lines
  because the step asks the leg's log and record file for `booted-held-and-stopped`, and `GuestSession`'s four
  declared endings are `booted-observed-and-stopped`, `cancelled-by-request`, `refused-before-start` and
  `started-and-failed`: the string existed only in the workflow, and no run could ever have satisfied it. Both
  matchers now name the application's token;
  `test_the_guest_job_greps_only_for_outcomes_the_application_can_write` replaces the pin with a rule — the four
  constants are read out of `GuestSession.cs` and every outcome word the step mentions has to be one of them — and the
  record message distinguishes "no file was read" from "a file was read and disagrees", which run `46512428130` had
  already shown is a real difference. What is *not* moved: the ceiling. `application-builds (E1)` stands in this
  record while the filed verdict is a red, and whether the substance of runs 79–80 answers `E2` for the guest track is
  filed as the owner's decision with the run's identity, digests, argv, state transitions, shutdown and job ids
  quoted beside it.
- **§96's defence of the trailing-`+` exemption cited 40 `::error::` continuation lines; the workflow has 16, and
  the two heads involved hold 31 lines mentioning `::error::`** (`docs/TEST_RESULTS.md` §101). The figure was
  remembered instead of recomputed, in the section whose subject is exactly that. The mechanism it was defending is
  now measured rather than argued: `9152094` has 12 continuation-shaped `$failures +=` sites and 8 bareword `Say` /
  `Refuse` sites ending on a `+`, and `cbf3bb0` has the same 12 with the 8 folded to 0. Nothing else moves — the
  gate that protects the exemption is behavioural on purpose, and a gate that counted the workflow's lines would
  make every future annotation a record-keeping failure — so this is a prose correction with a measurement attached,
  and §96 and evidence entry 70 stay as filed.
- **The launch job asked its two negative legs to hold for exactly as long as it was willing to wait for them, so
  their verdicts were being killed before they were written** (`docs/TEST_RESULTS.md` §100). `PC5_GUEST_HOLD_SECONDS`
  was 120 for all three homes while the default and refused legs ran under `-Limit 120`: `GuestBootRun` writes its
  result line after the lifecycle, so the leg that exists to answer in its own name answered with a stdout tail and a
  kill, and the missing `pc5.guestboot.result` line was filed against the application instead of the fixture. The hold
  is now a parameter (`[int]$Hold = 120`), the negative legs run `-Hold 0` — a control with nothing to hold holds
  nothing — and the emulator leg keeps its 120 s inside 600 s, because a lifecycle held across a real boot is M24's
  question. `HoldFromEnvironment` accepts 0 by design (`0 <= seconds <= 600`, and its docstring says a hold of zero
  proves a start and a stop), so nothing in the application was made quicker for the step's convenience. The prompt
  refusal the campaign asked for is in the same commit — `GuestBootRun` reports
  `refused before a lifecycle was owned` when the engine is `Pc5TestBackend`, before `RunAsync`, keyed on the engine
  and not on the missing plan so the emulator leg still reaches `GuestSession`'s own guard — and §100 states plainly
  that this narrows what the default leg demonstrates, with the block named as the half to revert if the wider claim
  is wanted. Two hosted assertions were *added* rather than moved, and
  `test_no_leg_is_asked_to_hold_as_long_as_the_step_is_willing_to_wait` holds the arithmetic over every leg.
- **The emulator was handed a path it had to resolve from a directory the launcher had already moved it into, so
  QEMU exited before the guest ran and the serial capture was empty for that reason** (`docs/TEST_RESULTS.md` §99).
  `tools/guest_image.py` writes the record's `kernel.path` as the relative `--out` it was given, the launch step hands
  that as `build\guest\guest-kernel`, and `ProcessGuestLauncher` starts the child with its working directory set to
  the leg's `logs` folder: the file existed, its three digests matched what the builder had verified, and the child
  was told to look for it in a directory that never held it. `qemu: could not open kernel file` appeared in the guest
  job's own annotation stream — a `::error::` line the job did not raise — which is how it was found at all.
  `BuildArguments` now resolves `-kernel` and `-initrd` with `Path.GetFullPath`, and `-serial file:` is left to the
  caller's string on purpose, because `Pc5Paths.Root()` is already an absolute `Path.GetFullPath`. The xunit fixture
  always wrote absolute paths, which is why no test in the repo could express this; one now writes the relative shape
  the CI writes and asserts the argv has no leading dash and contains no copy of the handover's own string.
- **A `Say` whose message hung on a trailing `+` was printing half a sentence, and six per-leg notices in
  `app-guest-boot` had been losing their explanations that way in every run that executed them** (`46512428130`,
  `46526989618`). PowerShell ends a command's arguments at the line break even with the operator still waiting for
  its right operand, so `Say "first half " +` followed by `"second half"` emits the first half, evaluates the second
  as a bare string, and reports nothing wrong; the same steps' twelve `$failures += "…" + "…"` messages arrived
  whole, because an assignment is an expression and an expression continues. Both `Say` sites and six `Refuse` sites
  of the same shape in the guest job now assign before they speak — the workflow's own idiom — and `WiringTests` grew
  a gate that rejects a command line ending on `+` while leaving assignment and expression context alone, with both
  directions tested on fixtures the case owns so the exemption cannot silently stop meaning anything
  (`docs/TEST_RESULTS.md` §96, entry 70).
- **Two counts in the launch campaign were undercounts, and both are now stated with the annotation ranges they were
  counted from.** Entry 68 said nine `FAILED:` annotations at attempt 15 and entry 69 carried seven remaining at
  attempt 19; the annotation sets hold ten at `4a3cec8` (job `142181417962`, lines 216–234, two of them this job's
  own false path refusals) and eight at `9152094` (jobs `142233059142`, lines 251–265, and `142232809488`, the twins
  agreeing). The cause is the one this project keeps naming — a number remembered from notes instead of recomputed
  from the record — so the fix is the same as it has been: re-derive it, cite the range, and let
  `test_the_readmes_closing_count_line_is_recomputed_not_remembered` regenerate the derived README sentence instead
  of letting a human edit it.

- **A value read out of a JSON file has to be decoded before it is compared, and a diagnostic that silences the step
  it illuminates gets withdrawn.** `tools/guest_image.py`'s record handover was refused in four runs by a check that
  scraped `settings.json` with a regex: the path it settled had every backslash escaped by the JSON writer, so no
  pattern of any separator width could satisfy it, while a bare token scraped identically one line above read back
  perfectly. `ConvertFrom-Json` is now the source, an unparseable settings file is named as itself rather than as an
  empty path, and `test_a_path_read_back_from_the_settings_file_is_decoded_before_it_is_matched` pins the parser, the
  absent scrape, both separator shapes and the counter-example — checked by mutation, not by assurance. What is *not*
  claimed: that the two path checks now pass. Every run carrying the decoding fix died inside the launch step before it
  could report, and the silence is traced — by three runs with the block and three without — to a log-tail annotation
  block that has been reverted rather than guessed at. `LaunchEvidenceTests` is 34 cases after the removed case's
  cycle, the record carries the three silent runs and why nothing was inferred from them, and the ceiling is unchanged
  at `application-builds (E1)` with no guest booted under `PC5.exe` in eighteen attempts.

- **A path read back out of a JSON file has to be decoded before it is compared: two launch-step checks that no run
  could satisfy, and the wrong diagnosis that shipped first.** `46512416530` (push) and `46512428130` (PR) at `4a3cec8`
  are the first runs in which step 12 executed, and they turned the ladder green from step 1 through step 11: the image
  built and re-checked, the nonce read from `--print-env`, the three homes honoured by `PC5.exe` itself — each leg's
  backend read back from that leg's own `settings.json` as the one the step wrote. No guest booted (`exit=4`,
  `serial-frames=0`, outcome `guest-lifecycle-completed`; the default leg answered nothing and was killed at the
  limit), and two of the step's ten refusals were false (the count was first written as nine, and eight as seven; both
  are recomputed from the annotation set in §96). They were first blamed on a forward-slash matcher meeting a
  backslash path, and the widened matchers shipped in `d726887` — whereupon `46518917219` refused both legs again,
  because `record_read_back` was scraped out of `settings.json` as text and a path inside JSON has every separator
  escaped: the value carried two of every character and satisfied no comparison at any width. `backend`, scraped by the
  identical line above, read back cleanly, because a bare token has nothing to escape. `ConvertFrom-Json` is now the
  source, an unparseable settings file is named as itself rather than as an empty path, and the separator class is kept
  for the one reason that survives: `Join-Path` passes its second argument through verbatim, so a mixed path is real.
  `test_a_path_read_back_from_the_settings_file_is_decoded_before_it_is_matched` pins the parser as the source, the
  scrape as absent, both separator shapes as acceptable, and the old single-separator pattern as still failing — so the
  gate cannot go vacuous. A third message printed `D:\a\PC5\PC5/build/guest-boot/pc5-emulator/reports`, a path that
  exists on no operating system, and now states only what its predicate can see. §93's retraction is filed in the same
  commit: the doubled backslash §93 blamed the pre-fix pattern for was never in the file (`git show 4d513ab` line 2052
  carries one backslash and a working escape class), so the invented width was the only defect there. Filed one commit
  later in the same cycle: the launch step also prints each failed leg's last eight `pc5.log` lines as one bounded
  annotation — per leg, conditional on the verdict, never added to the failures — because the reason behind
  `guest-lifecycle-completed` is otherwise reachable only through an artifact host a sandbox cannot reach. **That
  block has since been reverted, in `36d4714`'s successor:** runs `46520524799`, `46523628193` and `46523684208` died
  inside step 12 producing no annotation but the runner's exit line, where the three runs before them had printed every
  per-leg notice, and the only difference was that block. Its non-ASCII join separator was replaced with ` || ` first
  and exonerated by `46523684208`; the step's own parse gate stayed green throughout, so no mechanism is claimed and the
  block is withdrawn rather than repaired. See §95 — and keep the rule it left behind: a diagnostic must never be able to
  colour a run, and one that silences the evidence it exists to expose is worse than none. `LaunchEvidenceTests` is 35 cases, `GuestImageTests`
  22, `WiringTests` 16, every figure from the gate that recomputes them. Nothing about the ceiling moved: no guest
  booted, no marker was observed, `PC5.exe` stays `application-builds (E1)`, and a green `app-guest-boot` would not
  grant the app `E2` by itself.
- **A step that reads a builder's output has to read it, not predict it: the image step's invented nonce width,
  found on the first run ever to build an image.** `46509046726` (job
  `142169247608`) and its PR twin `46509032621` (job `142169513783`) are the first executions where step 8 passes —
  `version 6.6.134-0-virt read by the builder out of bzImage-header@0x20e` — where step 9 resolves a cross-compiler
  (`"C:\ProgramData\Chocolatey\bin\zig.exe" cc -target x86_64-linux-musl`), and where `tools/guest_image.py` wrote a
  guest image whose own `--check` agreed with its record (`627ae13d9e64fa8c2cd581907156ebecf368ed1cb382a4b8de07024c62ce3ea6`).
  Step 10 then failed with `no 32-hex-digit nonce could be read out of the record`: the builder derives sixteen hex
  digits (the width every `docs/evidence/real-guest/` bundle carries) and the step had decided thirty-two, and the
  step's pattern was written `"nonce":\s*"…"` in a PowerShell *single-quoted* string inside a literal YAML block, where
  a backslash is not an escape — so .NET was matching a literal backslash and the pattern could never have hit any
  record. Both are fixed by removing the step's private rules: the nonce is read from `--print-env`, the same emission
  the harness hands to `dotnet test`, and the check becomes the property the launch depends on — the record's
  `expected_line` must contain `nonce=<value read> bootid=` — with a floor of sixteen hex digits whose source is named
  where it is used. The new gate is the correspondence rather than a restatement:
  `test_the_image_step_parses_what_the_builder_actually_prints` extracts the workflow's own regexes, runs the real
  builder, requires both to match real output, forbids an invented width and a doubled backslash, fails rather than
  skips without a compiler, and was checked for bite by mutating the step back toward its old shape. The doubled
  backslash was a misreport — the pre-fix pattern carried one backslash and a working `\s`, so the invented width was
  the only defect, and the assertion now guards the next edit instead of correcting the last. `LaunchEvidenceTests`
  is 33 cases, `GuestImageTests` 22, `WiringTests` 16, every figure from the recomputing gate. Nothing about the ceiling
  moved: no guest booted, no marker printed, `PC5.exe` started nothing, `PC5.exe` stays `application-builds (E1)`, `E2`
  stays the harness's at `c01ef9e`, and the handover row of the ladder is still unreached — one row away, and measured,
  not assumed, in the next execution.

- **A version string is allowed to say who built the kernel, and refusing it for that cost twelve attempts at the guest
  job.** Attempt 12 (`46505574395`, job `142157658193`; PR twin `46505562810`, job `142157149404`, head `6ea51b4`)
  produced the first self-explanatory refusal in this job's history: `signature: present`, `setup_sects: 31`,
  `pointer_at_0x20e: 14336`, `pointer_target: 14848`, `nonzero_in_setup_section: 13129` and `target_bytes` decoding to
  `6.6.134-0-virt (buildozer@build-3-20-x86_64) #1-`. The kernel had been complete, correctly fetched and perfectly
  legible on every run since attempt 9; what made it unnameable was `re.fullmatch` over the whole field after the NUL
  cut, which demanded that a "human-readable kernel version number string" contain nothing but a version. The reader now
  records the leading whitespace-delimited token — all of the version, none of the build host — because E2's
  attribution criterion compares the recorded value against the guest's `Linux version …` line, and a value truncated
  to 48 bytes of somebody's build machine can never appear in it. Two tests moved with the rule: the banner case pins
  equality, the absence of a space, containment in the serial banner, and agreement between `--identify-kernel` and a
  real `--build`; the case built from the runner's own measured window now carries the real banner instead of a tidy
  invention. `GuestImageTests` is 22 cases and the count came from the recomputing gate. What this entry does *not*
  claim: a green step 8, an image, or any execution below the kernel — the fix has been measured against quoted
  evidence, not against a runner, and the next hosted job decides. `Provision QEMU` passed for a fifth running.

- **The reader was fixed, the resource still refuses, and the refusal now measures which of the two is at fault.**
  Attempt 11 (`46502020920`, job `142144841562`; PR twin `46502010414`, job `142144897118`, head `60351f0`) reached
  step 8 with steps 1–7 green for the fourth running and filed the same payload as its two predecessors — `10863616`
  bytes, `sha256 be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e`, leading bytes `4d5a0000…`, the
  95-byte boot-protocol window character-for-character identical — this time with `kind: bzImage` and still
  `identity_source: none`, `version: null`. The header decodes perfectly (`setup_sects` 31, `HdrS`, protocol 2.15, a
  `kernel_version` pointer of `0x3800`) and what sits at `0x3a00` is not a version string, which is what a resource
  whose body did not arrive looks like — and, unhelpfully, also what a correct body met by a wrong pattern looks like.
  Those two fixes belong in different files, so guessing between them is how §87 and §90 happened; the distinction is
  now measured where the layout is known. `--identify-kernel` reports `pointer_target`, the 48 bytes read there and
  `nonzero_in_setup_section` in the JSON line the workflow already quotes, and the refusal sentence names the state it
  saw ("points into an empty body" against "populated body our pattern rejected"). The twenty-first `GuestImageTests`
  case pins all three outcomes on files assembled from the window a runner actually measured, differing only in what
  the header's pointer aims at, and asserts the reported target so the diagnostic cannot rot into decoration. No
  acceptance rule moved — an unnamed kernel is still fatal, because a boot that cannot be attributed to the guest's own
  banner proves nothing — and the counts are the gate's: 21 / 32 / 16.

- **The kernel the guest job kept refusing was readable all along, at an offset the reader, the fixture and then my
  first fix all had wrong.** `46491203211` (push, job `142106345095`) filed
  `fetched 10863616 bytes from the pinned URL, sha256 be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e`
  and `{"bytes": 10863616, "identity_source": "none", "kind": "unknown", "version": null}` with leading bytes
  `4d5a0000…` — an exact multiple of 512 (bzImage setup padding) beginning the way an x86 boot sector legitimately
  does. The first fix, "follow the pointer at `0x236` instead of scanning `0x200..0x280`", was itself wrong, and
  `46495407219` (job `142121201006`) said so by refusing the same digest again while quoting the 95-byte window from
  `0x1f1`: `setup_sects` `0x1f` (31 sectors, an extended section), `HdrS` at `0x202`, protocol `0x020f`, and
  `kernel_version` at **`0x20e`** reading `0x3800` — so the version string sits at `0x3a00`, sixty-eight times past the
  end of the scanned window, while `0x236` is `xloadflags`. The offsets now come from the kernel's own
  `Documentation/arch/x86/boot.rst`, walked to through the GitHub git-trees API (the Contents endpoint 404s on
  `torvalds/linux` and the raw host is unreachable from this sandbox), with the field's sentence — "a pointer to a
  NUL-terminated … string, less 0x200 … should be less than (0x200 * setup_sects)" — quoted in the docstring so the
  number cannot be re-typed from memory again. `tools/guest_image.py` locates the header with `HdrS` as a locator and
  never a verdict, follows `0x20e`, treats a zero pointer as the documented absence of one, bounds the read by
  `0x200 × setup_sects`, and keeps the window scan as the explicitly weaker
  `bzImage-header-window-scan@0x200-0x280`, so no file named before is unnamed now and every record says which rule
  spoke; `--identify-kernel` reports `kind: bzImage` on the signature even when no version follows, and still refuses —
  `identity_source: none` remains fatal, because a boot from an unnamed kernel fails E2's attribution criterion against
  the guest's own serial banner. The fixture was the third telling of the same error (run `46483729943` typed a
  signature test, the fixture stored the version text *at* `0x236`, this cycle's fix read the wrong field), so
  `kernel_bytes()` is now assembled from the documented table with `0x236` deliberately holding `xloadflags` `0x003b`:
  a reader that returns to that offset reads 59 as an offset and fails. `GuestImageTests` is 20 cases, the last of
  which pastes the header window run `46495407219` measured into a file of the size that step filed and requires the
  reader to reach `0x3a00` — the only real-kernel header this repository can consult, with its measured parts and its
  constructed parts labelled in the case itself. Both bumps to that count were made by the gate that recomputes it
  (first `recorded as 18 cases and the file holds 19`, then `19 … 20`) rather than by hand; `LaunchEvidenceTests` 32 and
  `WiringTests` 16 did not move. The claim is bounded where it must be: no real kernel
  bytes exist in this sandbox, so the next hosted run is the first measurement of the `0x20e` read against a
  distributor's image — and `Provision QEMU` has meanwhile gone green a third and fourth time on the same digest of the
  same payload, so the emulator and mirror side of the runner question is closed as measured fact.
- **A refusal that does not describe what it refused cannot be audited.** `46489234210` (push, job
  `142099614136`) reached step 8 and stopped with `the PC5 builder cannot name
  D:\a\PC5\PC5\build\guest\vmlinuz-provisioned as a kernel (its own exit 3)` — a correct, tool-derived refusal,
  and an unreadable one, because the file's own description (its size, its digest, the builder's JSON, its leading
  bytes) was written only into `build/guest-boot/guest-kernel-identity.txt` inside an artifact whose blob host is
  unreachable from where this repository's evidence is written (EXP-T). Whether the mirror served an error page or a
  real kernel the tool cannot name is a question the next run can answer in one line, so the step now files that line
  where annotations are read: a `::notice::fetched <n> bytes …, sha256 <digest>, before any identity test` on
  arrival, and the builder's report plus the first sixteen bytes quoted into the error annotation and `refusals.txt`.
  The case that owns this step requires all three. Same run, better news: `Provision QEMU` is green for the second
  attempt running (QEMU 11.1.0 at `C:\Program Files\qemu\qemu-system-x86_64.exe`, choco returning 0, the Android
  emulator's fork refused by the banner test), so the hosted runner's emulator answer is now a measured property
  rather than a single observation.

- **A PowerShell command argument does not continue across a line break, and the gate written to catch that had
  been reading a tenth of the file.** `46486413592` (push, job `142089955901`) and `46486422837` (PR, job
  `142094497621`) at `981a273` failed in the job's own parse gate, which named the line and quoted it:
  `step 5 at 27:63 -- Missing closing ')' in expression. -- text: $identify | Set-Content -Path (Join-Path
  $env:GITHUB_WORKSPACE`, the path having been put on the next line on the bash assumption that an open
  parenthesis continues. Two statements now, `$identityPath` in between. The gate that should have caught it,
  `test_multiline_commands_are_continuations_not_new_statements`, was green and had examined 4 of the workflow's 40
  steps: its job split ended at a multiline `$`, which matches at the first empty line, so each job body was cut to
  its opening lines; and its bash marker test asked for two backslashes where the file uses one, so it would have
  flagged the valid form had it ever reached it. The split ends at `\Z` now, every workflow walk asserts the step
  count it read before it may be silent, and the pwsh rule is added to the case: no line in a `pwsh` block may end
  with an unbalanced `(` in argument position. 40/40 steps read, one hit at `981a273`, none here — a scan that does
  not certify its own coverage is a green that means less than no green, because it invites the reader to stop
  looking.

- **A step invented a header test, mistyped the signature, and refused a kernel the builder would have taken.**
  `46483729943` (push, job `142079879574`) and `46483741171` (PR, job `142080685592`) at `5f27245` are the first
  runs in which `Provision QEMU` came back green -- `QEMU emulator version 11.1.0
  (v11.1.0-12130-ge470268ff4) at C:\Program Files\qemu\qemu-system-x86_64.exe`, choco returning 0, with the
  Android emulator's fork refused because it would not name itself -- and the run then died one step later on a
  sentence of mine: `D:\a\PC5\PC5\build\guest\vmlinuz-provisioned is not a bzImage (no 'HDR' signature at
  0x202)`. The step compared bytes 0x202 to 0x204 against `H`,`D`,`R` while the boot protocol writes `HdrS`
  (`0x48 0x64 0x52 0x53`), so no kernel from any mirror could have passed it, and its comment asserted the builder
  performs the same test, which it does not: `kernel_version` searches a version string in the 0x200-0x280 window
  and ignores the signature. A rule kept twice, one of them wrong, is how a fetch that worked became a red about
  the file's identity. The decision now belongs to the tool that has to live with it:
  `tools/guest_image.py --identify-kernel` answers from `kernel_identity` -- path, bytes, SHA-256, version and
  identity source in one JSON line, exit 3 where a build would have recorded `unread-from-bzImage-header`, 4 for a
  present-but-unreadable file, 2 for an absent one -- and the step only asks, files what it was told, and
  cross-checks the digest and the size against its own second reading of the same path. Held by
  `GuestImageTests` 16 to 18 (one case builds the same fixture and compares the fields, recomputing digest and size
  in the test) and `LaunchEvidenceTests` 31 to 32 (the step must call the mode and must read no offset literal in
  its code, comments excepted).

- **A provisioning step accepted an emulator on its filename, which let the runner's only QEMU-shaped file shadow
  the install route.** `46480709648` (push, job `142069288727`) and `46480728559` (PR, job `142069332067`) at
  `d24dca6` are the first runs in which `Provision QEMU` actually executed -- two and a half minutes of real
  runner -- and what it reported was that
  `C:\Program Files (x86)\Android\android-sdk\emulator\qemu\windows-x86_64\qemu-system-x86_64.exe` (the Android
  emulator's fork, present because the image ships the Android emulator) answered `--version` with nothing. The
  search had recursed four roots, taken `Select-Object -First 1`, and accepted the result on its *name*; a
  candidate having been chosen, `choco install qemu` never ran, so the run could not say whether an emulator can be
  obtained on this image -- it could only say the first file matching a name is unusable, and said it in a sentence
  that read like the stronger claim. Acceptance is now one test applied to every candidate, before and after the
  install: the first non-empty line of `--version` must match `QEMU emulator version`, which is exactly what
  `EmulatorGuestBackend.ProbeAsync` asks, so a binary the step hands on has already survived what the application
  will do with it. No first-hit exit anywhere; `winget` measured with `Get-Command` instead of assumed in either
  direction; `choco_exit` filed before any refusal so the next run is a statement about the feed and the runner's
  permissions rather than about a search; every rejected candidate named in `refusals.txt` and in the error
  annotation; and a step that finds nothing still ends `exit 1` with a reason. Held by
  `LaunchEvidenceTests::test_an_emulator_is_accepted_on_its_banner_and_never_on_its_name` (30 to 31 cases), which
  fails six ways against `d24dca6` and none here. Whether the application can be given a usable emulator on a
  hosted Windows runner remains **unmeasured** after six attempts, and remains the only question this job answers.

- **The parse gate died of a parse error, and the step that reports proof was found printing it unconditionally.**
  `46461278388` (push, job `142000905853`) and `46461298572` (PR, job `142000474284`) at `48b60d8` failed in
  `Parse every PowerShell step of this job…` with *no* `parse failure` annotation, and that silence is the
  diagnosis: the gate's own last statement was
  `Add-Content -Path $env:GITHUB_OUTPUT -Value 'parsed=' + $blocks.Count`, where a command argument ends at the
  literal and the trailing `+` is an unexpected token, so the block was rejected, no statement ran, and
  `refusals.txt` was never written for the upload step to find. Parenthesised now, and
  `LaunchEvidenceTests::test_pwsh_blocks_hold_the_three_things_a_parser_would_reject` refuses the shape in any
  `pwsh` block of the workflow: brackets balanced, single quotes even, never a quoted literal followed by an
  operator in argument position. It reads only blocks preceded by `shell: pwsh` — whole-file scanning flagged a
  bash `case 8.0.4*)` pattern as an unbalanced paren, which is why the scope is explicit and the extracted count is
  asserted (21 blocks, so a subset cannot certify scripts nobody read) — finds exactly the line that broke at
  `48b60d8`, and nothing here. The worse half of the same run: `Say what this job proved, and what it did not`
  went green while printing a five-sentence `proved:` list of *literals*, including that `PC5.exe` had started a
  real Linux guest, on a job that had chosen no binary and provisioned no emulator. Every affirmative line now
  sits inside a guard that reads back that stage's own output (`steps.exe.outputs.sha256`,
  `steps.qemu.outputs.path`, `steps.kernel.outputs.sha256`, `steps.cc.outputs.spec`,
  `steps.image.outputs.record_sha256`, `steps.runs.outputs.bootid`), a stage that produced nothing prints
  `STOPPED AT` with its reason, a run with no boot id prints `NOTHING was proved about a guest on this run`, and
  the named refusals are echoed back out of `refusals.txt` when that file exists. `WiringTests` gained
  `test_an_affirmative_claim_in_the_verdict_sits_inside_the_guard_that_earned_it` (16 cases, proved non-vacuous by
  un-indenting one claim line), the parse step gained `id: parse` so the verdict can name the step that killed the
  job, and the compiler step lost a refusal-log write sitting unreachable after its own `exit 1`. What this run
  does **not** answer: QEMU provisioning on the hosted runner, which is still unmeasured after four attempts, all
  of them workflow defects. See `docs/TEST_RESULTS.md` §85 and the launch record's Entry 59.

- **A step read its own output, the platform handed the expression text to the shell, and the job's own new parse
  gate caught it.** `46459142100` (push) and `46459155506` (PR) at `56f8556cb` failed in
  `Parse every PowerShell step of this job…` — not with a provisioning complaint and not silently: the gate ran,
  called the runner's parser over each of the job's scripts, and filed
  `parse failure in this job's own script: step 7 at 31:50 — Use \`{\` instead of \`${\` in variable names`, which is
  what a `::notice::` line in the image step became after it interpolated `steps.image.outputs.record_sha256`
  inside its own step. An expression GitHub cannot resolve is not a workflow error: the raw text goes to the shell,
  and a leading dollar-brace there is a malformed variable reference that stops the whole block from parsing. In an
  `if:` the same mistake is quieter and worse, because empty evaluates false and the step just never runs. The
  interpolation is gone — one PowerShell variable, computed once, used by both the `GITHUB_OUTPUT` line and the
  notice — and `WiringTests` gained `test_no_run_block_reads_an_output_that_cannot_exist_yet`, which requires every
  `steps.<id>.(outputs|conclusion|outcome)` a step reads, in its script or its condition, to name an id written by
  an *earlier* step of the same job. It reports exactly one hit on `git show 56f8556:…` and none here; the class is
  15 cases and `record.json` recomputed the list. The artifact step succeeded for the first time, because
  `refusals.txt` was there to carry, which is the §82 fix doing its job.

- **An apostrophe ended a PowerShell string, so the step never started, and the run reported a bare exit code.**
  The first provisioning step of `app-guest-boot` at `aacc214` (`46456886621` push, `46456903427` PR, both
  `failure`) printed no `::error::` and left no file behind, because its script contained
  `'… so PC5's own probe would refuse it …'` — in PowerShell a `'` closes a single-quoted string, so the parser
  rejected the whole block before its first statement executed. The artifact step then filed the louder of the two
  annotations (`No files were found with the provided path`), which is a red herring about a job that had not
  provisioned anything. The digest step above it *did* work — `PC5.exe under test: 68B6795E…C077, 280576 bytes,
  tied to the packaging job by 1 digest(s) filed in app-windows-evidence.json` — so the previous cycle's fix is
  confirmed on a real runner. Two things follow. The job now parses itself: a third step hands every `run: |`
  block of `app-guest-boot` to the runner's own
  `[System.Management.Automation.Language.Parser]::ParseInput` and ends the job with line, column and message
  before anything is provisioned, refusing to pass if it finds fewer blocks than the job has. And the rule has a
  portable half — `tests/test_pc5_app_structure.py::LaunchEvidenceTests` now walks every `pwsh` block of both
  jobs, skipping comments and double-quoted strings, and flags a closing quote followed by a letter; it reports
  two hazards in `aacc214` and none in the tree that fixes it, which is the only form of proof that a scanner is
  not decoration. `tests/test_pc5_app_structure.py::LaunchEvidenceTests` is 29 cases, and the record's entry for it
  was recomputed rather than incremented by hand.

- **`app-guest-boot` refused the `PC5.exe` its own workflow had just built, and the reason was a width.** Run
  `46416934222` (and its PR twin `46416947980`, both at `3507034e6`) died in "Choose the binary by digest, not by
  path": the step required the full 64-hex SHA-256 to appear in `app-hashes.txt`, which the packaging job writes as
  `"{0,-12} {1}" -f (Get-FileHash …).Hash.Substring(0,12), $_.Name` — twelve digits per sibling, because that file
  is a listing and not a proof. The consumer now ties the bytes to the digest the packaging job files *in full* in
  the same artifact — `app-windows-evidence.json`, through `launch.sha256` and any `sha256:<64 hex>` entry in
  `artifacts[]` — and cross-checks the listing at the width the listing actually has, naming which instrument tied
  it. A missing `PC5.exe` line, a record with no digest, and a digest that disagrees are three refusals with three
  sentences. The upload step is conditioned on `steps.exe.conclusion != ''` instead of `always()`, and every
  refusal from that step onward appends to `build/guest-boot/refusals.txt`: the run's second red
  (`No files were found with the provided path`) was an artifact step asking for files of a job that had
  provisioned nothing, and it sat on top of the reason. Each run also reads its own `settings.json` back from disk
  and files `backend_read_back` / `record_read_back`, because a PascalCase key in that file would bind to nothing
  and the "positive" run would then be a fallback refusal narrated as a backend selection. New gate in
  `tests/test_ci_annotations.py::WiringTests`, derived from the producer's own truncation and verified to fail
  against the pre-fix workflow text.

- **One of the two defects the previous cycle's review reported was the review's own.** The audit of `44c7d72`
  claimed the bot's commit had filed `docs/evidence/real-guest/44c7d7237/` "with every member file and no
  `bundle.json`". The commit was fine: `git ls-tree -r origin/arena/5e36f38b-pc5 -- <dir>` listed
  `bundle.json` beside 20 members, and the *working tree* was simply still at `44c7d72`, which is not the same
  thing and should not have been reported as one. After `git merge --ff-only`,
  `tools/evidence_bundle.py verify --bundle docs/evidence/real-guest/44c7d7237` exited 0 with
  `20 member(s), verdict e2_earned=True (11/11 criteria met)`. The lesson is written where it can bite again: read
  the ref before judging the commit.
  The second finding was real and is fixed in the same commit: `windows-app.yml`'s "this job did not prove" block
  still described the pre-`70ef65e` composition ("the emulator backend is not wired into the shipped application's
  lifecycle yet") and did not name the one fact that makes the whole block true — no job anywhere passes
  `--guest-boot`. It now names both, and says that the emulator path is built and unit-tested on Windows but never
  executed there. `.gitignore` gained `.arena/`, whose absence is how 140 sandbox files entered a previous commit.

- **The fix for the two red assertions did not compile, and its commit forgot a directory.** The runs at
  `b6d959b3c` printed `CS1501: No overload for method 'Null' takes 2 arguments`: the newly added
  `Assert.Null(truncated.Record, "...")` reached for a message form xunit does not have, so the assertion is
  one-argument now and its reason lives in a comment above it, where the code runs before the assertion rather than
  in a slot that does not exist. The same head also failed `test_the_record_understates_no_gate_of_its_own` with
  `12 != 11`, because the commit staged `git add -A -- app docs` and left `tests/` behind: the record was updated
  with a gate that had never been committed. `make check` was green throughout, since a local run reads the working
  tree and a hosted job reads the commit - which is the asymmetry the gate exists to close.

- **Two assertions that had never compiled were wrong in two different ways, and the second one
  changed the reader rather than the test.** The first head on which `PC5.Core.Tests` ran
  (`46386286046`, `46386297331` at `937d48b3d`) reported `Failed: 2, Passed: 85, Total: 87`, both
  failures in `GuestImageRecordTests`. `ASizeOrDigestThatCannotBeCheckedIsRefusedRatherThanRepaired`
  passed `sha256: "abc123"` *unquoted*, which is invalid JSON, so the reader answered with its
  parse refusal and the case measured a different rule than its name claimed; the fixture now
  writes a quoted value, asserts `Record is null`, and asserts the refusal names
  `` `kernel.sha256` `` and quotes the value back. Reading the failure back also exposed a
  weakness the test could not have caught: one sentence covered a bad size, a bad digest and a
  missing path, so `BuildEvidence` now refuses each half by name
  (`` `kernel.bytes` is `not-a-number` `` …) with the clamped value quoted
  (`Clamp`, 24 characters, so a 4 KB paste cannot turn a one-line refusal into a wall of text),
  and the general sentence remains only as a floor for the path that no specific check fires —
  a refusal with nothing to say is a silence with an exit code.
  `ABuilderRecordLoadsIntoAnImageAMarkerAndACommandLine` asserted `"guest-evidence.json"` in
  `Image.Origin`, and the assertion's own error was the design error: `Origin` is the string that
  reaches the window's claim line and `GuestSessionRecord`'s `origin` field, and the reader was
  overwriting the builder's `kernel.origin` sentence — for the real image, *"the host
  distribution's Linux kernel, copied into build/guest by tools/guest_image.py; not committed, not
  built by PC5, and not PS5 material"* — with a synthesised pointer. `OriginOf(root, recordPath)`
  now returns the builder's words when the record carries them and the path only as a fallback,
  and the record and the image ask the same helper so they cannot answer that question
  differently. The test asserts the builder's sentence survives.- **Ten of eleven criteria were met at `30a51e1`, and the two things standing between that and E2 were
  a placeholder in a record and a monitor request nobody could hear.** The `real-guest` job at
  `46363632540` / `46363626206` judged a real boot for the first time: the builder said nothing about
  the payload, both boots of both twins logged a nonce-bearing completion line, and the decider's only
  refusal was `emulator_ran_this_guest unmet: serial logs; expected 'unread-from-bzImage-header'` — a
  sentence about this repository's own fallback, not about the guest. The version was unreadable in the
  header and absent from the staged file's name, because the job stages `/boot/vmlinuz-*` as
  `$dir/kernel-src`; the stage now keeps the source's name, and `kernel_identity` can also take the
  build's name from the `modules/<version>/` directory holding a digest-identical `vmlinuz`
  (`module-directory-digest`, with two matching versions refused back to `none` rather than settled by
  sorting). The decider no longer quotes the placeholder: it says the image names no build. The C# half
  was the stop — `ended=True graceful=False` on all four boots, because `system_powerdown` is the only
  thing `RequestGracefulShutdown` ever wrote, and a distribution kernel services that ACPI event from a
  loadable module an initramfs with no loader cannot ask for; a gate that cannot be passed is a wall, so
  the write is now `system_powerdown\nquit\n` (guest first, so a kernel that can answer does; the
  emulator second, because that request can always be honoured) and the detail speaks about the emulator:
  `emulator honoured its monitor and exited`, with the other branch naming both ways an unacknowledged
  stop happens so a guest that leaves before the request lands is not filed as a `Kill`. The shutdown
  vocabulary is asserted by `tests/test_pc5_app_structure.py` in three files at once now, which is how the
  counts in this record moved to 11, 12 and 26 — `test_the_record_understates_no_gate_of_its_own` failed
  first and was right. E2 stays unearned and the ceiling is `application-builds (E1)`: nothing here has a
  `qemu` to ask. §75 and entry 49.

- **Two defects in the tooling that §74 filed, both found by CI rather than by reading: the type name,
  and a guard that read the compiler's byte layout as if it were the guest's output.** At `9dc51a9`
  `app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs:270` said `new EmulatorGuestBackend(` where the
  type is `EmulatedGuestBackend` (the *file* is `EmulatorGuestBackend.cs`), so `CS0246` reddened
  `PC5.Core builds and tests cross-platform` and `PC5.exe builds and packages on Windows` before a test
  could run. On both `real-guest` twins the new builder guard refused a sound image — `guest-image:
  refusing: … '/procmissingPC5-GUEST-BOOT-COMPLETE'` — because `marker_collisions` cleared its printable
  accumulator only on a run long enough to matter, so two short literals crossed their NUL separators and
  were glued onto the marker before the verdict. A printable run in `.rodata` is not a printable string a
  guest can print: `flush()` now happens on every non-printable byte, the runner's exact layout
  (`/proc\x00missing\x00` then the bare marker) and a pile of short runs are in
  `test_the_collision_rule_judges_the_artifact_and_not_a_naming_style`, and the mutation still bites — a
  stub compiler building the old `PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` is refused with exit 2, leaving no
  archive and no record. `Ran 1578 tests in 124.080 s` over the tree as filed.
  `real-guest.log=672B` and `No gate log held a verdict` were the *correct*
  sentences about that log: the decider never ran, so no level moved and E2 stays unearned
  (`application-builds (E1)`). Locally after the fix: `Ran 1578 tests in 122.306 s`, `OK (skipped=141)`,
  every gate green. Entry 48 of the launch record and the dated note at the end of
  `docs/TEST_RESULTS.md` §74 carry both measurements.

- **`tools/guest_image.py` wrote a twelve-field cpio header into a thirteen-field format, which is why no guest
  ever booted.** newc is `070701` followed by `ino, mode, uid, gid, nlink, mtime, filesize, devmajor, devminor,
  rdevmajor, rdevminor, namesize, check` — thirteen — and the writer, its reader and `HEADER_BYTES` all agreed on
  twelve, so the round trip, the `--check` re-read and the self-test passed while the kernel refused the archive:
  four boots across two twins at `c3e7f3d` printed `VFS: Unable to mount root fs on unknown-block(0,0)` and never
  printed `Unpacking initramfs`. `busybox cpio -itv`, an implementation with no shared author, named it in one
  line (`unsupported cpio format, use newc or crc`) after reading one member with an empty name. `FIELD_COUNT` is
  13 and `HEADER_BYTES` 110; a char device's numbers are split across `rdevmajor`/`rdevminor` as the format says
  (the first attempt masked the minor with `& 0xFFF` against a `& 0xFF` packing and produced `dev/console` at
  `(5, 1281)`, caught by the new test). `tests/test_guest_image.py` now walks the archive with the field names
  written out a second time inside the test, requires the walk to consume the file exactly, asserts `init` at
  `0o100755` and `dev/console` at `0o20666`, and cross-checks with busybox where the host has it; reverting the
  writer to twelve fields turns it red with `bad cpio magic at byte 104`. The job's own witness was also wrong —
  it ran `cpio --newc --list`, which GNU cpio answers with `EX_USAGE` (64), so a refusal of *the command line*
  and a refusal of *the archive* shared one exit-code space; the step now uses `cpio -i -t -v` and checks cpio's
  words first, printing `UNVERIFIED rather than cleared or accused` on a usage error. Nine cases. `make check` went red once on this change — `Ran 1569 tests … `FAILED (failures=1)`, from `test_the_record_understates_no_gate_of_its_own`, because the launch record still claimed eight — and green after the record was reconciled, `Ran 1569 tests in 121.778 s`, `OK (skipped=141)`; both passes are filed. See `docs/TEST_RESULTS.md` §73.
- **Six red cases from the guest backend's first hosted execution, each attributed rather than smoothed
  over** (`ae9bdcc` → `9f83fda`, where both twins are green). `Failed: 6, Passed: 70, Total: 76` on `ubuntu` and `windows-latest` alike:
  three Stop/orphan cases handed the backend a launcher that wrote nothing and so were refused a boot by the
  promotion rule (a mis-written test caught by the rule it was meant to exercise), two asserted a paraphrase
  of a message instead of the message, and one asked the `E1` claim sentence to contain "not PS5" — which it
  must not, since that wording belongs to `E2`. The status detail gained an explicit three-way shutdown clause
  (`still alive after Kill, orphan suspected` / `guest answered its monitor and exited` / `terminated by Kill,
  no monitor acknowledged it`) so a kill can never be described as a graceful stop, and a gate now pins all
  three strings plus the `stopAcknowledged = process.ShutdownWasGraceful && !orphanSuspected` derivation.
- **A shipped miscitation, corrected at its source.** `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md` §6a called the
  generic-guest route "EXP-BE", but §7 of the same file reserves that id for the update/recovery package
  reading and gives the guest-boot instrument the id EXP-BF; the §6a sentence, the `Pc5TestBackend` and
  `TestBackendLifecycleTests` comments and the new `GuestEvidenceTests` docstring now name EXP-BF, and the
  §7 row records "instrument landed, guest not yet booted" where a proposal used to sit.

- **Both `build` twins agree at `bd2533e`** (`M23`). `build and verify` passed on the pull request
  (`46295617449`) and on the push (`46295609125`) — the pair that had disagreed at `00fecdf`, and was cancelled at
  the two heads in between because a push to this branch cancels the in-flight runs of the previous head. The PR
  twin's job carries three annotations, levels `notice` and `warning`, none a failure, summary `OK
  (skipped=13)`; `blockers[0]` of the launch record is closed with that sentence and with its limit stated in the
  same breath — the channel does not say whether the five TSS batteries ran or skipped on that runner, so no
  per-battery verdict is invented from a job summary.

- **A test that was measuring its runner, and the green that proved it** (`M23`). At `00fecdf` the `windows app`
  workflow passed on both twins while the push twin's `build and verify` failed with
  `ImportError: Failed to import test module: tests/test_tss64.py` — `AssertionError: cannot place 1048576 bytes at
  0x40000000 for the host test (mmap returned 139645291679744)` — and the pull-request twin of the *same commit*
  passed. The file demanded a fixed host `mmap` at module scope, and demanded it with `MAP_PRIVATE_ANONYMOUS_NOREPLACE`,
  whose `0x100` is not Linux's `MAP_FIXED_NOREPLACE` (`0x100000`), so the kernel was free to relocate and the test
  called the relocation a repository defect before `unittest` had collected a single case. `_slab` now asks with
  `MAP_FIXED_NOREPLACE` first, records `HOST_RAM_ERROR` instead of raising, and the five batteries skip with the
  host's own words — a skip that quotes the refusal, never a deleted assertion. Three cases in
  `Tss64HostContractTests` pin all of it: no module-level `_slab`, the strict bit present, and the refusal path
  raising `SkipTest` with the host's sentence in the reason. `Ran 25 tests OK` in that file, `Ran 1528 tests OK`
  for the suite, and no statement about PC5 moved.
- **The launch step's colour is now its own verdict** (`M23`, `M24`). Run `46282286945` arrived with the state
  filed inside the launch record — `started=True exit=0 timedOut=False initialized=True marker-chars=75
  record=True`, no defect clause, no tail error, both exit branches silent — and the step was still red, because
  `shell: pwsh` propagates `$LASTEXITCODE` from the last native command, which in this step is an instrument
  probe. The step ends with `if ($started -and $initialized) { exit 0 } else { exit 1 }` and a gate refuses
  anything else as its final act, so no future run's red launch step can be a leftover code again.
- **A step's own state is filed, not announced** (`M23`, `M24`). Runs `46271956955` and `46271947545` showed the
  narrowed audit holding — `launch record: verified`, no `record audit incomplete`, `exit=0`, PC5's marker line on a
  second commit — with the launch step still red on `Process completed with exit code 1.` and every sentence that
  explained it past the job's 30-annotation ceiling. The launch step now builds `started=… exit=… timedOut=…
  initialized=… marker-chars=… record=…` once, writes it back into the launch record as `step_state` beside
  `step_self_check` and `step_tail_error`, and the recorder prints them inside `launch record:`, the notice that
  has arrived from every run. The step's audit loop and its write-back are guarded, so a terminating error is
  named in the record instead of becoming an exit code, and `not attempted` now reads as the absence it is —
  `no dialog was opened before the answer` — only on a run that answered. No cause is claimed for the red step.
- **The launch is verified, and the ceiling says so anyway** (`M23`, `M24`). Runs `46267691162` and `46267684511`
  executed `WindowsAppSDKSelfContained=true`: `process created=True pid=5324 exit=0 timedOut=False`, PC5's own
  `pc5.selfcheck.result ok` written into a log under the `PC5_HOME` the step set; the deadline sweep that
  reads a box never ran, so the prompt's absence is an inference from the exit code rather than a sighting, and
  a `PC5.exe` that grew `152064` -> `280576` bytes because it now carries the runtime it used to ask for.
  `startup_sequence` moves `application initialization`, `a WinUI type resolved` and `clean shutdown` to `proven`;
  the level stays `application-builds (E1)` because `E2` is *a generic guest boots* and the application's own log
  named its ceiling, so the record files a `ceiling_refused` block instead of a promotion. Two defects of this
  branch's own came out of the run and are fixed here: the launch audit demanded `cpu_at_deadline` — a field only
  a parked child can supply — and so called a verified launch incomplete, and instrument G's states sat inside the
  parked-child branch, so an answered run read as a broken dialog reader. The launch step now prints
  `launch step state: started=… exit=… timedOut=… initialized=… marker-chars=… record=…` before its verdicts.
  No window, no guest, no package.
- **The refusal had a cause, and it was a question**: nineteen waits were an install prompt (`M23`, `M24`). Run
  `46265659235` and twin `46265655032` read the dialog's controls and the parked stack in the same step:
  `This application requires the Windows App Runtime … (MSIX package version >= 6000.242.101.0) … Do you want to
  install a compatible Windows App Runtime now?` under `Bootstrap.TryInitialize` ← `PC5!…BootstrapCS.AutoInitialize
  .AccessWindowsAppSDK()` ← `PC5!<Module>.cctor()`, identical for the apphost child and the apphostless route. So
  the process was never slow or crashing: the SDK's auto-initializer, compiled into `PC5.dll`, asked a headless
  session to click `&Yes`. The correction is one property — `<WindowsAppSDKSelfContained>true</WindowsAppSDKSelfContained>` in `app/src/PC5.App/PC5.App.csproj`, the framework-dependent path that prompt
  belongs to replaced by a carried runtime, with no version, identity or manifest movement and the verified
  `Microsoft.WindowsAppSDK 1.6.2` pin untouched — shipped with its measurement wired (`dialog_body_texts`,
  `child_stack_top`, the self-check marker) and gated so the property cannot exist without the sentence that
  justifies it. `Ran 1519 tests OK (skipped=148)` locally; no launch observed and the ceiling stays
  `application-builds (E1)` until a marker line says otherwise.
- `app/tests/PC5.Core.Tests/ServiceRegistryTests.cs` — the file's own compile error, reported by the
  runner: `Assert.StartsWith("FirstOwner", …, "…")` tried to bind to an overload xunit does not have
  (`CS1503: Argument 1: cannot convert from 'string' to 'System.Memory<char>'`), which turned the
  Windows job red for the wrong reason. `Assert.Contains(string, string, StringComparison)` exists and
  `Assert.StartsWith(string, string, string)` does not; the assertion is spelled out instead, so it
  fails with its own sentence. `EXP-AA` records it, and records that the same run proved the topology
  fix — `app-windows` reported its own verdict where it had reported `skipped`.
- `app/src/PC5.Core/Services/ServiceRegistry.cs` — the message thrown on a duplicate registration named
  the wrong party: `$"service {typeof(T).Name} is already registered by {service.GetType().Name}"`
  interpolates the *incoming* instance, so refusing `SecondOwner` for `IEngine` reported that the
  contract was already held by `SecondOwner`. The behaviour was always right and the explanation was
  not, which is what the new `ServiceRegistryTests` case caught: it asserts the noun the phrase
  `"already registered by"` governs, not merely that something threw. The sentence now names the
  holder and mentions the newcomer after a semicolon, and the next step still says which of the two
  lines to delete — `rather than the first`, asserted as well.
- `.github/workflows/windows-app.yml` — `app-windows` no longer carries `needs: core-portable`. The run
  at `a2a20c8` is the demonstration: one failing xunit case in the portable job made the Windows job
  report `skipped`, so `Build PC5.exe` went unmeasured for a defect in another job's *test step* — the
  topology defect `EXP-N` records as fixed, which it was for the repository gates and not for this edge.
  `needs: []` is explicit, `test_the_windows_job_cannot_be_erased_by_the_portable_one` reads the graph
  from the file's own text (no `yaml` import: pyyaml is not guaranteed on every host, and a gate that
  cannot import is a gate that quietly stops), and nothing may sit downstream of `app-windows` either.
- `docs/EXPERIMENTS.md` — `EXP-Q`'s row had been rendering as a truncated row plus a stray paragraph
  since `fe57972` annotated it *in place*: the script's matched text ran 1,298 characters past the
  intended end, so the row lost four cells (Status, Evidence, Next) and the annotation landed between
  `EXP-U` and `EXP-V`, where a markdown table reads it as prose. The row is restored from `fe57972^`
  rather than retyped, with only the annotation sentence inserted where it was meant to go, and the
  blank lines that split the register into headerless fragments are gone. The new table rule is what
  found it, which is the whole argument for checks over care: nothing was wrong with the row's
  *content*, and a human reviewing that diff saw a plausible table.
- `docs/PROGRESS.md` — three rows of the claims table had the same shape defect from earlier edits on
  this branch (`| Claim | Grade | Basis |` with the grade and basis merged into one cell, and the
  Windows-application row split across five lines). Repaired, and the two whose *content* had also gone
  stale — "not yet green on Windows", "49 of 50 … does not" — now say what the runs established, with
  the superseded sentence kept where it reads as history rather than as the current state.
- `tools/docs_check.py` — the new rule formatted its messages with `path.relative_to(ROOT)`, which
  raises `ValueError` for any tree that is not this checkout, and so broke on the fixture harness every
  other rule in the file is tested through. `relative()` falls back to the path as given, because the
  wrong reflex here was to loosen the rule to make the test pass.
- `docs/architecture/roadmap.json` — `M24`'s note claimed every one of its acceptance lines was
  asserted by a test in `app/tests/PC5.Core.Tests`. Grepping for the assertion disproved it for the
  duplicate-registration line, so the note now names the file that carries each one and says plainly
  which one needed a test written. This is the same mistake this changelog has recorded three times in
  other people's tools — a check that no longer checks, a gate that passes vacuously, a comment that
  promises a test that does not exist — and it is caught here by the only method that works: read the
  claim, then look for the thing it names.
- A gate written to keep the new annotation honest nearly shipped the bug it was meant to catch: the
  first draft interpolated `$rec.maximum_evidence_level`, `$rec.milestone`, `$rec.tests_passed` and
  `$rec.tests_total`, and `tools/app_evidence.py` emits none of those — `ConvertFrom-Json` returns
  `$null` for a missing property, so the step would have filed `evidence record: subsystem app-windows,
  status , tests /, claim ceiling` and looked like a record. `test_the_annotation_reads_only_keys_the_record_has`
  now reads the record's schema out of the tool and rejects any key the step uses that the tool does
  not write, and the step reads `status_reason`, `milestones`, `tests.passed`/`tests.executed` and
  `limitations[0]`, escaped against the workflow-command syntax that would otherwise swallow `%`.
- The structure gate added in the same window as the ADR-035 follow-up was written against a `read()`
  helper `tests/test_pc5_app_structure.py` does not define, and raised `NameError` on its first run.
  It is listed here because the failure mode is the one this project keeps meeting: a gate that errors
  is as blind as a gate that passes, and both look like a green line in a summary. `Ran 32 tests … OK`
  is now the only claim made about it, and the gate is exercised against a real violation.
- `docs/architecture/ARCHITECTURE_DECISION_RECORD.md` — ADR-035's decision text still read
  "MSIX packaging" while `PC5.App.csproj` declares `<WindowsPackageType>None</WindowsPackageType>`.
  The decision is not rewritten — ids and decisions that evidence is filed against are amended
  beside, never under — so a *Follow-up, recorded with the runs that settled it* section now carries
  the three things the runs established: packaging is `M29`'s, the pinned toolchain version is
  recorded because CI restored it, and the `AppxPackage` toolset is a Visual Studio component.
  `test_the_adr_amendment_matches_what_the_project_actually_declares` keeps the two files coupled.
- `.github/workflows/windows-app.yml` — its first hosted run (`46109038081`) failed twice over:
  the *File the evidence record* step piped into `tee build/app-evidence.json` in a directory
  only the (skipped) test step created, and two multi-line `run:` blocks passed a folded newline
  to the shell, which read `--logger …` as its own command. Both jobs now create their output
  directories first, every command is a `|` block with real continuations, and the structural
  gates run with `if: always()` so a compile failure no longer hides them. **The build itself
  still fails** — that is `app/`'s own state, not the workflow's, and it is now annotated.
- `README.md` (`2e5d39f`) — the licence footer said "GNU General Public License version 2
  only" while `LICENSING.md` grants `GPL-3.0-only` over a verbatim GPLv3 `LICENSE`.

## `main` — 2026-11-28

- **The CI evidence loop became self-acting.** Run `46104362009` (`workflow_run`) completed
  all 14 steps and wrote commit `9b20228` — authored and committed by `github-actions[bot]` —
  filing `docs/evidence/ci/46102447128.json` and updating the Hosted CI rows in `README.md`
  and `docs/ABOUT.md` from run `46102447128` (1382 host tests OK, 13 skipped). The bot's push
  triggered no further build: the loop terminates. (PRs #51–#54, merged as `c7234f7`,
  `c9226a7`, `70803cb`, `a79df48`.)

## `main` — 2026-11-26

- Licence model: `LICENSE` (verbatim GPL-3.0 text), `LICENSING.md` (the grant),
  `tools/licensing.py`, ADR-027, `tests/test_licensing.py` (PR #50 chain).
- Progress dashboard: animated completion figure and generated About page, with the gates that
  keep both true (PR #51).

## Earlier

- The boot/image corpus, the PSM registry, the ISO identity chain, the OVMF boot gate and the
  release-attempt history are recorded in `docs/` and `docs/evidence/`; this file starts where
  the transformation starts, rather than restating 442 files.
