# PS5 system software — the research map, the gap register, and the dependency graph

**Written 2026-11-29.** This file answers the research half of the current directive: what the
public documentation says about the system software PC5 is aiming at, what our own firmware entry
actually *is*, and which edges between the two are closable by us. It is a research deliverable.
Nothing in it moves an execution ceiling: PC5's evidence level is still `application-builds (E1)`,
the genuine-guest dimension is still 0, and no row below may be quoted as a step toward either.
No protected content was decrypted, no signature checked, no secure-boot stage defeated, and
nothing was looked for in that direction; the method here is hashes, URLs, tables and wiki prose.

## 0. Sources, their revision, and how much to trust each

| Source | Revision / date read | What it is good for | Confidence |
|---|---|---|---|
| PS5 Developer Wiki, [`System_Software`](https://www.psdevwiki.com/ps5/System_Software) | read 2026-11-29, page as served that day | the update-URL grammar, `updatelist.xml` semantics, the long/short version formats, the per-version table (build date, `sys`/`rec` hash, size) | **high** for structure, **medium** for individual row values — a wiki table is crowd-maintained, and its own cells were blank for `Type_SHA256`/`Size` on early rows |
| PS5 Developer Wiki, [`Hypervisor`](https://www.psdevwiki.com/ps5/Hypervisor) | read 2026-11-29 | what sits *below* the kernel, and therefore what any host must provide: hypercall numbers, SVM features, `xotext`, CR/MSR intercepts | **high** for the hypercall list and the ≤2.70 in-kernel detail (it quotes the binary), **medium** for the "why" sentences |
| [`MewX/ps5-official-firmware-list`](https://github.com/MewX/ps5-official-firmware-list) | latest commit `7eaa071` "Add checksums for 26.07-14.23.00.00-00.00.00.0.1", 2026-11-17; read 2026-11-29 | per-release `sha256`, `md5`, size, build date, and the `sys_`/`rec_` classification, machine-checked from `updatelist.xml` by its own CI | **high** — checksums are computed from the files by the project's automation, not typed |
| [Midnight Channel archive](https://archive.midnightchannel.net/SonyPS/Firmware/?cat=ps5rec) PS5 recovery/system listings | read 2026-11-29 (rows "added" 2026-11-02 and 2026-11-17) | an independent hash→version mapping, and the fact that a mirror exists at all | **medium-high** — it corroborates the row above on both counts we needed |
| [Engadget, 2026-11-18](https://www.engadget.com/2320303/youll-need-the-latest-ps5-firmware-update-to-play-gta-vi/) | published 2026-11-18 | a dated, real-world datapoint for the *title requirement* model: firmware 14.23 was issued as the requirement to launch a specific title | **medium** — journalism, not a spec; it is used only as an example that the requirement field exists and is enforced |
| `PS5UPDATE.PUP` in this repository, plus `git cat-file` and the LFS batch API | pointer as committed by `bff449e`; store probed 2026-11-29 | the artifact side of every claim below: what we hold and what we do not | **certain** — it is our own file and our own server round-trip |

Anything *not* backed by a row of this table is marked `not read` in the registers below, with the
page that would settle it. That is deliberate: an invented row is worse than a gap.

## 1. Package-metadata registry

The metadata a PS5 consults before it will accept a package, in the order the wiki describes it.

| Field | Where it lives | Meaning, and why PC5 cares |
|---|---|---|
| `<EXTLD>` | host of `http://<EXTLD>.ps5.update.playstation.net/update/ps5/official/<OBFUSCATED_STRING>/list/<TLD>/updatelist.xml` | region abbreviation (`fus01`, `feu01`, `fjp01`, …). The MewX project's own investigation found exactly **12** region hostnames, a convention inherited unchanged from PS3/PS4 |
| `<OBFUSCATED_STRING>` | same path | opaque, path-qualifying string; the only publicly known value is `tJMRE80IbXnE9YuG0jzTXgKEjIMoabr6`. It is not a secret to be attacked — it is a URL segment |
| `<TLD>` | `…/list/<TLD>/updatelist.xml` | two-letter region (`us`, `jp`, …) selecting which list you are offered |
| `<YYYY_MMDD>` | `…/image/<YYYY_MMDD>/…` | **the build date**, and it is *in the path*: the date is part of the package's identity, not a comment |
| `<TYPE>` | `…/<TYPE>_<SHA256>/PS5UPDATE.PUP` | three-letter package-type abbreviation: `sys` (system update), `rec` (recovery), `sys_ex` named in the wiki's own grammar. **Type is not inferable from the filename** — every official package is called `PS5UPDATE.PUP` |
| `<SHA256>` | same segment | the SHA-256 of the package itself. This is the single most useful fact on the page: **the identity of a package is public metadata, verifiable without opening it** |
| `?dest=<TLD>` | query | region destination parameter on the download URL |
| Version (long) | `updatelist.xml`, echoed in the wiki table | `YY.SS-MM.mm.nn.nn-UU.UU.UU.U.b` — see §2 |
| Version (short) | same | `MM.mm.nn`, the form playstation.com prints |
| `auto_update_version` | `updatelist.xml` | drives the short form's third group; two different `auto_update_version` values can collapse to the same short version, which is why §2 treats the short form as a *label*, never a key |

### Our entry, registered

`PS5UPDATE.PUP` in this repository is a **135-byte Git LFS pointer**, and its two fields are the
whole of what we can prove locally: `oid sha256:42ea0e5a…063fb`, `size 1423697408`. The store was
probed twice through the LFS batch API — unauthenticated and with the repository-scoped credential
— and both times answered `{"code": 404, "message": "Object does not exist on the server"}`, with
no `download` action offered (`docs/research/PS5_FIRMWARE_AND_PUP.md` §Second instrument). **A third probe on
2026-11-30 answers differently: `HTTP 200`, no `error` member, and an `actions.download` with an `expires_at` —
the store holds the object now.** That changes the shape of the dependency from *absent* to *available and
unread*: this sandbox cannot reach the blob host the URL points at, and nothing was fetched, because reading a
1.42 GB proprietary package into a working tree is a decision this project takes deliberately (§Third
instrument of that same file). Everything the sentence below concludes therefore still stands, and for a new
reason. So the
repository holds a *reference*, and the reference is enough to look up, because the hash is public
metadata:

| Question | Answer | Confidence |
|---|---|---|
| What is this package? | a **recovery** PUP, `rec_42ea0e5a…` — not a system-update PUP | high (two independent hash→version listings agree) |
| Firmware version | long `26.07-14.22.00.00-00.00.00.0.1`, short **14.22.00** | high |
| Build date | `2026_1027` (27 October 2026) | high |
| Size | 1,423,697,408 B (≈1.33 GiB), matching the pointer's declared `size` exactly | certain |
| Also-known checksum | md5 `ab9e3377583badd0f955c045b6302e77` | medium (single listing) |
| Is it the latest recovery? | **No.** A recovery PUP `6d3a9525a68c349b…` for **14.23** was published 2026-11-17, and 14.23 is the current system line | high |
| Does it run on Windows? | No. Its presence says nothing about executability; it is a console package, and PC5 has no firmware payload of any kind to hand a guest | certain, and it is the row that must not be wished away |

That is the complete answer available without the bytes, and it is a good answer: identity, type,
version, build date and currency, all from metadata. What still requires the payload is *structure*
(`SLB2` header, table, entries, the `sce_kernel`/rootfs contents) — see §7, EXP-BB.

## 2. Version model

From the wiki's `Version Format` section, with our own row decoded:

```
long:  YY.SS - MM.mm.nn.nn - UU.UU.UU.U . b        our row: 26.07-14.22.00.00-00.00.00.0.1
short: MM.mm.nn                                     our row: 14.22.00
```

| Group | Meaning (wiki) | Reading of our row |
|---|---|---|
| `YY` | last two digits of the build year | `26` → built in 2026; consistent with the path's `2026_1027` |
| `SS` | the build semester before 2024; a per-year counter since 2024 (`01`=first semester, then 02…07) | `07` → the seventh counter of 2026 |
| `MM.mm` | major and minor | `14.22` |
| `nn.nn` | extended minor | `00.00` |
| `UU.UU.UU.U` | an unknown version format — a real gap, not a placeholder we solved | `00.00.00.0` |
| `b` | `0` or `1`, "usually 1 on CEX PS5s" | `1` → consistent with a retail (CEX) package |

Three consequences PC5 has to respect, and one of them is a bug risk in our own tooling:

1. **The short form is not a key.** It is derived from `auto_update_version`, so `14.22.00` may name
   more than one build. Any registry we keep must be keyed by `sha256`, with versions as attributes.
   `tools/firmware.py` already reports what it read rather than a label; a `version` column keyed on
   the short form would have been the mistake.
2. **The build date is part of identity**, sitting in the download path. Two packages of the same
   version at different dates are different artifacts. Our `compatibility.json` keys must therefore
   carry the date, not just `14.22`.
3. **`b` and `UU.*` are unexplained by the documentation.** `unknown` is a value PC5 renders as
   `unknown`; it is never rendered as `supported`, and a research table is not license to fill it.

## 3. Recovery versus system update, and the boot notes that matter to PC5

| Fact | Source | Consequence for PC5 |
|---|---|---|
| A `rec_` package is the **recovery** image, the `sys_` package is the **system update**; both are named `PS5UPDATE.PUP` and are distinguished by the URL segment and the hash | §1 grammar; corroborated by the recovery/system split in the two firmware listings | our entry is on the *recovery* path. Any statement that PC5 "holds a system updater" is wrong, and the file name is not evidence of one |
| Recovery images are consistently the larger of the pair (our row: 1.33 GiB recovery against 1.18 GiB system at the same version) | the two listings | a size sanity check that costs nothing: an entry claiming to be a system PUP at 1.42 GB should be re-read, not accepted |
| The console's update flow is driven by `updatelist.xml`, which is "downloaded to get information about latest System Software version" | `System_Software` §Files | the *authority* on currency is a fetched document, not a constant. A compatibility register must record which list it consulted and when — this file records 2026-11-29 |
| The hypervisor, not the kernel, is the top of the x86 privilege chain: "Hardware, as well as the x86 kernel, talks to the Hypervisor through hypercalls and MMIO. It can be considered the highest privilege level for x86 on the system" | `Hypervisor` §intro | a "PS5 guest" is only a PS5 guest if something below it answers hypercalls. This is the wall between E1 and E2, stated by the architecture rather than by our convenience |
| The HV exists "primarily for Virtualization Based Security (VBS) to protect the kernel integrity"; it "does not run multiple VMs or use nested virtualization" | `Hypervisor` §In-Kernel | emulating *one* PS5-like HV for *one* guest is not the multi-tenant VMM problem; it is a small, strange, AMD-specific problem — see §6 |
| ≤ System Software 2.70 the HV is part of the kernel binary; later versions load it separately | `Hypervisor` §In-Kernel | version-dependent structure. 14.22 is far past that boundary, so a "load HV separately" assumption applies to the version we hold |
| **Safe Mode, `Secure_Loader` stages, `Kernel`, `Filesystem` internals: not read yet** | — | the boot-flow chain (BD → stage1 → … → kernel) and the rootfs/`exFAT` questions stay open rows in §5 with the page named. `not read` is their state, and no percentage may move while they say so |

## 4. Architecture map (what the layers are, and what each one demands)

Read bottom-up; the `PC5 today` column is the repository's own state, not an aspiration.

| # | Layer | What the documentation says | What it demands of a host | PC5 today |
|---|---|---|---|---|
| 1 | **Hypervisor (VMM)** | custom, small, AMD-SVM based: nested page tables (NPT/SLAT), `GMET`, CR0/CR4 write filtering (`PG 31`, `WP 16`, `NE 5`, `PE 0`), MSR protection, `xotext` (XOM) enforced via **bit 58** of NPT PTEs, IOMMU managed *by* the HV; 17 hypercalls, numbered `0`–`0x10`, several gated to `03.00.00.33+` (`VMCLOSURE_INVOCATION`, `STARTUP_MP`, `DISABLE_STARTUP_MP`), plus `VMMCALL_HV_*` | hardware SVM with NPT; an execute-only-text mechanism the wiki calls a collaboration with AMD (the "nda feature"); an IOMMU the guest expects to configure through hypercalls | **none.** PC5's backend contracts exist (`IExecutionEngine`, `EvidenceLevel`); no hypervisor, no hypercall surface, no `xotext` equivalent |
| 2 | **Secure loader / signing** | `Secure_Loader` page **not read** | a loader chain whose checks PC5 has not enumerated | unknown, deliberately; `docs/playstation/BOOT_FEASIBILITY.md` keeps it blocked |
| 3 | **Kernel (FreeBSD-derived)** | the wiki's HV section says the HV's own page tables are built by "copying the kernel page tables constructed by FreeBSD"; that is the only kernel fact read so far | a kernel that expects HV-protection of its own text, and hypercalls it can issue | legacy `kernel/`, `kernel64/` in this repo are PC5's own boot infrastructure (`boot/`, `psm/`), i.e. E1/E2 territory — a *generic* guest at best, never a PS5 kernel |
| 4 | **Filesystem / package layout** | `Filesystem`, `PUP` structure pages **not read**; `SLB2` magic at `0x00` is the expectation recorded in `PS5_FIRMWARE_AND_PUP.md` | a package table we cannot parse because we have no payload | `tools/firmware.py` implements PUP header/parse logic and is tested; it has never been handed a real package |
| 5 | **System services ("GameOS"), titles** | the wiki notes Sony's own naming for the userland since PS3; title→minimum-firmware enforcement is real-world attested (14.23 required to launch one November-2026 title) | package metadata (`param.sfo`-class fields: **not read**) and a licence for the content | PC5's compatibility model is host-side (settings, reports); no title-requirement model exists |

## 5. Compatibility-gap register

One row per gap, each with the class from §6 and the single thing that would close it.

| Gap | Class | What would close it | Evidence that it is *not* closed today |
|---|---|---|---|
| No hypervisor layer that answers the 17 hypercalls | **C** (needs virtualization/emulation), partly **F** | a design note that states which SVM features are implementable in the chosen backend, then one *generic* guest that boots under it (that is E2) | `startup_sequence` in the launch record proves application initialization and a WinUI type resolved from a launched process; `no guest of any kind ran here` is printed by PC5's own log line |
| `xotext` / NPT bit 58 has no generic-VMM equivalent | **C**, and arguably **F** where it is hardware-backed | a measured experiment: does the intended backend permit an execute-only page in a nested page table at all — with the answer recorded as a fact, not a hope | nothing in this repository has attempted it; the wiki calls it a collaboration with AMD |
| Firmware payload absent from this workspace (LFS object 404 on 2026-11-29; offered by the store on 2026-11-30, not fetched) | **D** (the owner's lawful copy), not a code gap | the bytes, hashed and matched against `42ea0e5a…`, then `tools/firmware.py analyze` — the procedure and expectations are already written in `PS5_FIRMWARE_AND_PUP.md` | `Object does not exist on the server`, twice, including with a repository-scoped credential |
| Boot flow (`Secure_Loader` stages, Safe Mode entry, recovery-menu semantics) | **E** (unknown, needs reading + experiment) | read `Secure_Loader`, `Safe_Mode`, `System_Software_Installation`; then a note that says which stage a *generic* harness could reproduce and which it cannot | this file marks §2/§3 of the wiki's own list as `not read` |
| Title-requirement model (`param.sfo`-class minimum-version fields) | **E** | read the `Param.sfo`/`updatelist.xml` field documentation, then design the registry: key = `sha256`, attributes = long version, short version, build date, type, minimum required version per title where published | only one real-world datapoint is held here (a November-2026 title requiring 14.23), and it is journalism, not a spec |
| No visible window for the app that hosts all of this | not a class — a *person* | `docs/engineering/WINDOWS_VALIDATION.md` §1b, which also checks the self-contained deployment claim on a host that never installed a runtime | CI has no desktop; the launch step's green is a headless fact |
| Packaging/signing (`M29`) | **A** (implementable in public) | the `M29` line, untouched by everything in this file | the record's `blockers` says so verbatim |

## 6. The genuine-OS dependency graph, and the earliest lawful milestone

`→` means "cannot be attempted before". Classes: **A** implementable in public · **B** original PC5
code · **C** needs virtualization or emulation · **D** needs authorized Sony materials · **E**
unknown, needs a reading or an experiment · **F** blocked by security or authorization.

```
[host application runs headlessly]  A,B   ✓ done, green at 6d9ae3f
        │
        ▼
[visible window on a real host]     A,B   ← §1b procedure; needs a person           (in progress)
        │
        ▼
[firmware payload, lawfully held]   D     ← 135-byte pointer present, object 404   (blocked: input)
        │
        ▼
[PUP structure parsed for real]     A,B,E ← EXP-BB; needs the payload              (blocked)
        │
        ▼
[boot-flow model: HV/loader/kernel] E     ← read Secure_Loader, Safe_Mode, Kernel  (openable now)
        │
        ▼
[SVM capability measurement]        C     ← EXP-BC: NPT/GMET/CR-intercept, in the
        │                                    chosen backend, on a real machine      (openable now)
        ▼
[xotext-equivalent decision]        C,F   ← EXP-BD; if the backend cannot express
        │                                    execute-only nested pages, say so       (openable now)
        ▼
[first GENERIC guest boots]         B,C   = E2 as PRODUCT_VISION.md §5 defines it  (the real gate)
        │
        ▼
[a guest that is the ORIGINAL OS]   D,F   ← needs the payload AND a lawful use
                                             of it on hardware that answers hypercalls (not reachable)
```

**The earliest lawful milestone is not on this chain's top branch — it is
`[boot-flow model]` plus `[SVM capability measurement]`:** reading the three wiki pages and running
one capability experiment on a real Windows host. Both are class **E**→**C**, need no Sony material,
no circumvention, and no new permission; and their outcome is *usable either way*, because a
measured "the backend cannot express execute-only nested paging" is exactly the kind of fact that
belongs in `EXECUTION_FEASIBILITY.md` instead of in a wish. The first generic guest boot (E2) is
behind them, and the original OS is behind that. No percentage in this repository may cross a
`▼` in this diagram, and the two streams keep their own numbers: Windows-app progress and
genuine-execution progress are not the same quantity, and this turn moved only the first.

## 6a. The rung E2 is defined by a string in shipped code, and today's green firmware job does not print it

There is already a real-firmware boot in this repository's CI, and it is worth stating precisely
before anyone reaches for it: job **`UEFI boot under genuine OVMF`** reported step 5
`Boot it under OVMF, including the Secure Boot policy check` = `success` at `bd2533e`
(run `46295617449`; the record beside it is
[`docs/evidence/2026-11-23-64bit-genuine-ovmf-boot/README.md`](../evidence/2026-11-23-64bit-genuine-ovmf-boot/README.md),
QEMU 11.0.2 with the OVMF shipped inside that same package, TCG-only, no network, serial log kept).
Its outcome is PC5's own 64-bit image executed by firmware that is not PC5's stub, printing
`PC5-64BIT-LONG-MODE-OK` and `PC5-64-DONE`, with `tr=not-loaded` filed rather than hidden.

That is not E2, and the reason is not a policy preference — it is the shape of the claim the code is
willing to print (`app/src/PC5.Core/Execution/Contracts.cs`):

| Level | The only sentence that level may produce | What the sentence requires |
|---|---|---|
| `ApplicationBuilds` (E1) | `the PC5 application exists; no guest has been started` | nothing more than what the app record files |
| `GenericGuest` (E2) | `a generic guest ran under {BackendId}; this is not PS5 execution` | a **`BackendId`** — a guest that ran *through PC5's execution infrastructure*, not beside it |

So the difference between the green OVMF job and the rung above the app's ceiling is *who started the
guest*: an ad-hoc QEMU invocation in a workflow step has no `BackendId` to interpolate, and the
sentence cannot be formed honestly. Read the other way, the same table is the cheapest route to E2
that this project has: take the harness that already boots under genuine firmware, and drive it
through the `IExecutionEngine` backend so that the shipped claim string becomes printable with a real
identifier in it. That is EXP-BF, and it is why §6 places `[first GENERIC guest boots]` behind the
capability measurement rather than behind the firmware reading — the firmware half is already green.

Nothing above is a claim that E2 is close. `IdentifiedComponent` (E3) and beyond still require PS5
material lawfully held, and the run in which a generic guest first boots must print
`this is not PS5 execution` in the same breath, because that is the string the code was written to
print and the finding the record will keep.

## 7. Experiment proposals (rows enter `docs/EXPERIMENTS.md` when an instrument exists)

| ID | Question | Instrument | Pass criterion, stated before running |
|---|---|---|---|
| EXP-BB | does `tools/firmware.py`'s parser survive a real package? | the payload, `sha256sum`-matched against `42ea0e5a…`, read-only | header magic and table offsets printed, and the tool's output *contradicted by nothing*; a mismatch between the pointer's `oid` and the file's hash stops the experiment as a finding |
| EXP-BC | can the intended backend express the HV-facing primitives at all? | a capability probe on a real host: SVM availability, NPT, MSR/CR interception, GMET | every capability answered `yes`/`no`/`unknown` **from a measurement**, never from a marketing page — the same rule as `unknown` in the app's host probe |
| EXP-BD | is there any host-side equivalent of `xotext`/NPT bit 58? | the same probe, plus a documented negative result if none exists | a *negative* answer recorded as a result and fed to `EXECUTION_FEASIBILITY.md`, not quietly dropped |
| EXP-BE | what does the update/recovery flow actually require of a package? | read `Secure_Loader`, `Safe_Mode`, `System_Software_Installation`, `Filesystem`; then one page of notes keyed to §1's fields | each note carries the page revision read and a confidence, and no note claims a stage was reproduced |
| EXP-BF | **instrument landed, guest not yet booted** — see `docs/EXPERIMENTS.md`. Can a *generic* guest boot under the backend chosen in EXP-BC? | the OVMF harness of §6a, driven through `IExecutionEngine` so a real `BackendId` exists | **E2 and nothing more**; the record must call it a generic guest, and any temptation to name the rung `launch-observed` or similar is refused by the gates already in `test_pc5_app_structure.py` |

## 8. What this file does not change

`application-builds (E1)` remains the ceiling; `verified headlessly` remains the app outcome;
the generic-guest dimension stays 0; and the firmware dimension moves from *unidentified* to
*identified by hash, payload absent*, which is a research gain of exactly one row in
`docs/PROGRESS.md`'s column 4 and none in column 5. The genuine-OS ladder (`E3`–`E6`) is not
reachable from any sentence above, and nothing here should be pasted into a status line as if it
were.
