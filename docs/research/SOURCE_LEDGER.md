# Source ledger — every claim this campaign rests on, with what was done to it

| | |
|---|---|
| Question | for each statement PC5 now makes about the PS5 update package and its format, which source supports it, how much weight that source can bear, and whether PC5 checked it independently |
| Rule | a claim may not enter a status line, a document summary or a UI string on the strength of a row whose *Independently verified* column says no |
| Produced by | hand-maintained, and the claims it grades are the ones in [`../research/PUP_FORMAT_FINDINGS.md`](../research/PUP_FORMAT_FINDINGS.md) and [`../evidence/2026-12-01-pup-identity/record.json`](../evidence/2026-12-01-pup-identity/record.json) |
| Confidence vocabulary | **high** = measured by PC5 on PC5's own input; **medium** = a primary-adjacent source, reproducible by a command; **low** = a community write-up of a state PC5 cannot reach; **suspicion** = a plausible inference with no independent handle |

## 1. The claims

| # | Claim | Source | Confidence | Independently verified |
|---|---|---|---|---|
| 1 | `PS5UPDATE.PUP` in this checkout is 135 bytes and parses as a Git LFS pointer | `os.path.getsize`, `sha256sum`, the pointer grammar in `tools/pup_format.py` | **high** | yes — by two code paths (Python reader, C# reader) and by `git cat-file` on the blob |
| 2 | The pointer declares `sha256:42ea0e5a…063fb` and `size 1423697408` | the pointer's own text | **high** (as a declaration) | yes — `git cat-file -p` and the index blob agree, `pointer_matches_index` in the record |
| 3 | The payload's **size** is the store's own record of it, not an echo of the request | LFS batch API: download action for the declared size; `422 Object … is not 1 bytes` for a size one byte off; `404 Object does not exist on the server` for a nonexistent oid | **high** (for what it says: size and existence) | yes — a three-way differential, run twice on 2026-12-01 with identical results, recorded by `tools/pup_identity.py` as `size_attested_by_store` |
| 4 | The payload is not in this working tree, and no byte of it has been read here | `inspect` → `pointer-only`, `payload_bytes_read: 0`; `.git/lfs` absent; `git-lfs` not installed | **high** | yes |
| 5 | The payload cannot be fetched from this sandbox | ranged `curl` against the presigned href → `SSL_ERROR_SYSCALL`; `media`/`objects`/`raw.githubusercontent.com` → `000`; `github.com` works; 18 G free | **high** (for the observation) | yes, and the egress list is the stated mechanism, not a guess — the allowlist names the hosts this sandbox may reach |
| 6 | The path has only ever held the pointer in this clone | `git log --all -- PS5UPDATE.PUP` (one commit), `git rev-list --all --objects` (one 135-byte blob) | **high**, *for this clone* | partially: a shallow or filtered clone could hide a payload commit, and this checkout's `--all` ref list is what was walked |
| 7 | Every PS5 update package starts with the magic `SLB2` at `0x00`, and its file table is at `0x30` | PS5 Developer Wiki, PUP page | **medium** | no — PC5 has no retail payload to test it against; the two offsets are adopted as constants and every *other* offset is a probe |
| 8 | The outer header holds version, mode, entry count, header size and data size at `0x04/0x08/0x0C/0x10/0x18`, and entries are 48-byte records with three flag bits | a 2026 community breakdown of a 5.50 update package | **low** | no — and the report is about a `.PUP.dec` file, i.e. the plaintext *after* decryption, so it does not describe a retail container's readable bytes at all |
| 9 | The table is a `0x20` header with 512-byte block units and 32-byte names | `yifanlu/slb2tools` (`slb2unpack.c`), 2013, GPL-2.0; corroborated structurally by a second public implementation | **low**, as a description of a *PS5* PUP | no — the tool describes the PS4-era container the same magic was used for, and it **contradicts claim 8** on both the header size and the units |
| 10 | On a retail package only a 64-byte plaintext header is parseable; the entry table is encrypted, with ~7.997 bits/byte entropy across 1.17 GB | one research repository's notes on FW 14.10, reported as "verified live" | **low-medium** | no — but it is the only source that states what an *offline* reader can expect, and it is the reason `present-pup-opaque-table` exists as a first-class verdict rather than an error |
| 11 | A retail `.PUP` may be an outer container naming `PS5UPDATE1.PUP` and `PS5UPDATE2.PUP`, in a file of 1,418,890,240 bytes | a public issue thread on a 14.10 package | **low** | partially: the size differs from ours (1,423,697,408), which PC5 measured, so *if* the report is right ours is a different build |
| 12 | Inner components are PS5 SELF images with per-segment AES keys bound to on-die secure storage | the same community breakdown (claim 8's source) | **low** | no, and PC5 has no instrument that could check it |
| 13 | Inner-PUP magic is `SCEUF\1` with a `0x800` header and a 512 MiB sanity floor; another forum says `0xEEF51454` with BLS at `0x32424C53` | two unrelated downgrade-tooling notes | **suspicion** | no — **excluded from every status line**, and one of the two sources advertises a decryption tool, so it is not imported as a constant or cited as support for anything |
| 14 | No firmware version of *our* object can be stated | the pointer carries no version field; the header is unread from this checkout | **high** (as a statement of ignorance) | yes — and it contradicts the version string carried in older documents, which rests on third-party metadata about a differently-sized file |

## 2. What the ledger decides

* **Rows 1–6 are the campaign's findings.** They are all `high`, all reproducible with the commands in
  `docs/research/PUP_FORMAT_FINDINGS.md`, and all machine-recorded rather than transcribed.
* **Rows 7–12 are the format's public boundary.** PC5 implements them as *probes* and prints which are
  consistent, because two of them (8, 9) cannot both be true of the same file. The reader's module
  docstring says so, and the fixture names both layouts.
* **Row 13 is quarantined on purpose.** A single-forum claim from a tool whose purpose is decryption
  earns neither a constant nor a citation. Recording it as *considered and refused* is what keeps it
  from reappearing in six months as "a community source says".
* **Row 14 is a retraction that produces a rule:** `tools/pup_format.py`, `tools/firmware.py` and
  `PupContainer` each have no code path that can print a firmware version at all. The absence of the
  field is the design, not an omission, and `NotProven` says so on every verdict.

## 3. How to falsify this campaign, cheaply

Three commands, in order, each with the answer that would show this file is wrong:

1. `git cat-file -p HEAD:PS5UPDATE.PUP | wc -c` — anything other than 135 means the tree now holds a
   payload and every "pointer" claim here, including the tests that pin it, is stale.
2. `sha256sum PS5UPDATE.PUP` on a checkout where `git lfs pull` succeeded — a digest that is *not* the
   declared oid means the store's object and the pointer disagree, which would be the interesting
   finding and would retire claim 3 rather than confirm it.
3. `python3 tools/pup_format.py --input PS5UPDATE.PUP` on that same checkout — anything other than
   `present-pup-header` or `present-pup-opaque-table` on a real payload is a reader bug, and the reader
   is the part PC5 owns.

The third is the only one of the three PC5 would have to fix. That asymmetry is the reason the tool
ships with its refusals tested harder than its successes.
