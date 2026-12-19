# Roadmap

**PC5 — An independent engineering project that builds PC-side boot, hardware and compatibility infrastructure toward running genuine Sony PlayStation 5 system software on compatible PC hardware.**

The destination is to run the genuine Sony PS5 system software on compatible PC
hardware. This page is the human-readable view of the milestone graph; the data
lives in [`docs/architecture/roadmap.json`](architecture/roadmap.json) and the
generated view in
[`docs/architecture/PC5_MILESTONE_GRAPH.md`](architecture/PC5_MILESTONE_GRAPH.md).
`make roadmap` fails if they disagree.

A milestone is not done because its documentation exists: `complete` requires
acceptance criteria met **and** evidence committed, and the tool checks that the
evidence path exists.

---

## 1. The six levels, and where the project stands

| Level | Statement | State today |
|---|---|---|
| 1 | PC5 boots on qualified PC hardware | **emulated only** — SeaBIOS and real OVMF firmware; no physical machine yet (`M1`) |
| 2 | PC5 controls the required hardware through its own architecture | partial: PCI/ACPI inventory, ATA PIO, PS/2, FAT32; 64-bit local APIC xAPIC bring-up, exception capture, a PIT-calibrated TSC and MADT CPU enumeration (no interrupt delivery, no preemption, no secondary-CPU bring-up); no NVMe, USB (`M2`, `M2a`, `M2b`) |
| 3 | Core platform services work | not started for the platform (`M3`, `M2c`, `M2d`, `M7`); M24 remains `in_progress` pending its acceptance criteria. Build/test evidence applies only to the exact SHA that ran, and generic-guest execution is not Sony OS compatibility. The pre-push API snapshot and its date boundary are recorded in [`docs/TEST_RESULTS.md` §145.18](TEST_RESULTS.md). |
| 4 | PS5 execution and system-software interfaces exist and are experimentally validated | **partial** — the platform contract, evidence registry and ten PC5-authored interfaces exist and pass 261 conformance checks (`M10`, acceptance met); no console-side behaviour is modelled yet (`M11`–`M16`) |
| 5 | Genuine system-software compatibility | **blocked** — the authenticity boundary (`M17`) and a lawful input (`M18`) |
| 6 | Platform experience | not started as a console experience (`M4`, `M5`), `M20` blocked; the *application* surface `M23` remains `in_progress` pending real Windows desktop evidence. A successful build, test suite, headless launch, and verified artifact must each be tied to the exact source SHA; none alone demonstrates a navigable window or user interaction. No interactive acceptance is recorded here. |

Nothing above level 1 is claimed, and level 1 itself is claimed only for
emulators. The evidence classes for each level are fixed in `roadmap.json`
(`product.levels`) so that "level 5" cannot be redefined later by enthusiasm.

## 2. What is actually complete

Ten milestones are complete. Nine are infrastructure or storage work the
destination needs; the tenth (`M22`) is the transformation's baseline, whose
acceptance criteria are about producing records rather than running code:

| Milestone | What it delivered | Evidence |
|---|---|---|
| `M0` | one platform, one destination: this realignment, ADR-019…022 | `ARCHITECTURE_DISCREPANCY_REPORT.md`, `PC5_ARCHITECTURE_SPEC_v2.md` |
| `M1a` | reproducible BIOS boot medium | `make iso`, `make verify`, `TEST_RESULTS.md` |
| `M1c` | UEFI boot path, booted by genuine OVMF firmware; handover window validated against the firmware memory map, retry policy and read-back exercised against stub firmware | `make ovmf-test` (§16), `make stubtest` 58/58 (§18) |
| `M1h` | hybrid MBR: the same image boots as a hard disk | MRB-disk boot with the CD detached |
| `M1d` | ATA PIO write with verified read-back | `wtest`, boot-test image comparison |
| `M1e` | MBR/GPT partition discovery | `partitions … status=ok` / `status=crc` |
| `M1f` | read-only FAT32 | kernel SHA-256 equals an independent reader |
| `M1g` | FAT32 create | independent read-back, mirrors equal |
| `M1i` | FAT32 overwrite, directories, 8.3 paths | 50 host tests, second-boot read-back |
| `M22` | the measured baseline: inventory, the firmware input verified as an object, path verdicts, ADR-028…037, and the corrected licence sentence | `docs/TRANSFORMATION_BASELINE.md`, `docs/research/PS5_FIRMWARE_AND_PUP.md`, `docs/architecture/EXECUTION_FEASIBILITY.md` |

## 3. The destination workstream (`WS10`)

The thirteen PS5 milestones, in the order they become possible. Everything before
`M17` is buildable without Sony bytes, which is why it is scheduled first.

| Milestone | What | State |
|---|---|---|
| `M9` | system-software baseline and provenance record (the package is a protected input) | **in progress** — pointer recorded, payload absent |
| `M10` | PS5 platform contract, device by device, unknowns marked | **in progress** — acceptance met: 38 claims over 4 sources, 10 interfaces, 261 conformance checks, 16 caught mutations. Held from `complete` by the evidence-level rule (level 4 with level 1–2 evidence); no Sony software executed |
| `M11` | virtual platform core: CPU and privileged execution | not started |
| `M12` | memory architecture model: unified memory, GPU-visible mappings | not started |
| `M13` | storage and I/O device model | not started |
| `M14` | graphics device model | not started |
| `M15` | audio and USB device model | not started |
| `M16` | system-services device model: timers, queues, IPC, RTC | not started |
| `M17` | security and authenticity boundary | **blocked** — no lawful trust path known; analysis only |
| `M18` | genuine system-software load | **blocked** on `M17` and a lawful input |
| `M19` | genuine system software boots on PC5 — **the destination** | **blocked** |
| `M20` | genuine runtime: services, shell, platform experience | **blocked** |
| `M21` | genuine installation and reinstallation via PC5 | **blocked** |

`M6` ("genuine Prospero research") is not deleted: it is recorded as superseded
by `M9`–`M21`, and the validator refuses a graph in which those milestones are
missing.

## 4. The destination path

```
M0 -> M1d -> M1e -> M1f -> M1g -> M1i -> M1 -> M2a -> M2 -> M2b -> M3
   -> M11 -> M12 -> M13 -> M14 -> M19
```

This is the longest chain in the graph that ends at the destination, and
`python3 tools/roadmap.py path` prints it from the data. That is
the architectural statement of ADR-019: the work that reaches genuine PS5 system
software is the product's critical path, not a side branch. The previous roadmap
had no PS5 milestone on its critical path and a test that would have failed if
one appeared there.

## 5. Workstreams, and what each one serves

| WS | Workstream | Milestones | Serves |
|---|---|---|---|
| WS0 | Governance | `M0` | all levels |
| WS1 | Hardware discovery and compatibility | `M1`, `M2` | 1–2 |
| WS2 | CPU architecture and execution environment | `M2a` | 2, 4 |
| WS3 | Firmware and boot | `M1a`, `M1c`, `M1h` | 1 |
| WS4 | Memory management | `M2b` | 2, 4 |
| WS5 | Storage and filesystem | `M1d`–`M1i` | 2 |
| WS6 | GPU and graphics | `M7` | 3, 4 |
| WS7 | Audio | `M2c` | 3, 4 |
| WS8 | USB and controllers | `M2d` | 3 |
| WS9 | System services and OS interfaces | `M3` | 3 |
| WS10 | **PS5 platform compatibility** | `M6`, `M9`–`M20` | **4–5** |
| WS11 | Game execution and runtime | `M5` | 6 |
| WS12 | Installation, recovery, updates | `M1b`, `M8`, `M21` | 1, 3 |
| WS13 | Product experience | `M4` | 6 |
| WS14 | **Windows host application** (`PC5.exe`) | `M23`, `M24` | 1, 6 |

## 6. Next tasks, in dependency order

**Current Windows launch evidence (2026-12-18):** the owner tested the `pc5-windows-test-build` artifact from run `49261070118` at exact source SHA `ccf5af293a925e1348f7c2f675b701f17eee9f40`; it failed reproducibly while loading `MainWindow.xaml`, with a WinUI `XamlParseException` and a WER report naming `Microsoft.UI.Xaml.dll` 3.1.6.0. The failure is recorded in [`docs/TEST_RESULTS.md` §146](TEST_RESULTS.md#146-windows-11-window-launch-failure-and-the-first-runtime-xaml-diagnostic-path-2026-12-18). No specific XAML node is yet proven responsible. A Windows CI UI-smoke path and richer parser diagnostics are being added; neither a source candidate nor the headless path constitutes a verified launch. Keep `M23` `in_progress` and do not publish the failed artifact as a valid test build.

1. **`M23` — interactive `PC5.exe` acceptance.** A prior-audit note attributes workflow-dispatch
   run `48192866680` to committed SHA `0214fcee5f3bd67337c85a1ffe497e520316398f` and reports
   a 280,576-byte `PC5.exe`, SHA-256
   `EEBC90525C03F48966399067069BFE06BD6A52276EB2524CBF1B2C1604F5A231`, and 285/285 tests.
   The prior audit entry is dated `2026-11-16` but records run/commit timestamps from `2026-12-08`–
   `2026-12-09`; §145.18 records the trusted session date, sandbox clock output, and a separate live
   pre-push API query. The query reported those dispatch states at the committed base SHA; it did not
   revalidate old test-count/hash annotations or inspect historical artifact bytes. Even if accurate,
   the recorded self-check was headless and did not establish a navigable window, user interaction, or
   restart behavior. For every candidate revision, verify the exact-SHA Windows/.NET build and tests,
   then download and independently inspect its Windows artifact before using the interactive desktop
   procedure in [`docs/engineering/WINDOWS_VALIDATION.md`](engineering/WINDOWS_VALIDATION.md).
   Reconcile all seven M23 criteria, including navigation/state transitions, settings restart and
   corrupt-file handling, and clean shutdown. Keep `M23` `in_progress` until the criteria are
   demonstrated on a real Windows desktop.
2. **`M1` — physical boot.** One machine from the qualification list, BIOS and
   UEFI, serial logs committed. Everything above level 1 is emulated until this
   exists.
2. **`M10` — platform contract.** Acceptance met: `docs/architecture/PS5_PLATFORM_CONTRACT.md`
   revision r1, backed by `psm/` (registry, rule engine, linkage audit, ten
   test doubles) and its conformance and mutation suites. It gates all device
   modelling and needed no Sony bytes. It is recorded as `in_progress` rather than
   `complete` because a level-4 milestone may not be complete while only levels 1–2
   have evidence; the work itself is documentary and says nothing about the
   console's behaviour, and every `UNKNOWN` row is a refusal.
3. **`M2a`/`M2b` — CPU and memory.** Long mode, APIC, SMP, paging, protection:
   the host side of the model, and level 2 evidence.
4. **`M11` — virtual platform core.** The first milestone that runs something
   *inside* the model (a PC5 conformance payload, not Sony software).
5. **`M17` — the security boundary analysis.** Publishable whatever the answer,
   and the answer decides whether level 5 is reachable at all.

## 7. What this roadmap refuses to do

* It does not put a look-alike interface on the critical path and call it
  progress: `M4` is level 6, owned by WS13, and explicitly not the destination.
  The same rule binds `M23`: the Windows build, unit tests and headless self-check
  are evidence about the application, not proof of a navigable window. A separate
  Windows-run generic Linux guest check is not Sony execution. `M23` remains
  `in_progress`; its evidence paths do not waive the unmet interactive acceptance
  criteria. The pre-patch exact-tip audit and its evidence limits are recorded in
  [`docs/TEST_RESULTS.md` §145.14](TEST_RESULTS.md).
* It does not schedule level 5 as if a prerequisite existed: `M17`–`M21` are
  `blocked` with named blockers, not `in_progress` with optimistic dates.
* It does not allow an experimental component to gate a release (ADR-021), and it
  does not allow the destination workstream to be deleted for tidiness.
* It does not count documentation as completion: `complete` requires evidence
  paths that exist and that a gate can re-run.

## 8. History

The M0–M9 record this file used to carry described the two-track period. It is
preserved in [`docs/TEST_RESULTS.md`](TEST_RESULTS.md) (sections 9–16),
[`docs/architecture/REPOSITORY_AUDIT_2026-11-15.md`](architecture/REPOSITORY_AUDIT_2026-11-15.md)
and, as the superseded architecture,
[`docs/architecture/PC5_ARCHITECTURE_SPEC_v1.md`](architecture/PC5_ARCHITECTURE_SPEC_v1.md).
The `legacy` field on each milestone maps the old names to the current ones.

**2026-11-28 — the transformation enters the graph.** The owner's directive numbered its
own milestones `M0`–`M7`, which collide with the ids above; ADR-036 maps them to `M22`–`M29`
and leaves every earlier id pointing at the same work it always did. Adding eight milestones
whose acceptance criteria are unmet moved the published figure *down*, from 26.7 % to 23.4 %,
which is the property this page is meant to have: declaring scope costs progress, and no
document is allowed to edit the number to recover it.
