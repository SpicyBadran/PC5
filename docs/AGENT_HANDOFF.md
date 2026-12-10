# Agent handoff — 2026-11-16 UTC

For the next agent. This page records the current checkout and unfinished evidence path; it is not a milestone acceptance record.

## Objective

Genuine original Sony PlayStation 5 operating-system execution inside `PC5.exe` on Windows 11 remains the product objective ([`PRODUCT_VISION.md`](PRODUCT_VISION.md), [`../AGENTS.md`](../AGENTS.md)). Do not substitute a mock shell or generic guest, and do not claim Windows desktop acceptance or Sony OS execution without the corresponding evidence.

## Current checkout and GitHub snapshot

| Item | Observation |
|---|---|
| Working branch | `arena/5e36f38b-pc5` (continue on this branch; do not rename or switch) |
| Local `HEAD` | `ccf5af293a925e1348f7c2f675b701f17eee9f40` |
| `origin/main` | `ccf5af293a925e1348f7c2f675b701f17eee9f40` |
| Remote session branch | `origin/arena/5e36f38b-pc5` at `bc7745a0013502d6f4eb2e701d397fad3622c5a5` when queried |
| PR state | Arena branch metadata says `pr_open`; the latest `gh pr list --state all --head arena/5e36f38b-pc5` returned PR #55 as `MERGED`, merge SHA `147158746171b20e5c8714e514b0c12cbf5aa314`, and no open PR. The API-reported `mergedAt` is `2026-12-09`, later than the trusted session date; retain it as metadata, not as a date inference, and re-query before any PR action. |
| Working tree | 30 tracked files modified, 4 untracked files, none staged. Campaign 40 is reviewing and extending retained Campaign 38/39 work. Preserve the complete dirty patch and the pre-work snapshot; do not reset, clean, or stash over it. |
| Recovery snapshot | `.agent-state/campaign40-prework-backup/`; all 11 recorded checksums passed in this continuation. |

The Arena branch note says `pr_open`; fresh GitHub queries instead report PR #55 `MERGED` and no open PR for this head. Its merge metadata is dated after the trusted session date, so it is retained as returned API metadata, not used to revise the date. No commit, push, merge, close, reopen, or new-PR operation was performed. Resolve the PR-state conflict before publishing or creating a follow-up PR.

## Work under review

- `tools/windows/PC5-Windows-Acceptance.ps1` — exact-run acceptance harness. It bounds recursive artifact inspection and file sizes, rejects reparse points, unsafe manifest paths, case-insensitive duplicates in the manifest or file tree, and non-object provenance roots; validates SHA/run/attempt provenance; accepts integral JSON size values without assuming Windows PowerShell materializes them as one specific CLR integer type; verifies exact file-set coverage; and re-verifies immediately before app launches. `-VerifyOnly` is read-only. The interactive route uses disposable homes, records human screen observations separately from measured process/file facts, retains evidence, and never marks M23 accepted.
- `tests/windows/Test-PC5-Windows-Acceptance.ps1` and `.github/workflows/windows-app.yml` — synthetic verifier refusal/read-only regression suite, wired to test the staged copy before artifact upload. The synthetic `PC5.exe` is never executed. Unsafe-path fixtures use dummy digests and an in-bundle containment check so fixture construction does not read paths outside its temporary bundle. The test helper avoids `Path.GetRelativePath`, which is absent from Windows PowerShell 5.1's .NET Framework; both scripts are ASCII-only for that parser/runtime. Neither the PowerShell suite nor Windows PowerShell 5.1 parser has run in this sandbox.
- `app/src/PC5.Core/Diagnostics/HostCpuInventory.cs` — bounded x86/x64 host CPUID inventory, gated by `X86Base.IsSupported` and advertised maximum leaves. The separate `host-cpuid-identification` finding is host-only; `cpu-features` remains unknown for genuine guest requirements, and `host-instruction-sets` remains a separate JIT-enabled ISA report. A separate record selects a generic QEMU model; no Sony CPU requirements or compatibility filter is added.
- `app/tests/PC5.Core.Tests/HostCpuInventoryTests.cs`, `app/src/PC5.App/Diagnostics/StartupSelfCheck.cs`, and `app/tests/PC5.Core.Tests/SettingsAndLogTests.cs` — synthetic leaf-bound/decoding tests plus runtime-report/self-check guards. C# compilation and xUnit tests are still pending.
- `tools/boot_dependencies.py`, `docs/architecture/PS5_BOOT_DEPENDENCIES.json`, and `docs/architecture/PS5_BOOT_DEPENDENCIES.md` — CPU row now describes bounded host CPUID and JIT measurements while preserving the unknown guest requirements; generated outputs are current. The generator's docstring defines `generated` as the as-of date for the map's claims; its explicit value is set to the trusted session date, `2026-11-16`.
- Other affected docs include `docs/AGENT_HANDOFF.md`, `docs/CHANGELOG.md`, `docs/ROADMAP.md`, `docs/TEST_RESULTS.md`, `docs/engineering/WINDOWS_VALIDATION.md`, `docs/architecture/HOST_PS5_SUBSYSTEM_MAP.md`, and `docs/evidence/2026-11-29-app-launch/README.md` (which now distinguishes the historical five-case count from the later six-case inventory).

## Validation completed on the current dirty tree

- `make check`: **1,966 tests, 142 skipped, zero failures**, followed by all configured gates passing: kernel unit **165/165**, PSM registry **38 claims / 4 sources**, PSM audit **64 operations / 10 interfaces**, PSM conformance **261/261**, docs **110 Markdown files / 50 make targets**, **263** commit references across 11 documents, presentation and brand checks. Existing Python resource/compiler warnings were non-fatal.
- Focused reruns: `test_pc5_app_structure.py` **166 passed**; `tests.test_real_guest_evidence` **61 passed**; `tests.test_guest_image` **24 passed**.
- The original no-PID assertion expected 5 trailing backend-log lines. Adding the profile event `[exec.018]` leaves 6; the expected count was corrected to 6, and the individual case plus the 61-test module passed. A further review caught that one valid CPUID report plus a malformed tagged report could evade the valid-line counter; the parser now counts tagged lines separately, with malformed-only and valid-plus-malformed regressions.
- `python3 tools/boot_dependencies.py --check`: `boot-map: current`; changed Python files compile; `git diff --check` is clean.
- The PowerShell workflow change has not run on Windows. The most recent successful GitHub Windows/build runs are for older SHAs whose workflow does not stage or verify this harness; no current-worktree run or package exists. One old-artifact download returned EOF from GitHub's blob host; no package contents, executable size, hash, or provenance were inspected.

## Unavailable validation and acceptance boundary

This sandbox has no `dotnet`, `csc`, `msbuild`, `pwsh`, Windows PowerShell, or `qemu-system-x86_64`. The C# host-inventory implementation and xUnit tests have not compiled or run; the new Windows PowerShell acceptance regression suite and packaged script parser have not run. Existing GitHub run metadata refers to older source SHAs and does not validate this dirty tree. `PS5UPDATE.PUP` remains a verified **135-byte Git LFS pointer only**, not firmware payload bytes. `M11` remains `not_started`; M23 and M24 remain `in_progress`; genuine Sony PS5 OS execution remains **not demonstrated**.

## Next steps

1. Preserve the current branch and all uncommitted work. The local tests are green, but perform one final `git status`, full diff review, and `git diff --check` before any publication.
2. Resolve the live PR-state conflict first: the session note says `pr_open`, while GitHub reports #55 merged and no open PR. Do not push, create a follow-up PR, or alter PR state until the intended review path is clear.
3. After publishing an authorized commit on the current branch, obtain a fresh exact-SHA Windows run. It must parse the packaged harness, pass its synthetic regression suite, verify the actual staged bundle before upload, and tie evidence to source SHA/run ID/attempt. Independently inspect only that run's uploaded artifact; the earlier download failure left all package contents and executable hashes unknown.
4. Run the C# build/xUnit suite on a .NET 8 runner. For M23, use [`engineering/WINDOWS_VALIDATION.md`](engineering/WINDOWS_VALIDATION.md) on the user's Windows 11 PC without source compilation or a development SDK, then have a reviewer inspect retained screen, process, log, and settings evidence against all seven criteria. The harness never accepts M23. Do not advance M24 or claim Sony OS execution from host CPUID or generic-guest results.
