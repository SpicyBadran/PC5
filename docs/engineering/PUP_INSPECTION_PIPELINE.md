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

`PC5.exe` asks the two questions it is allowed to ask, separately, in its host-capability report:

* `genuine-ps5-system-software-input` — `FirmwareArtifactProbe.Describe(settings.FirmwarePath)`: is the
  configured path a pointer, an unreadable payload, a payload that differs from the declaration, or a
  payload that matches it. Each state now gets its own meaning line; until this cycle the finding printed
  one constant sentence for all six, and constructed the probe with `null`, so a packaged app with a real
  1.4 GB package at its configured path reported that nothing was configured.
* `ps5-container-structure` — `PupContainer.Probe`: the bounded structural verdict from the same bytes,
  with the layouts it is consistent with and the entropy that decided an opaque table.

They are two rows on purpose. Input present and structure readable are different facts, and a user who
sees them merged will read "verified" as "bootable" — which is the sentence the readiness matrix exists
to make impossible.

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
   case can fail is a comment with an `if` in front of it;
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

## 5. What a report says when nothing is there

`absent` has two causes and they are not interchangeable in prose, only in ceiling: *no file at the configured path*
(the app's `File.Exists`, and CI's ordinary state when `FirmwarePath` is unset) and *a path that would not open*
(a directory, a permission refusal, an I/O error). Both bound themselves with "anything: the file was not read",
which is the shortest true sentence in the tool: while it is on the report, no claim about a container, a version or
a payload can be quoted from that report at all. A missing-path report that instead carries the *container* ceiling
is worse than no ceiling, because it asserts that a container was examined — which is the defect §112 exists to
record, found by a hosted xUnit case on a head where no local test could have seen it.
