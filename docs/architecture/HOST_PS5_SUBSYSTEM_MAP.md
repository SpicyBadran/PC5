# PC5 — host ↔ PS5 subsystem map

Every subsystem PC5 touches, classified by **what runs today**, and separated from what only has a name.
Written by tracing source and the hosted execution path, not by reading this repository's own prose: each row
names its files and symbols, so a reader can open the file and check the claim. The classification vocabulary is
deliberately blunt — *a PS5-named interface is not a PS5 implementation, a Windows host probe is not PS5 hardware
compatibility, and a generic guest boot is not PS5 OS execution.*

Ceiling for the whole map: `application-builds (E1)` — see [../PROGRESS.md](../PROGRESS.md). The ladder PC5
grades itself on is `EvidenceLevel` in `app/src/PC5.Core/Execution/Contracts.cs`: `Research` (E0),
`ApplicationBuilds` (E1), `GenericGuest` (E2), `IdentifiedComponent` (E3), then partial and full genuine
execution. What is *earned* is E1, with E2 reached for a **generic** guest by the hosted `real-guest` job of
`build.yml` on `ubuntu-24.04` (`tools/real_guest_evidence.py` is the grantor, and it is invoked there and
nowhere else — `windows-app.yml` does not call it) — that
distinction is the whole content of this document.

| Class | Meaning |
| --- | --- |
| **host** | Windows host implementation: asks the machine it runs on a question |
| **orchestration** | PC5 application/UI/service code that decides, sequences and reports |
| **generic** | guest infrastructure that is not PS5-specific and would run anything |
| **low-level** | PC5-owned PC firmware/boot/image code (`boot/`, `kernel/`, `psm/`) |
| **interface-only** | a PS5-shaped name exists in a type or setting; no PS5 behaviour is implemented |
| **research** | specification/analysis evidence in `docs/`; no code path |
| **missing** | nothing implements it |

## The map

| Subsystem | Files, symbols, runtime path | Inputs → outputs | Tests and evidence | Class | Missing / unresolved |
| --- | --- | --- | --- | --- | --- |
| Host discovery and capability probes | `PC5.Core/Diagnostics/RuntimeHostProbe.cs`, `PC5.App/Platform/WindowsHostProbe.cs`, rendered by `HostCapabilityReport.cs` | OS/architecture/runtime facts → a report with a `Ceiling` (`HostSupportResult`) | `app/tests/PC5.Core.Tests` (structure gates run without .NET too); hosted `Application structure gates` job | **host** | Nothing PS5-shaped: it reports a PC. Not a statement about PS5 hardware |
| CPU feature discovery | `Diagnostics/HostCpuInventory.cs` → bounded host `X86Base.CpuId` reads at advertised basic/extended leaves; `HostInstructionSetSurface.cs` → JIT-enabled ISA classes; record-backed generic launches separately pin QEMU `q35`/TCG/`EPYC-Rome` and the guest payload reports its selected virtual CPUID leaves | raw host vendor/brand string, maximum leaves, selected raw registers, separate runtime-enabled ISA names, and (only in an actual generic-guest serial capture) guest-side CPUID bound to image nonce and boot id | `HostCpuInventoryTests` gates leaf bounds, byte order, unsupported architectures and the explicit host-only ceiling; `HostInstructionSetSurfaceTests` checks runtime availability reporting; the guest evidence judge checks the recorded generic profile and its guest-side report | **host + generic guest evidence; not PS5** | Host CPUID and JIT flags are not the guest profile. `q35`/TCG/`EPYC-Rome` describes only the generic QEMU VM; the genuine system's exact CPU requirements remain unknown. No host or generic guest vendor, signature or feature bit is a compatibility result |
| Memory and address space | `boot/uefi64/pagetables.h`, `boot/loader.S`, `kernel64/` | physical-memory map of **this** PC → identity/paging setup for the PC payload | `make check` image gates, OVMF boot leg | **low-level** | No guest-memory model at all: the emulator is handed an image and a machine type, and PC5 never maps or mediates guest RAM. PS5 memory layout: `research` |
| Storage and block devices | `PC5.Core/Storage/Iso9660ElTorito.cs` (`Iso9660ElToritoProbe`, `BootStructureStatus`), `tools/eltorito.py` + `tools/verify_iso.py` + `tools/iso_manifest.py` (two readers, one catalog law), `psm/` manifest registry | ISO file → boot-structure report; manifest → per-file digests | `tests/test_eltorito.py` (`SectionIndicatorLawTests`, `BothReadersAgreeTests`), `make verify` against the shipped image | **low-level** (host-side writer/reader) | **guest-visible block-device model: missing.** A guest booted here sees what QEMU gives it, not a PS5 storage stack; `docs/PROGRESS.md` row 9 names the same gap |
| System-image intake | `PC5.Core/Storage/SystemImageIntake.cs` (`SystemImageStatus`, `SystemImageDescriptor`) | a descriptor file + payload path → a status report that **refuses** PS5 material | `SystemImageIntakeGateTests` (every status the type can report is reached; no claim of mounting/copying/running reaches the surface) | **orchestration**, with a PS5-shaped *refusal* | Intake is descriptor-driven and refusal-first by design; the real blocker is lawful provenance, not code |
| PUP intake, parsing, identity, integrity | `PC5.Core/Firmware/FirmwareArtifact.cs` (`LfsPointer`, `FirmwareArtifactProbe`), `Firmware/PupContainer.cs` (`PupContainerVerdict`: `Absent`, `Unreadable`, …; `PupIntegrityState`); host tools `tools/pup_format.py` (the grammar owner), `tools/pup_identity.py`, `tools/firmware.py` | a path → a verdict about a bounded prefix; never a decryption | `tests/test_pup_format.py` (`PointerReaderAgreementTests` and siblings), `tests/test_firmware.py` | **interface-only** + **research** | `PS5UPDATE.PUP` in this tree is a 135-byte pointer naming 1,423,697,408 bytes — it is *not* firmware. Container parsing stops at the header grammar: no authenticated decryption, no key material, no payload extraction, all of which are out of policy here |
| Boot chain | `boot/`, `boot/uefi/`, `boot/uefi64/`, the El Torito catalog in the built image, `tools/ovmf_setup.sh`, `make ovmf-test`, `make ovmf-test-both`, `make ovmf-check` (the genuine-OVMF gate) | built ISO → firmware boot attempt under real OVMF → serial evidence | the `UEFI boot under genuine OVMF` job (hosted), `make ovmf-test` and `make ovmf-test-both` locally | **low-level** | This chain boots **PC5's own** payload on PC firmware. Sony's boot flow (secure boot, sroot/rivet relationships) is `research`/`missing`: `docs/playstation/BOOT_FEASIBILITY.md` |
| Kernel entry and execution | `kernel/`, `kernel64/` (PC-side), `tools/guest_init.c` (the generic guest's init), `PC5.Core/Execution/GuestProcess.cs`, `EmulatorGuestBackend.cs` | emulator command line + image → child process, serial stream, stop request | `Real emulator guest integration` job; `app/tests/PC5.Core.RealGuest.Tests`; `tools/real_guest_evidence.py` grades E2 criteria | **generic** | Nothing here enters a PS5 kernel. `GuestKind.Ps5Component`/`Ps5SystemSoftware` are refused **twice**: in `GuestImageRecord` (the file: "PC5 cannot run PS5 material and will not try") and in `EmulatorGuestBackend` (the capability: "needs the secure-boot and hypervisor layers PC5 does not have") |
| Interrupts, exceptions, timers, scheduling | none | — | no test reaches one | **missing** | PC5 does not model an interrupt controller, a timer source or a scheduler for a guest; the generic guest runs on QEMU's devices. A PS5 guest would need both the hypervisor layer and the platform timer/interrupt topology, which no file in this repository implements |
| Device discovery and drivers | `WindowsHostProbe.cs` (host devices), `tools/emulator_capabilities.py` (what the emulator can be told) | host/emulator inventory → capability reports | structure gates; the capabilities tool's own tests | **host** + **generic** | No PS5 device model (no southbridge, no JMicron-class storage controller, no Bluetooth/BT stack seam). `docs/playstation/SYSTEM_FEATURE_PARITY.md` keeps the parity questions as questions |
| GPU / display / graphics execution | `brand/` assets and the WPF UI (`PC5.App/MainWindow.xaml.cs`, `App.xaml.cs`) are the only pixels PC5 produces | settings + session state → window content | `Application structure gates (no .NET required)`, which pins that the UI never claims a render path | **orchestration** | No GPU device model, no shader path, no display output for a guest. The named host-side probe in `WindowsHostProbe.cs` is about *this* PC. `docs/playstation/` keeps the APU facts as specification |
| System services and runtime dependencies | `PC5.Core/Services/ServiceRegistry.cs`, `Configuration/SettingsStore.cs`, `Pc5Settings.cs`, `Lifecycle/ExecutionStateMachine.cs`, `Logging/Log.cs` | settings keys → registered services → lifecycle transitions | `SettingsAndLogTests`, `TestBackendLifecycleTests`, the lifecycle gate suite | **orchestration** | The PS5-side service layer (orbis/orbit runtime, `ap09`-class userspace) is `research` only: `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md`, `docs/PS5_SYSTEM_SOFTWARE_TARGET.md` |
| `PC5.exe` startup and diagnostics | `PC5.App/Diagnostics/StartupSelfCheck.cs` (`pc5.selfcheck.result ok`), `Diagnostics/GuestBootRun.cs`, `Versioning/BuildInfo.cs` | the shipped exe + `--diagnostics` → a one-line machine-readable marker, a launch record | hosted `PC5.exe starts, holds and stops a real guest` job; `docs/evidence/2026-11-29-app-launch/record.json` | **host** + **orchestration** | The self-check proves *this build starts and reports*, on a Windows runner, with no interactive desktop (so `window_shown` is a literal `false`, deliberately) |
| Generic guest execution and shutdown | `EmulatorGuestBackend.cs`, `GuestEngineFactory.cs` (the one composition point), `GuestSession.cs`, `GuestProcess.cs` (`system_powerdown` then `quit` on the monitor socket), `UnsupportedBackend.cs` (the refusal that is composed, not a fall-back) | machine type + image + kernel args → boot, serial frames, graceful stop | `BothReadersAgreeTests`-style independent readers, `tools/real_guest_evidence.py` (E2 criteria), hosted guest job | **generic** | Genuine-PS5 guest execution: **unmeasured**. `e2_earned=True` in a bundle is a statement about the generic guest's criteria and must not be read as E3 or above |

## The dependency graph, in the five layers the map is for

```
L0  Windows host            WindowsHostProbe · RuntimeHostProbe · HostInstructionSetSurface
     │                      → reports about THIS PC, and a Ceiling. No PS5 inference available here.
     ▼
L1  PC5 application         GuestEngineFactory (composition) · ExecutionStateMachine · ServiceRegistry
     │                      · StartupSelfCheck · SystemImageIntake (refusal-first)
     ▼
L2  Execution engines       EmulatorGuestBackend (generic) │ UnsupportedBackend (refuses by name)
     │                      ▲ GuestKind.Ps5Component / Ps5SystemSoftware never reach an engine:
     │                        refused in GuestImageRecord and again in EmulatorGuestBackend
     ▼
L3  PC image and boot       boot/ boot/uefi64 (pagetables) kernel/ kernel64/ psm/
     │                      · Iso9660ElTorito + tools/eltorito.py (one catalog law, two readers)
     ▼
L4  Evidence and reporting  tools/real_guest_evidence.py (E2 criteria) · evidence_bundle.py
     │                      · host_tally.py (the one tally parser) · ci_triage.py · ci_report.py
     │                      · progress_record.py (filing) · completion.py → generated README/About rows
     ▼
L5  PS5-specific            docs/research/PS5_SYSTEM_SOFTWARE_MAP.md · docs/playstation/* ·
                            Firmware/PupContainer.cs (grammar + verdicts over a bounded prefix)
                            ✗ no implementation: no secure-boot layer, no hypervisor, no PS5 device,
                              no PS5 kernel entry, no authenticated payload handling
```

1. **What runs today:** L0–L4, on a Windows runner, against a **generic** guest image; the shipped `PC5.exe`
   starts, holds and stops that guest and files a bundle the repository re-hashes on every `make check`, and whose member list is now checked against the census the collector wrote, so a bundle that lost a file cannot verify (§133).
2. **What exists only as an interface:** `GuestKind.Ps5Component`/`Ps5SystemSoftware` (classification labels
   whose only behaviour is refusal), `FirmwareArtifactProbe`/`PupContainer` (a verdict over a prefix),
   `docs/PS5_SYSTEM_SOFTWARE_TARGET.md`'s target surface.
3. **What is generic PC infrastructure:** everything in L2's emulator path, L3, and the ISO/boot/OVMF chain —
   reusable, and none of it evidence about Sony's platform.
4. **What requires PS5-specific research:** the boot chain's authentication relationships, the platform device
   tree, the timer/interrupt topology, the service/runtime layer, and any instruction-set requirement list —
   all held as questions in `docs/playstation/` and `docs/research/`, none invented here.
5. **What needs lawful inputs or hardware:** a genuine, lawfully obtained system-software package with a
   provenance record; a signed update path this project is permitted to read; physical hardware (or an
   authorised equivalent) to observe boot behaviour against. Until then E3 `IdentifiedComponent` cannot be
   earned by any code change in this repository.
6. **Smallest meaningful next step:** the one gap that is *purely* engineering — a guest-visible block-device
   and device-tree seam at L2/L3 (`EmulatedGuestOptions` today names an image and a machine, nothing else).
   Without it there is no place to attach a payload's storage or device expectations, so research findings have
   nowhere to land; it is host-side work, needs no Sony material, and is testable by the same
   refuse-until-verified pattern the intake code already uses.

## What this map changed in production, and what it refused to change

*Changed:* the reporting layer's second copy of the tally law. `tools/ci_report.py` decided "this gate failed"
with `any(line.startswith("FAILED") for l in tally)` while `tools/host_tally.py` existed precisely to stop
answering that question by scanning. A test printing `FAILED (failures=1)`, or an earlier leg's verdict in a
multi-leg log, marked a healthy gate as the culprit and pointed the reviewer away from the step that actually
died. `ci_report.suite_verdict()` now delegates to the same parser the hosted tally uses, both callers share it,
and `Ran 0 tests` keeps §121's meaning (a collection gap, not a pass and not a failure). See
[../TEST_RESULTS.md](../TEST_RESULTS.md) §132.

*Refused to change:* no PS5-facing behaviour was invented to make this map look finished. The `missing` rows
above stay `missing`, because the honest content of a subsystem map for this project is that L5 has no
implementation, and writing one would mean inventing undocumented Sony internals.
