# `app/` — the PC5 Windows 11 application

This is the source tree for **`PC5.exe`**, the Windows host application PC5 is building
toward the objective of running the genuine Sony PlayStation 5 operating system.

```
app/
├── PC5.sln                      the solution: two projects and their tests
├── Directory.Build.props        shared language/analysis rules for everything under app/
├── global.json                  the .NET SDK floor this tree is written against
├── src/PC5.Core/                net8.0, dependency-free: lifecycle, settings, logging,
│                                diagnostics, execution contracts, firmware integrity reads
├── src/PC5.App/                 WinUI 3 / Windows App SDK, x64, MSIX. The window, and the
│                                Windows-only host probes. No lifecycle rule lives here.
└── tests/PC5.Core.Tests/        behaviour tests for the core, runnable on any .NET 8 host
```

## What is real here

| Claim | Status |
|---|---|
| Source exists for a core library, a Windows application and tests | yes, in this directory |
| The core has no Windows reference | enforced by `tests/test_pc5_app_structure.py` |
| The application builds, tests and launches on Windows 11 | **builds and tests: yes.** The hosted `windows app` workflow restores, builds and runs the core suite on `windows-latest`; 26 runs are filed at `docs/evidence/2026-11-29-app-launch/record.json`, and the run at this head is what re-verifies the two new C# files, because no host in this sandbox has a `dotnet`. **Window shown: no** — `where the parked process waits` and `the application's own window shown` are the rows that record still cannot print |
| Anything PS5 executes | **no.** Two backends exist. `Pc5TestBackend` is named "PC5 test backend (not PS5)" in its own `DisplayName`; `EmulatedGuestBackend` (EXP-BF) drives a real emulator through the same contract and is capped by the same rule — it recognises a boot only from a marker line read back from the guest's own serial file, and refuses a PS5 system-software image with a pointer to `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md` §6. No guest has been booted through either one here |

The build, test and packaging commands, and the physical-Windows procedure that proves them,
live in [`../docs/engineering/WINDOWS_VALIDATION.md`](../docs/engineering/WINDOWS_VALIDATION.md).
The evidence ladder this tree is graded against (`E0`…`E6`) is
[`../docs/research/VIRTUALIZATION_BACKENDS.md`](../docs/research/VIRTUALIZATION_BACKENDS.md) and the
milestone graph. `app/` was written to sit at **E0** until a Windows job had run; the hosted workflow has run, and it files
`application-builds (E1)` — the ceiling `BuildInfo.BuildEvidenceCeiling` repeats in the binary, and still the highest
level any claim in this directory may use. A backend's *declared ceiling* and its *earned level* are deliberately
different numbers: `Pc5TestBackend` declares `GenericGuest` as the limit `M24` requires and earns `ApplicationBuilds`
for a running workload, and `StartupSelfCheck` prints `ceiling-is-a-limit-not-a-claim` so the app certifies the
difference rather than the collapse of it.

## Rules for anyone adding to this tree

1. `PC5.Core` stays `net8.0` with **zero** package references, so its tests run anywhere.
2. A new execution backend declares its own `MaximumEvidenceLevel` before it can be selected.
3. No string in this directory may say PS5 software ran, boots, or is supported.
4. The window renders what the core computed; it computes nothing itself.
