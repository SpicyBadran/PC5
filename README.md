![PC5 banner: independent PC-side research toward genuine PlayStation 5 system-software execution; the destination remains blocked](docs/assets/pc5-banner.svg)

# PC5

**An independent engineering project that builds PC-side boot, hardware and compatibility infrastructure toward running genuine Sony PlayStation 5 system software on compatible PC hardware.**

PC5's long-term ambition is a Windows experience that can host the genuine PS5 system software—not a replacement OS, a themed interface, or a claim that this goal has already been achieved. The destination is **not demonstrated**. See the [architecture authority](docs/architecture/PC5_ARCHITECTURE_SPEC_v2.md) and [product vision](docs/PRODUCT_VISION.md) for the canonical mission and boundaries.

> **Research status:** PC5 contains a C#/.NET 8 core and a Windows WinUI application, alongside bootloader, kernel and QEMU guest infrastructure. A Rust-first core is a future direction; this repository does not yet contain a Rust implementation. Existing guest results do not establish PS5 execution.

| Project facts | |
|---|---|
| **Focus** | Windows research into execution infrastructure and compatibility for genuine PS5 system software |
| **Current application** | C#/.NET 8 core; Windows App SDK / WinUI 3 desktop application |
| **Future direction** | Rust-first core architecture; not yet implemented |
| **Licence** | GPL-3.0-only, granted in [`LICENSING.md`](LICENSING.md) over the verbatim [`LICENSE`](LICENSE) text; no vendored third-party code ([ADR-025](docs/TECHNICAL_DECISIONS.md), [ADR-027](docs/TECHNICAL_DECISIONS.md#adr-027--pc5s-licence-is-gpl-30-only-and-the-grant-is-stated-outside-the-licence-body)) |

**Navigate:** [Vision and status](#vision-and-current-status) · [Architecture](#architecture) · [Evidence](#evidence-boundaries) · [Roadmap](#roadmap) · [Build and validate](#build-and-validate) · [Documentation](#documentation) · [Legal and independence](#legal-and-independence)

## Progress

![PC5 completion view: roadmap and evidence-derived project progress](docs/assets/pc5-completion.svg)

<!-- pc5:completion:begin -->
**23.4% of PC5's declared scope is complete and evidenced.** 10 of 43 milestones are `complete` (23.3% counted by milestone), 37 of 158 acceptance criteria are met, and the destination `M19` is **BLOCKED**.

| Measure | Value |
|---|---|
| **Overall completion** | **23.4%** — criteria-weighted |
| **Same figure by milestone count** | 23.3% (the two models agree within 0.2 points) |
| **Earned weight / total weight** | 37 / 158 |
| **Milestones complete** | 10 of 43 in 15 workstreams |
| **Current milestone** | `M2a`, `M2b`, `M9`, `M10`, `M23`, `M24`, `M25`, `M27`, `M28` |
| **Remaining** | 18 not started, 6 blocked, 9 in progress |
| **By level of the hierarchy** | `L1` 59.1% · `L2` 50.0% · `L3` 0.0% · `L4` 0.0% · `L5` 0.0% · `L6` 0.0% — the low levels are the ones with evidence, the top levels have none yet |
| **Release-gating milestones** | 10 of 23 complete; outstanding: `M1`, `M2`, `M2a`, `M2b`, `M2c`, `M2d`, `M3`, `M7`, `M8`, `M23`, `M24`, `M28`, `M29` |
| **Partial credit** | excluded — no milestone declares `criteria_met`, so in-progress work counts 0 |
| **Windows application** | dated record `docs/evidence/2026-11-29-app-launch/record.json` **VERIFIED HEADLESSLY**; claim ceiling: application-builds (E1) — filed by hand from run annotations, because the job has written nothing into `docs/evidence/app/`; a hand-filed record is a reading of what the job said, never a job result of its own |
| **Hosted CI** | run `50436043180` **SUCCESS** at `5ec5a85` on `main`, 1977 host tests OK (3 skipped) |
| **Release readiness** | `M1b` **BLOCKED** — 2 acceptance criteria outstanding (nothing published: the `publish release assets` job in run `50436043180` was `skipped`) |
| **Last verified** | 2026-11-23 — `verify` recorded **passed** at `86b862f` (10/11 committed gate records passed) |

One number, one formula, one source: `python3 tools/completion.py model` reprints this calculation from `docs/architecture/roadmap.json` and the records under `docs/evidence/validation/`, and `python3 tools/completion.py check` fails if a milestone id is duplicated, a weight is undefined, an in-progress fraction is invented, or a percentage is typed into prose instead of generated here.
<!-- pc5:completion:end -->

## Vision and current status

The objective is genuine Sony PlayStation 5 system software executing on compatible PC hardware through PC5's own platform. It remains a research destination, not a demonstrated capability. PC5's own boot, kernel, app, guest models, test payloads, and interface are evidence only for those components themselves.

The repository brings together two related implementation surfaces:

- **PC boot and platform research:** bootloader, kernel, hardware/platform interfaces, build tooling, and test infrastructure. Building or emulating PC5's own boot path is not a PS5 OS boot.
- **Windows application research:** `app/` contains `PC5.Core` (C#/.NET 8) and `PC5.App` (WinUI 3 / Windows App SDK). The application and its contracts are under active development. Windows validation is a separate requirement; Linux-hosted checks cannot establish that the WinUI application builds or launches correctly on Windows.
- **Rust-first core:** a future architecture direction only. There is no Rust core in the current implementation.

The Windows validation record documents an unresolved WinUI window-initialization failure; do not infer a fix or a successful interactive launch without new, exact-commit Windows evidence. See [Windows validation](docs/engineering/WINDOWS_VALIDATION.md) and the [recorded launch failure](docs/evidence/2026-12-18-window-launch-failure/README.md).

![PC5 project dashboard: implementation and evidence status derived from the roadmap and committed records](docs/assets/pc5-dashboard.svg)

<!-- pc5:stats:begin -->
| | |
|---|---|
| Product version | `0.2.0` (single source: `Makefile VERSION`) |
| Roadmap document | `4`, updated 2026-12-01 |
| Milestones | 43 in 15 workstreams |
| Complete | 10 |
| In progress | 9 |
| Blocked | 6 |
| Not started | 18 |
| Destination | `M19` — Genuine system software boots on PC5 (DESTINATION) |
| Destination state | **BLOCKED** |
| Last recorded ISO verification | passed @ 86b862f |
| Last recorded test run | passed 1152/1152 @ 86b862f |
| Physical boot evidence | **none filed** |
| Genuine Sony software execution | **BLOCKED — nothing executed** |

Every cell is generated from `docs/architecture/roadmap.json` and `docs/evidence/validation/*.json` by `tools/presentation.py`; a statistic that is typed into the prose instead fails `make presentation-check`.
<!-- pc5:stats:end -->

### Status at a glance

The status table and figures below are generated from the roadmap and evidence records; they are not manually maintained claims.

![PC5 roadmap status: capabilities and milestones with their recorded states](docs/assets/pc5-architecture.svg)

<!-- pc5:status:begin -->
| Capability | State | Where it is recorded |
|---|---|---|
| ISO build and structural verification | **VERIFIED** | `M1a` `M1h` |
| BIOS boot path (legacy firmware) | **VERIFIED** | `M1a` |
| UEFI boot path | **VERIFIED** | `M1c` |
| Emulated PC boot harness (v86) | **VERIFIED** | `docs/TEST_RESULTS.md` |
| Real OVMF firmware gate on this machine | **NOT TESTED** | `docs/TEST_RESULTS.md` |
| Physical PC boot | **NOT TESTED** | no record filed — `docs/evidence/` |
| Hardware drivers for the qualified list | **NOT STARTED** | `M2` |
| Platform services (processes, syscalls) | **NOT STARTED** | `M3` |
| PS5 platform contract | **IN PROGRESS** | `M10` |
| PS5 platform device models | **NOT STARTED** | `M11` `M12` `M13` `M14` `M15` `M16` |
| Security and authenticity boundary | **BLOCKED** | `M17` |
| Genuine Sony system-software load | **BLOCKED** | `M18` |
| Genuine Sony system software executing | **BLOCKED** | `M19` |

States are generated from `docs/architecture/roadmap.json` by `tools/presentation.py` — `complete` renders as **VERIFIED** only when the milestone carries its evidence, and a physical claim needs a filed record under `docs/evidence/`. Nothing in this table is typed by hand.
<!-- pc5:status:end -->

![PC5 milestone progress by workstream](docs/assets/pc5-progress.svg)

The machine-readable [roadmap](docs/architecture/roadmap.json) is the status authority. The longer [roadmap guide](docs/ROADMAP.md) explains dependencies, planned work, and evidence requirements.

## Architecture

At a high level, the intended path runs from compatible PC hardware through PC5-owned boot and platform services, device and execution models, and finally to genuine PS5 system software. Each layer has its own contract and evidence threshold. The layers do not collapse into one claim:

| Layer | What it means | What it does not establish |
|---|---|---|
| Host and PC hardware | Windows host for the app, or qualified PC hardware for the platform work | Universal machine compatibility |
| PC5 application and core | C#/.NET application, lifecycle, diagnostics, storage intake and execution contracts | A working PS5 execution engine or a successfully launched desktop window |
| Boot, kernel and platform | PC5's own boot path and platform infrastructure | Execution of Sony code |
| QEMU guest backend | Generic guest execution through an emulator where supported and evidenced | PS5-specific CPU, device, firmware or OS compatibility |
| Genuine PS5 system software | The destination, which requires its own lawful, reproducible execution evidence | This is not established by a generic guest, PC5 payload, firmware pointer, or UI resemblance |

![PC5 boot and installation workflow: PC5 build and emulation are distinct from physical boot and the blocked PS5 system-software destination](docs/assets/pc5-boot-workflow.svg)

See [system architecture](docs/ARCHITECTURE.md), the [architecture specification](docs/architecture/PC5_ARCHITECTURE_SPEC_v2.md), and the [execution feasibility analysis](docs/architecture/EXECUTION_FEASIBILITY.md).

## Evidence boundaries

PC5 separates evidence levels so a result cannot silently stand in for a stronger claim. A recorded generic Linux guest under QEMU is **Generic Linux guest, E2 — not genuine PS5 execution.** It establishes generic guest execution only; it does not show a PS5 kernel, firmware, system-software component, or operating system running. The [latest filed guest evidence record](docs/evidence/real-guest/9ec64aa47/files/e2-record.json) and [evidence ladder](docs/PRODUCT_VISION.md#5-the-evidence-ladder-the-product-is-graded-on) keep that boundary explicit.

The project grades claims against this ladder, not against a single generic "boot" result:

| Level | Required evidence | Claim ceiling |
|---|---|---|
| `E0` | Research | Research findings only |
| `E1` | The PC5 application builds | Application-build evidence; not guest execution |
| `E2` | A generic guest boots | Generic guest execution only; not PS5 compatibility |
| `E3` | A PS5-related component is identified and validated | That component only |
| `E4` | Authorised PS5 system-software components execute | Those authorised components only |
| `E5` | The genuine PS5 operating system boots | Genuine PS5 OS boot |
| `E6` | The genuine guest operates inside `PC5.exe` with devices and services validated | Integrated genuine-guest operation |

These are evidence gates, not claims that the higher levels have been achieved. The current generic guest record is E2; it must never be described as E3–E6.

**Protected-input and test rule:** checks that require unavailable, proprietary, protected, or opaque firmware/system-software inputs are **NOT RUN** unless a lawful and explicitly authorised input path exists. A skipped, `action_required`, cancelled, or unavailable workflow is not a pass. Generic fixtures and PC5-authored payloads cannot substitute for genuine Sony components.

Orbis kernel/QEMU research is external research, not a PC5 implementation or evidence that a genuine PS5/Prospero kernel executed. The separate EDM-4X BIOS/NOR rebuild, protected PUP reference, and generic Linux guest records are distinct research categories; none substantiates another. See the [PS5 system-software research map](docs/research/PS5_SYSTEM_SOFTWARE_MAP.md) and [source ledger](docs/research/SOURCE_LEDGER.md) for the limits placed on research claims.

![PC5 evidence ladder: host/build and generic guest evidence are separate from genuine PS5 system-software execution](docs/assets/pc5-evidence.svg)

<!-- pc5:evidence:begin -->
| Evidence | Gate | Result | Recorded at | Date |
|---|---|---|---|---|
| Host and kernel tests | `make check` | **passed**, 1152/1152 | `86b862f` | 2026-11-23 |
| ISO structure and manifest | `make verify` | **passed** | `86b862f` | 2026-11-23 |
| Emulator execution (v86) | `make boot-test` | **skipped** | `86b862f` | 2026-11-23 |
| Stub firmware (unicorn) | `make stubtest` | **passed**, 58/58 | `86b862f` | 2026-11-23 |
| Real OVMF firmware | `make ovmf-test` | **passed** | `86b862f` | 2026-11-23 |
| Physical PC boot (UEFI/BIOS) | `tools/hw_record.py` | **NOT TESTED** — no record filed | — | — |
| Genuine Sony system software | — | **BLOCKED** — not present, not executed | — | — |

A record is a snapshot of one run at one commit. A run recorded against an earlier commit is not evidence for the current one, and no gate here is promoted by the existence of another gate's record.
<!-- pc5:evidence:end -->

**Current ceiling:** genuine Sony system-software execution is **BLOCKED** and has not been demonstrated. Physical hardware boot remains **NOT TESTED** where no qualifying record exists. A passing host test, a successful generic QEMU guest, an upstream research result, or a screenshot cannot be promoted into evidence for PS5 execution.

### What is blocked

The milestone-derived blocker list is maintained in the generated block below.

<!-- pc5:blockers:begin -->
| Milestone | What is blocked | Why |
|---|---|---|
| `M1b` | Automated CI and release publication | the pipeline is now active (installed as .github/workflows/build.yml on 2026-11-24, workflow 428605735); M1b still owes its two acceptance criteria: a tag that publishes pc5.iso, pc5.iso.sha256 and build-info.json, an… |
| `M17` | Security and authenticity boundary | no lawful trust path is known: the console's boot chain is anchored in Sony-specific silicon and fuses, and PC5 implements no circumvention (ADR-007, ADR-022). Until a lawful path exists this milestone can proceed onl… |
| `M18` | Genuine system-software load | requires a lawful, authenticated input (the M9 payload is absent from the tree) and the trust analysis of M17; PC5 will not decrypt or circumvent |
| `M19` | Genuine system software boots on PC5 (DESTINATION) | blocked on M17 (authenticity boundary) and M18 (lawful input); no evidence of any kind exists yet |
| `M20` | Genuine system-software runtime: services, shell and platform experience | blocked on M19 |
| `M21` | Genuine installation and reinstallation of the system software via PC5 | blocked on M17 and M18; the installation process has not been observed on PC5 and is not claimed |

A blocker is a dependency that cannot be satisfied here — a machine, a workflow permission, or a lawful path to Sony's authentication. None of them is work in progress.
<!-- pc5:blockers:end -->

### Sony system-software input

The repository's Sony package reference is a **Git LFS pointer**, not a distribution of its payload. PC5 does not include proprietary system software, keys, extracted components, or a decryption path. Package identity or availability is not evidence of execution.

<!-- pc5:pup:begin -->
| Property | Value |
|---|---|
| working-tree content | a Git LFS pointer (135 bytes, `sha256 6e8f5a459551…`) |
| declared object | `oid 42ea0e5aad13…`, size 1,423,697,408 B |
| payload in this checkout | **no** — only the pointer is tracked |
| analysed, decrypted or executed | **no**, in any sense |

Read from the tracked file on every generation through `tools/pup_format.py`'s pointer grammar, so a size that drifts, duplicates or stops being a number is refused here rather than printed. Package type and version remain **UNVERIFIED**: a pointer is not an analysis.
<!-- pc5:pup:end -->

See the [system-software target](docs/PS5_SYSTEM_SOFTWARE_TARGET.md) and [compatibility status](docs/PS5_COMPATIBILITY_STATUS.md).

## Roadmap

The roadmap is evidence-gated and intentionally does not promise a delivery date:

1. **Qualify the PC platform:** establish physical boot and installation, then grow the documented hardware and driver surface.
2. **Build platform services:** develop memory, execution, storage, graphics, input and other service contracts with tests and measurements.
3. **Harden the Windows application:** resolve launch and interaction issues, validate on real Windows hosts, and evolve the core/backend architecture. Rust-first work is future scope, not current code.
4. **Investigate genuine compatibility:** only pursue system-software execution through a lawful and technically supported route, with reproducible evidence. The destination remains blocked until that evidence exists.

Milestone state and blockers are generated above from [`docs/architecture/roadmap.json`](docs/architecture/roadmap.json). See the [product vision](docs/PRODUCT_VISION.md) and [compatibility status](docs/PS5_COMPATIBILITY_STATUS.md) for the full context.

## Build and validate

For the PC boot-image/tooling path, start with the maintained [build guide](docs/BUILDING.md). It documents the supported toolchain, dependencies, and target-specific commands. For orientation, the repository's Makefile provides these separate operations:

```sh
make iso                 # build the PC5 boot image
make verify              # independently verify the built image
make docs-check          # validate documentation links and documented commands
make presentation-check  # check generated README/About content and figures
make brand-check         # validate the project identity and brand rules
```

These commands cover different scopes. An ISO build or verification does not validate the Windows application, physical hardware, or PS5 system-software execution. Do not substitute a Linux build for the Windows-specific steps in the [Windows validation procedure](docs/engineering/WINDOWS_VALIDATION.md). Follow that procedure for the pinned .NET/Windows App SDK environment and exact-source validation; this repository's recorded WinUI launch failure remains unresolved.

For test scope and evidence ceilings, consult the [testing strategy](docs/TESTING_STRATEGY.md) and [gate inventory](docs/GATES.md). Generated status is checked with `make presentation-check`; its writer is `make presentation`.

## Writing the image to a USB device

Use the dedicated [installation instructions](docs/INSTALLATION.md) and verify the destination device before writing. This README intentionally does not include a destructive device command.

## Documentation

| Topic | Start here |
|---|---|
| Product identity and research boundaries | [About PC5](docs/ABOUT.md), [product vision](docs/PRODUCT_VISION.md) |
| Architecture | [Architecture overview](docs/ARCHITECTURE.md), [architecture specification](docs/architecture/PC5_ARCHITECTURE_SPEC_v2.md), [execution feasibility](docs/architecture/EXECUTION_FEASIBILITY.md) |
| Progress and compatibility | [Roadmap](docs/ROADMAP.md), [compatibility status](docs/PS5_COMPATIBILITY_STATUS.md), [machine-readable roadmap](docs/architecture/roadmap.json) |
| Build and test | [Build guide](docs/BUILDING.md), [testing strategy](docs/TESTING_STRATEGY.md), [gates](docs/GATES.md) |
| Windows app | [`app/README.md`](app/README.md), [Windows validation](docs/engineering/WINDOWS_VALIDATION.md) |
| Research and evidence | [PS5 system-software target](docs/PS5_SYSTEM_SOFTWARE_TARGET.md), [compatibility research](docs/PS5_COMPATIBILITY_ARCHITECTURE.md), [evidence records](docs/evidence/) |
| Contributing | [Contribution guide](CONTRIBUTING.md), [technical decisions](docs/TECHNICAL_DECISIONS.md) |
| Licensing | [PC5's grant](LICENSING.md), [verbatim GPL text](LICENSE) |

## Legal and independence

PC5 is an independent research project and is not affiliated with, endorsed by, or sponsored by Sony Interactive Entertainment. PlayStation and PS5 are Sony marks. References identify the research target; they do not imply access to, endorsement of, or compatibility with Sony software.

The project does not distribute Sony firmware or keys and does not claim a lawful route to decrypt or circumvent protections. Do not add proprietary system-software payloads or extracted components. The repository's grant is **GPL-3.0-only**; see [`LICENSING.md`](LICENSING.md) and the verbatim [`LICENSE`](LICENSE). The grant does not grant rights to Sony's marks, software, or other third-party materials.

PC5-authored tests, fixtures, diagrams and interfaces are engineering materials, not Sony artifacts. Read [CONTRIBUTING.md](CONTRIBUTING.md) before proposing changes.
