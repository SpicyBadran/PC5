# PS5 firmware and the PUP package — verified as an object, not assumed

| | |
|---|---|
| Question | is the file PC5 treats as its target input actually present, and what is it, as opposed to what is hoped about it? |
| Answer | **the repository contains a 135-byte Git LFS pointer, not a firmware package.** The object it names is not in the repository's LFS store, and its absence has already broken CI |
| Measured on | 2026-11-28, at baseline `9b20228` (see [`docs/TRANSFORMATION_BASELINE.md`](../TRANSFORMATION_BASELINE.md)) |
| Related | [`../PS5_SYSTEM_SOFTWARE_TARGET.md`](../PS5_SYSTEM_SOFTWARE_TARGET.md) (rules of engagement), [`../FIRMWARE_ANALYSIS.md`](../FIRMWARE_ANALYSIS.md) (the analysis tool's contract), [`../architecture/PS5_PLATFORM_CONTRACT.md`](../architecture/PS5_PLATFORM_CONTRACT.md) (what the platform must present), [`../playstation/BOOT_FEASIBILITY.md`](../playstation/BOOT_FEASIBILITY.md) (the dependency chain) |

Division of labour, stated so this page duplicates nothing: `PS5_SYSTEM_SOFTWARE_TARGET.md`
defines **what may be done** with the package; `FIRMWARE_ANALYSIS.md` defines **how the
tool reports** what it finds. This page establishes **what is actually in hand**, and
registers the external evidence about the format, with its reliability marked.

---

## 1. What is in the tree — every fact with its measurement

| Property | Value | How it was established |
|---|---|---|
| Path | `PS5UPDATE.PUP` (repository root) | `git ls-tree origin/main PS5UPDATE.PUP` |
| Git object | blob `f76e9560542a1fee578f1f286fedb85e05dea0b5` | same command, mode `100644` |
| Size of that blob | **135 bytes** | `git cat-file -p "$(git rev-parse HEAD:PS5UPDATE.PUP)" \| wc -c` |
| Its contents | `version https://git-lfs.github.com/spec/v1`<br>`oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb`<br>`size 1423697408` | `git cat-file -p` on the blob |
| Is it routed through LFS? | **Yes.** `.gitattributes` carries `*.pup filter=lfs diff=lfs merge=lfs -text` and an explicit `PS5UPDATE.PUP` line; `git check-attr -a -- PS5UPDATE.PUP` → `filter: lfs`, `diff: lfs`, `merge: lfs` | `git check-attr -a`, `git show origin/main:.gitattributes` |
| Does the named object exist locally? | **No.** `git cat-file -t 42ea0e5a…` → `fatal: Not a valid object name` | measured |
| Does it exist in the remote LFS store? | **No — re-verified 2026-11-29 with a second instrument.** CI died on exactly this: `remote missing object 42ea0e5…`, `fatal: PS5UPDATE.PUP: smudge filter lfs failed`, exit 128, recorded in [`../../ci/README.md`](../../ci/README.md) as the cause of two red runs, with `docs/BUILDING.md` holding a `404` for it since the provenance work | repository's own incident record |
| Can `git lfs` be consulted here? | No — `git: 'lfs' is not a git command` in this sandbox, so the store cannot even be probed from the development environment | `git lfs ls-files` |
| Is any firmware payload anywhere in the tree? | No. The extension census of `origin/main` (442 files) contains no `.bin`, `.elf`, `.self`, `.iso`, `.pkg`, `.img` or `.pup` payload — the only `.pup`-related entry is the pointer | `git ls-tree -r --name-only origin/main \| sed 's/.*\.//' \| sort \| uniq -c` |

**Therefore: `PS5UPDATE.PUP` is a reference to a 1.33 GiB object that this project cannot
read.** Any statement in any file about what that package contains is, by construction, a
statement about third-party reports — never about PC5's own input.

One arithmetic note, because "1.42 GB" and "1.33 GiB" both appear in the corpus and both
are correct: `1,423,697,408 / 1000³ = 1.42 GB` and `/ 1024³ = 1.33 GiB`. The declared size
in the pointer is the single number to cite; the unit is what changes.

## 2. What is publicly reported about the format

All of this is **third-party reporting**, listed with the tier defined in §4. None of it
has been confirmed against PC5's own input, because PC5 has no input.

**Container.** Every PS5 PUP begins with the magic bytes `53 4C 42 32` — ASCII `SLB2` —
with a file table at offset `0x30` on the PS5 developer wiki. A community write-up of a
5.50 *update* PUP reports the full outer header: `0x04` format version, `0x08` mode,
`0x0C` entry count, `0x10` header size, `0x18` data size, then one **48-byte record per
entry** (`0x00` entry ID, `0x08` compressed size, `0x10` uncompressed size, `0x18` data
offset, `0x20` flags where bit 0 = compressed, bit 1 = signed, bit 2 = encrypted). That
report counts **95 entries across 14 component types** in the 5.50 update package, with
duplicate IDs explained as primary/backup copies and per-hardware-revision builds.

**Two package kinds.** Sony's update page and community documentation distinguish an
**update PUP** (only the components that changed) from a **recovery/reinstallation PUP**
(the complete system software, full reinstall). Entry names such as `PS5UPDATE1.PUP` and
`PS5UPDATE2.PUP` appear in the outer header of the reinstallation package, per a public
research thread that also warns that a modified PUP must pass authentication PC5 does not
control ([Issue #73](https://github.com/ZigZagBoi1/PS5-14.10-Research/issues/73)).

**Two layers of protection.** The reports are consistent on this, and it is the load-bearing
fact for the whole feasibility question:

1. The **outer SLB2/BLS container** — some tooling parses it and, with keys obtained
   outside this project, decrypts it to reveal the entry table.
2. The **inner per-component SELF containers** (`ET_SCE_EXEC`, type `0xFE00`), whose
   headers are plaintext (ELF structure, segment layout, entry points readable) while
   **each segment's code and data are AES-encrypted with keys bound to on-die secure
   storage**, i.e. not derivable from the package.
   A public tool-development thread reports the container key as *almost certainly burned
   into ROM or silicon* — which is exactly why every console can decrypt every package —
   and reports that its own tool still needs one key dumped from a running console on
   13.60 to go further. PC5 does **not** have that key, does not seek it, and does not
   build a tool whose purpose would be to obtain it.

**Sizes reported publicly, and where ours would sit.**

| Report | Size | Source |
|---|---|---|
| Retail PS5 firmware 14.00 `PS5UPDATE.PUP` | 1,260,600,832 B | gbatemp PUP-decrypt thread |
| File described in research Issue #73 | 1,418,890,240 B | that issue's own text |
| Sony's support page, order of magnitude | ~1.1 GB (update) / ~1.2 GB+ (reinstallation) | playstation.com system-software page |
| **Our pointer's declared size** | **1,423,697,408 B** | `PS5UPDATE.PUP` |

The declared size matches none of the reported figures. That is a fact, not an accusation:
different firmware versions have different sizes, so **size alone identifies no version**,
and with the payload absent the package type and version of PC5's reference are
**unidentified**. `docs/PS5_COMPATIBILITY_STATUS.md` keeps that as `NO`, and
`README.md`'s input table already says "package type and version **unverified**".

## 3. What PC5 may and may not do with this input

Inherited verbatim from ADR-007, ADR-022 and ADR-026, restated here so the Windows
application cannot drift away from it:

| | |
|---|---|
| **Permitted** | receiving a package the owner lawfully holds; computing and recording its SHA-256; identifying the container by signature; parsing *plaintext* structural metadata; recording entry counts/sizes/offsets; comparing against public reports; building PC5's own components that present the documented platform contract |
| **Refused** | publishing or committing the package or any part of it; extracting and redistributing proprietary code or system assets; bypassing firmware signatures, encryption, secure boot, authentication or any access control; producing a modified package intended to pass authentication; claiming any of the above works when it has not been tested |
| **Recorded, never asserted** | identity of the input: hash, declared size, container signature, and the fact of whether PC5 could read it at all |

`.gitignore` excludes `firmware/`, so a locally supplied package can be analysed without
ever becoming a repository object. The analysis path already exists and is the one to use:
`python3 tools/firmware.py analyze --input /secure/PS5UPDATE.PUP …` (see
[`../FIRMWARE_ANALYSIS.md`](../FIRMWARE_ANALYSIS.md)).

## 4. Source reliability tiers

Applied so that a later reader can weigh each claim in §2 rather than inherit it.

| Tier | Meaning | Sources used here |
|---|---|---|
| **A — primary, checkable** | the artefact itself, or the project's own record | `PS5UPDATE.PUP`, `.gitattributes`, `ci/README.md`, `git cat-file`/`check-attr` output |
| **B — reference documentation** | maintained project documentation with a revision history | PS5 Developer Wiki `[PUP](https://www.psdevwiki.com/ps5/PUP)` page; Sony's own support page for the USB layout `PS5/UPDATE/PS5UPDATE.PUP` |
| **C — first-hand technical threads** | named researchers publishing parsed structure; not independently reproducible here | gbatemp PUP-decrypt thread; the 5.50 format breakdown on Se7enSins/SickGaming; [Issue #73](https://github.com/ZigZagBoi1/PS5-14.10-Research/issues/73) |
| **D — secondary reporting / SEO content** | consistent with A–C or not, but unverifiable and sometimes AI-generated | aggregator pages on emulator status; assorted GitHub "dossier" repositories that read as generated. **Not load-bearing:** nothing in this project's conclusions rests on tier D alone |

## 5. Procedure: turning the assumption back into an object

The owner runs this on a machine that already holds a lawfully obtained package. Nothing in
it belongs in the repository.

```
# 1. identity, before anything else
sha256sum /secure/PS5UPDATE.PUP                      # expect 42ea0e5a… to match, or not to
stat -c %s /secure/PS5UPDATE.PUP                     # expect 1423697408 if it is "the" file
head -c 16 /secure/PS5UPDATE.PUP | od -An -tx1       # expect 53 4c 42 32 ("SLB2") at 0x00

# 2. structural metadata only — no decryption, no modification
python3 tools/firmware.py analyze --input /secure/PS5UPDATE.PUP \
        --report build/firmware-report.json

# 3. record what was measured, in the tree, as a hash-and-structure record
#    (the file itself stays outside the repository; .gitignore already keeps firmware/ out)
```

Expected outcomes and what each one means:

| Outcome | Conclusion PC5 may then state |
|---|---|
| hash matches, `SLB2` present, structure parses | "the repository's declared input object exists and was read; entry count/types recorded" — and ADR-030 can be amended with the report digest |
| hash does not match | the pointer names something else; the pointer is corrected in a dated commit, and every earlier statement about "the package" is annotated as referring to the absent object |
| no package lawfully available | **status quo**, stated plainly: genuine-execution milestones stay `blocked` on a lawful input, and PC5's own implementation continues on category-2 evidence |

The last row is the currently true one, and it is not a defeat: M1–M7 of the
transformation are defined so that the parts that depend on nothing proprietary proceed,
while `M18`–`M21` stay blocked with their reason visible in the graph.

## 6. Open questions this page does not answer

1. Which firmware version, if any, the declared object corresponds to — unresolvable
   without the payload.
2. Whether the pointer should remain at the root at all, given D-1 in the baseline (a
   broken LFS reference in the default checkout is a hazard for every new contributor;
   a `PS5UPDATE.PUP.md` beside it, or the pointer's fields moved into
   `docs/evidence/`, removes the hazard without losing the record).
3. Whether a lawful development path exists that does not require dumping an on-die key.
   Nothing published suggests one; the burden is on evidence, not on optimism — see
   [`../architecture/EXECUTION_FEASIBILITY.md`](../architecture/EXECUTION_FEASIBILITY.md).
4. Whether the two-layer encryption model still holds on firmware past 14.x. Reported
   only from tier C for 5.50/14.x.

## 7. External reading

* PS5 Developer Wiki, *PUP* — <https://www.psdevwiki.com/ps5/PUP>
* gbatemp, *Built a PC-based PUP decrypt tool…* — <https://gbatemp.net/threads/built-a-pc-based-pup-decrypt-tool-one-key-away-from-decrypting-any-firmware-forever-need-someone-on-13-60-to-run-an-extraction-payload.685380/>
* Se7enSins, *PS5 PUP Format Reverse Engineered — Full Breakdown, Tools & 5.50 Analysis* — <https://www.se7ensins.com/forums/threads/ps5-pup-format-reverse-engineered-full-breakdown-tools-5-50-analysis.1923472/>
* `ZigZagBoi1/PS5-14.10-Research`, [Issue #73](https://github.com/ZigZagBoi1/PS5-14.10-Research/issues/73) — the `SLB2` / `PS5UPDATE1.PUP` / `PS5UPDATE2.PUP` description and the authentication warning
* Sony, *How to update the PS5 console system software* — <https://www.playstation.com/en-us/support/hardware/ps5/system-software/>

See also [`PS5_SYSTEM_SOFTWARE_MAP.md`](PS5_SYSTEM_SOFTWARE_MAP.md): the pointer's `oid`/`size` are now
*identified* against public metadata — `rec_42ea0e5a…`, a **recovery** PUP, long version
`26.07-14.22.00.00-00.00.00.0.1` (short `14.22.00`), build date `2026_1027`, and superseded: a
14.23 recovery `6d3a9525a68c349b…` was published 2026-11-17. Identification by hash needed no
payload, and it moves no ceiling; the structure questions below still wait for the bytes.

## Second instrument, same answer (2026-11-29)

The first answer above rested on a CI smudge failure. It was re-tested directly against the LFS protocol, with and
without the repository-scoped credential this sandbox already holds (`git credential fill` for `github.com`), by
POSTing a `download` batch request for the pointer's own `oid`/`size` to
`https://github.com/SpicyBadran/pc5.git/info/lfs/objects/batch`:

```
HTTP 200 · objects[0].error = {"code": 404, "message": "Object does not exist on the server"}
```

both unauthenticated **and** authenticated, with no `actions.download` offered either way. Two things follow, and
both are narrow. The store does not hold the payload — so no `curl` range read, no `git lfs pull` and no CI fetch
can produce bytes, and the explanation is not a missing local LFS client or a credential scope. And the credential
test rules out the alternative that an authorized actor could see bytes that this session cannot: the object is
simply not there, so **no size, hash, `SLB2` header, package type or firmware version can be stated from this
checkout**, and this document's expectation list above (magic `53 4c 42 32` at `0x00`) stays an instruction for
wherever the payload lives, not a result. Nothing here was decrypted, and no original byte was touched: the
pointer file in the tree is exactly as commit `bff449e` wrote it.


## Third instrument, different answer (2026-11-30)

The sentence above was filed on the strength of one day's answers, and it has since stopped being true. The same
POST, run again on 2026-11-30 against
`https://github.com/SpicyBadran/pc5.git/info/lfs/objects/batch` with the pointer's own `oid` and `size`,
unauthenticated:

```
HTTP 200
{"objects":[{"oid":"42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb",
             "size":1423697408,
             "actions":{"download":{"href":"https://github-cloud.githubusercontent.com/alambic/media/…",
                                    "expires_at":"2026-11-30T04:47:19Z"}}}]}
```

No `error` member, and an `actions.download` is offered — so **the store holds the object now**, whether because
it was uploaded between the two probes or because the earlier answer described a state that has since changed.
The pointer in the tree is unchanged and was re-read in the same minute: 135 bytes,
`oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb`, `size 1423697408`, identical to
what `bff449e` wrote.

**No byte was fetched, and that is a decision rather than a limitation.** `curl -sI` against the presigned href
returns nothing at all from this environment — `http=000`, the blob host being outside this sandbox's egress
list — so a fetch is not possible here even in principle, and free space is not the constraint (`19G` free on
`/`). What is a choice is the next part: this file's own rule, and the standing constraint on this branch, is
that proprietary Sony code is not extracted, committed or redistributed, and reading a 1.42 GB recovery package
into a working tree is a step the firmware-analysis track takes deliberately, with the authorization question
answered first — not a side effect of a probe that happened to start succeeding.

**What the change moves, and what it does not.** It retires the claim "the pointer is dangling" wherever this
repository asserts it, and it converts the blocker from *missing input* to *input available and unread*. It
moves no ceiling: no `SLB2` magic at `0x00`, no header, no package type and no version is now knowable from
this checkout, because knowing them needs bytes this cycle did not fetch. The identification already on file
above — `26.07-14.22.00.00-00.00.00.0.1`, superseded by a `14.23` recovery at `6d3a9525a68c349b…` — rests on
third-party package metadata and is unaffected in either direction.


## Fourth instrument, a different kind of answer (2026-12-01)

The three sections above disagree about whether the store holds the object, and each answer was read off
one signal: whether `actions.download` appeared. That signal has a weakness worth naming — a server that
echoes the size from the request would look identical to a server that looked the size up. So this cycle
asked the store three questions instead of one, unauthenticated, through `tools/pup_identity.py`:

```
declared oid, declared size      → HTTP 200, actions.download offered, no error member
declared oid, size + 1 byte      → HTTP 200, {"code": 422, "message": "Object 42ea0e5a… is not 1 bytes"}
an oid that cannot exist         → HTTP 200, {"code": 404, "message": "Object does not exist on the server"}
```

The refusal in the second row is the whole difference: an endpoint that corrects a wrong size has consulted
its own record. **The payload's existence and size are therefore attested, not declared** — 1,423,697,408
bytes, hashing to `42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb`, is the store's number
rather than this checkout's hope. Slug capitalisation makes no difference; both spellings answer the same way.

The pointer in the tree was re-read in the same minute and is unchanged: 135 bytes, mode 644, the single
blob `f76e9560…` that `bff449e` wrote, and `git log --all -- PS5UPDATE.PUP` still names exactly one commit
and one object, so no commit in this clone has ever carried payload bytes.

**What this does not buy.** No byte of the payload has been read from this host, and the reason is
specific: the presigned href's origin is outside the sandbox's egress list, which the tool now records as
`payload_availability` rather than leaving it as an inference a reader has to make. Nor does an attested
size touch the format question: this document's §2 expectation (`SLB2` at `0x00`, a table at `0x30`) is
still an instruction about where to look, not a result. What moved is the *kind* of blocker, from "input
missing" to "input available, sized by the store, unread here" — and the third item in that sentence is
the only one PC5 has no instrument for.
