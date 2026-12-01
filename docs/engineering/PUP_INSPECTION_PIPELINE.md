# The PUP inspection pipeline — from a tracked path to a filed record, on any host

| | |
|---|---|
| Question | what exactly happens, in order and with which rights, when PC5 inspects a firmware package — and what changes when the package is real instead of a pointer? |
| Why a separate page | the *rules* live in [`../PS5_SYSTEM_SOFTWARE_TARGET.md`](../PS5_SYSTEM_SOFTWARE_TARGET.md), the *findings* in [`../research/PUP_FORMAT_FINDINGS.md`](../research/PUP_FORMAT_FINDINGS.md), and the *contracts* in [`../architecture/PS5_PLATFORM_CONTRACT.md`](../architecture/PS5_PLATFORM_CONTRACT.md); this page is the operational path, so a person on a different machine can reproduce a record without reading the other three first |
| Tools | `tools/firmware.py`, `tools/pup_format.py`, `tools/pup_identity.py`, `tools/mkpup.py`, `tools/pup_fixture.py`; on the app side `FirmwareArtifactProbe` and `PupContainer` |
| Written on | 2026-12-01, at head `d33fff4` |

## 1. The path, with the rights each step needs

```
tracked path ──▶ lstat + read ≤64 KiB ──▶ classify ──▶ [pointer] ──▶ git plumbing ──▶ local LFS store
                          │                                                              │
                          └──▶ probe layouts / measure entropy                           ▼
                                                                    optional: batch probe of the remote store
                                                                              │
                                                                              ▼
                                                       docs/evidence/<date>-pup-identity/record.json
```

Every arrow is a read. Nothing in the pipeline opens the input for writing, creates a file next to it,
mounts anything, or contacts a host other than the repository's own LFS endpoint — and the endpoint's
answer is kept as three facts, with the presigned URL dropped in a pure projection.

| Step | Command | Rights needed | What it can prove | What it must not be used to say |
|---|---|---|---|---|
| 1. identify | `python3 tools/pup_format.py --input PS5UPDATE.PUP --json-out /tmp/r.json` | read one file | pointer / not-a-PUP / header readable / table opaque / truncated / unreadable | anything about contents, version or executability |
| 2. analyse | `python3 tools/firmware.py analyze --input … --json-out … --manifest-out …` | read one file | kind, size, entropy windows, printable strings, hash **and what the hash covers** | that a digest belongs to a payload |
| 3. record | `python3 tools/pup_identity.py --input … --json-out docs/evidence/…/record.json` | read one file, run `git` in the clone | git index/blob/history state, local store presence, declared vs measured numbers | that the payload exists anywhere |
| 4. attest (optional) | same, plus `--probe-store --repo-slug owner/repo` | one HTTPS POST to `github.com` | that the store names this oid, offers a download, and refuses a wrong size | that PC5 has read a byte of the payload |
| 5. retrieve (owner's call) | `git lfs install && git lfs pull --include PS5UPDATE.PUP` | write to the working tree, and space for the payload: this sandbox measured 18 GB free against a 1.4 GB object, so capacity is not the blocker here | the payload's own bytes, hashable against the declared oid | that anything inside is understood |
| 6. re-inspect | steps 1–2 again, on the fetched file | read | real magic, real table, real entropy — and, per the sources, `present-pup-opaque-table` | a version, unless a version string is read from these bytes and quoted |

Step 5 is the only one that writes, and the record it produces is still a *hash and a structure* record:
the payload itself stays outside the repository, as `.gitignore`'s `firmware/` entry already enforces.

## 2. What the Windows app does with the same question

`PC5.exe` asks the three questions it is allowed to ask, separately, in its host-capability report:

* `genuine-ps5-system-software-input` — `FirmwareArtifactProbe.Describe(settings.FirmwarePath)`: is the
  configured path a pointer, an unreadable payload, a payload that differs from the declaration, or a
  payload that matches it. Each state now gets its own meaning line; until this cycle the finding printed
  one constant sentence for all six, and constructed the probe with `null`, so a packaged app with a real
  1.4 GB package at its configured path reported that nothing was configured.
* `ps5-container-structure` — `PupContainer.Probe`: the bounded structural verdict from the same bytes,
  with the layouts it is consistent with and the entropy that decided an opaque table.
* `ps5-container-integrity` — `PupContainer.VerifyIntegrity(path, settings.FirmwareExpectedSha256, probe)`:
  whether the bytes at the path hash to what the *configuration* said they would, in one of five states —
  `not_requested`, `not_computed`, `not_a_payload`, `match`, `mismatch` — with the state's own ceiling
  printed as the finding's limit. Added in Campaign 31, because the API had existed since Campaign 30 with
  thirty-four tests and no caller: a reachable API is a different thing from a shipped one, and the
  hosted self-check (`integrity-finding-is-wired-and-bounded`) is now what holds the two together.

They are three rows on purpose. Input present, structure readable and bytes-as-expected are different facts,
and a user who sees them merged will read "verified" as "bootable" — which is the sentence the readiness
matrix exists to make impossible.

Three rules make the third row more than a string in a report:

* **The expectation is never read from the file it checks.** `Pc5Settings.FirmwareExpectedSha256` is absent
  by default, and `tools/pup_format.py::inspect` keeps `expect_oid` keyword-only with no default, so neither
  reader can volunteer the pointer's own `oid sha256:` as the thing to compare it against. The report *does*
  carry `oid_sha256`, because that is a fact about the file; the integrity block does not consume it. A tool
  that hashes a file and then checks the digest the file declared can only ever agree with itself, and it
  would print that agreement as `match`.
* **A malformed expectation is refused at the settings boundary.** `Pc5Settings.IsExpectedDigestShape`
  accepts 64 hex digits, with an optional `algorithm:` prefix, and `Problems()` refuses anything else — so
  `Save()` declines to write the file rather than let a 40-digit string arrive at a report as a `mismatch`.
  A mismatch is a statement about bytes; here the true statement is that nobody wrote a digest down. The
  CLI takes the opposite route on purpose, reporting `mismatch` beside a digest it can still recompute,
  because a diagnostic must print what it measured and the user is holding the file.
* **The three "no comparison happened" states stay three.** All of them print `unknown`, so the sentence
  beside them is the only thing that distinguishes "nobody asked", "this build declines to hash past
  `--max-hash-bytes`" and "these bytes are a pointer, not a payload". `WindowsHostProbe` writes one meaning
  arm per enum member, and a local gate parses the enum declaration to refuse a sixth state without one.

Neither finding touches the XAML layer, and that is deliberate: no local tool can compile the UI, so this
campaign extended the report the app writes to its own `Reports` directory and the self-check that runs
the same services, and left the window alone rather than shipping an unbuildable binding.

## 3. Reproducing a record on another machine

```bash
# from a clone of this repository, any OS, no .NET and no git-lfs required:
python3 tools/pup_identity.py --input PS5UPDATE.PUP --repo . \
    --json-out /tmp/record.json --probe-store --repo-slug SpicyBadran/pc5
python3 tools/pup_format.py --input PS5UPDATE.PUP --json-out /tmp/container.json
```

Expected on a checkout that has only the pointer: `container_verdict: "pointer-only"`,
`payload_available_in_this_checkout: false`, and a `remote_store` block whose `reachable` is `true` while
`size_attested_by_store` is `true`. On a host with no egress to `github.com` the last block instead shows
`reachable: false` and an error string — **which is a different finding, not a smaller version of the
same one**, and the record distinguishes them because the blocker for PC5 is the blob origin, not
`github.com`.

Two honesty rules live in that command line. `--probe-store` is opt-in, so no inspection silently makes a
network call. And the token, if any, comes from `PC5_LFS_TOKEN` in the environment and is never written
into the record: the field list the projection keeps is `object_named_by_store`,
`store_declared_size_bytes`, `actions_offered`, `download_action_offered`, `object_error`.

## 4. Adding a rule to the reader

The order is fixed by the cross-language fixture, and skipping it is what produces two readers with
different leniency:

1. change `tools/pup_format.py` (the analyst) and, if the rule is about bytes rather than about git,
   `app/src/PC5.Core/Firmware/PupContainer.cs` (the runtime reader);
2. add or adjust a case in `tools/pup_fixture.py` so the new verdict and its refusal both appear;
3. `make pup-fixture` — the expectations are generated from the Python reader, never hand-typed;
4. run the suite: `tests/test_pup_format.py` fails if the generated table and the reader disagree, and
   `PupCrossLanguageFixture.cs` is what the hosted xUnit run checks the C# reader against;
5. mutation-prove the rule: delete it, confirm exactly the matching case goes red, restore. A rule no
   case can fail is a comment with an `if` in front of it — and run the proof with `python3 -B`, or with
   `PYTHONDONTWRITEBYTECODE=1`, or after removing `tools/__pycache__` and `tests/__pycache__`. Python's
   source-mtime check for a cached `.pyc` is one second wide, so a mutant written in the same second as the
   file it replaces is *not* the code the suite runs, and the mutant survives for a reason that has nothing
   to do with coverage. Two of this campaign's ten mutants first appeared to survive exactly that way, and
   the honest reading of a survivor is "re-run with the cache gone" before it is "the test is weak";
   restoring from a copy under `/tmp` rather than from `git checkout` is the other half of the same rule,
   because the file being mutated is usually uncommitted and `git checkout` would hand back the old one;
6. if the rule changes what a reader may *conclude*, change the ceiling sentence in both files and nowhere
   else: `CEILING` in `tools/pup_format.py`, the `Ceiling…` constants in `PupContainer.cs`. `CeilingTests`
   proves the sentence reaches a report a user can print, and
   `test_the_ceiling_sentences_are_one_string_in_two_grammars` parses both grammars and compares the
   values. This order is not ceremony — the hosted run at `d33fff428` failed exactly one case, and it was a
   ceiling sentence on the branch for a file that does not exist (§112);
7. if you added a shared constant to `PupContainer.cs`, reference it from any *other* type in that file by
   qualified name. `PupContainerReport` is declared above `PupContainer`, so `= CeilingContainer` is a
   `CS0103`, and the only thing that will tell you is a hosted run — which then takes the real-guest job
   down with it, because that job builds its boot-driving backend from `PC5.Core` (§113).
   `PupContainerGateTests` parses the declaration and refuses the unqualified form, because someone wrote
   it twice.
8. when you add a state to one reader, add it to the *fixture* before you add a test for it. The list is
   `VERDICT_TO_ENUM` for verdicts and `INTEGRITY_TO_ENUM` for integrity states; the generator refuses a state
   with no counterpart, which is the only reason a rename in one language cannot become a silently dropped
   comparison. A state nobody can reach from a blob — `absent`, `unreadable`, both decided from the
   filesystem — is exempt, and the exemption is a named list in the C# test that a local gate reads back and
   requires each member of to be proved by its own filesystem case.
9. if the rule is about *whether bytes could be read at all*, the ceiling sentence is the deliverable, not a
   comment on it. Four verdict ceilings exist because four findings do, and each is one string held in two
   grammars: `CEILING_NOT_READ` / `CeilingNotRead`, `CEILING_UNREADABLE` / `CeilingUnreadable`,
   `CEILING_POINTER` / `CeilingPointer`, `CEILING_CONTAINER` / `CeilingContainer`. A branch that falls through
   to a default inherits a claim about a file it never opened.
10. an integrity finding is a separate record from a container verdict, and it may not be softened by a
    match. `not_a_payload` exists so that a pointer whose declared object id equals what the caller expected
    is filed as an agreement between two strings with its own ceiling; `not_computed` names the bound it hit
    and the flag that raises it; and neither state may grow a `computed_sha256`, because the number would be
    about 135 bytes of pointer text and would be read as a gigabyte's digest. `MAX_HASH_BYTES` is a parameter
    in both readers precisely so that a *refusal* can be put through the cross-language table, rather than
    asserted by whichever reader happens to own the test.

## 5. What a report says when nothing is there

There used to be one verdict here and two causes: *no file at the configured path* (CI's ordinary state when
`FirmwarePath` is unset) and *a path that would not open* (a directory, a permission refusal, an I/O error).
Both bound themselves with "anything: the file was not read", which was the shortest true sentence in the tool —
while a not-read ceiling is on the report, no claim about a container, a version or a payload can be quoted from
it at all. A missing-path report that instead carries the *container* ceiling is worse than no ceiling, because
it asserts that a container was examined — which is the defect §112 exists to record, found by a hosted
xUnit case on a head where no local test could have seen it.

Campaign 30 split the two causes into two verdicts, because the two findings send a reader to different places:
one says "point PC5 at a file", the other says "the file is there and PC5 was denied it". `absent` keeps
`CEILING_NOT_READ`; `unreadable` carries `CEILING_UNREADABLE`, "anything: the path exists and PC5 was refused
when it tried to open it, so no byte was examined". The split had to be made in both grammars at once, and the
reason is a platform asymmetry rather than a style choice: `os.path.exists` answers `True` for a directory and
`File.Exists` answers `False`, so the analyst already said `unreadable` while the app said `absent` about the
same path. The C# reader now tests `Directory.Exists` before its missing-file branch. What did not change is
the ban that started all of this: a report about bytes nobody opened may not be bounded by a sentence about
containers, and both not-read ceilings say so in their own words.
