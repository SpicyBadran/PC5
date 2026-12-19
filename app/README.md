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
├── src/PC5.App/                 WinUI 3 / Windows App SDK, x64, unpackaged and
│                                self-contained. The window and Windows-only host probes;
│                                no lifecycle rule lives here.
└── tests/PC5.Core.Tests/        behaviour tests for the core, runnable on any .NET 8 host
```

## What is real here

| Claim | Status |
|---|---|
| Source exists for a core library, a Windows application and tests | yes, in this directory |
| The core has no Windows reference | enforced by `tests/test_pc5_app_structure.py` |
| Pre-push committed-base Windows-run metadata | A live `gh` query recorded in [`../docs/TEST_RESULTS.md` §145.18](../docs/TEST_RESULTS.md) reported dispatches `48192866680` and `48192866549` as completed/success at older committed SHA `0214fcee5f3bd67337c85a1ffe497e520316398f`; the PR-triggered runs at that SHA were `action_required`. These do not validate this patch. The prior audit's annotations were not revalidated from job logs, and no historical artifact archive was inspected or executable bytes re-hashed. The sandbox-clock/session-date discrepancy is preserved in the same section. |
| Windows test-build artifact | The workflow publishes `pc5-windows-test-build` only after its Windows build, tests, headless self-check, and the bounded WinUI window-initialization smoke pass. The smoke exercises `MainWindow.InitializeComponent()` and a queued close, but cannot prove a visible or interactive window. For a test, select the artifact from the run whose provenance has the exact source SHA, independently hash `PC5.exe` against both provenance and `SHA256SUMS.txt`, and stop if the exact run's artifact is absent or mismatched. Artifact evidence does not replace interactive desktop acceptance. |
| Interactive Windows 11 desktop acceptance | **Not demonstrated.** No navigable window, button interaction, restart, screenshot, or human-observed shutdown has been recorded. The hosted self-check is not a substitute. |
| Anything PS5 executes | **No genuine Sony software execution is demonstrated.** `Pc5TestBackend` is named "PC5 test backend (not PS5)" and runs a PC5-authored workload. Prior metadata attributes an Alpine `6.6.134-0-virt` generic Linux guest under QEMU to an older Windows run; it is not Sony firmware or PS5 OS execution. `EmulatedGuestBackend` refuses PS5 system-software input with a pointer to `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md` §6. |

The build, test and direct-launch procedure for interactive Windows validation lives in
[`../docs/engineering/WINDOWS_VALIDATION.md`](../docs/engineering/WINDOWS_VALIDATION.md).
Packaging and signing are separate M29 work and are not produced by this M23 project.
The evidence ladder this tree is graded against (`E0`…`E6`) is
[`../docs/research/VIRTUALIZATION_BACKENDS.md`](../docs/research/VIRTUALIZATION_BACKENDS.md) and the
milestone graph. A Windows job supports only the exact source SHA it tested: the pre-push API snapshot above
reports runs for the committed base `0214fcee…`, not this patch. A passing Windows build/test run for an
identified SHA can support `application-builds (E1)`—the ceiling `BuildInfo.BuildEvidenceCeiling` repeats in the
binary, and still the highest level any claim in this directory may use. Even a passing headless run does not
establish a navigable window or interactive M23 acceptance. A backend's *declared ceiling* and its *earned level* are deliberately
different numbers: `Pc5TestBackend` declares `GenericGuest` as the limit `M24` requires and earns `ApplicationBuilds`
for a running workload, and `StartupSelfCheck` prints `ceiling-is-a-limit-not-a-claim` so the app certifies the
difference rather than the collapse of it.

## Rules for anyone adding to this tree

1. `PC5.Core` stays `net8.0` with **zero** package references, so its tests run anywhere.
2. A new execution backend declares its own `MaximumEvidenceLevel` before it can be selected.
3. No string in this directory may say PS5 software ran, boots, or is supported.
4. The window renders what the core computed; it computes nothing itself.
