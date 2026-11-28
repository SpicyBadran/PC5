# Validating PC5 on Windows 11 — the procedure CI cannot replace

| | |
|---|---|
| Status | **not executed.** Not one command below has been run by the author of `app/`: the development environment is Linux with no .NET SDK (`command -v dotnet` → absent). This document exists so that the person with a Windows 11 machine can produce the evidence, and so nobody has to guess what "it works" was supposed to mean |
| Proves | evidence level **E1** (the application builds), **E1+** when the launch and diagnostics steps pass |
| Does not prove | that a guest operating system runs, and above all that PlayStation 5 system software runs. Nothing in this procedure can produce E5 or E6 |
| Related | [`../../app/README.md`](../../app/README.md), [`../research/VIRTUALIZATION_BACKENDS.md`](../research/VIRTUALIZATION_BACKENDS.md), [`../PROGRESS.md`](../PROGRESS.md) |

## 1. Prerequisites on the host

- **The Windows App SDK runtime must be installed**, because `PC5.App` builds *unpackaged*
  (`WindowsPackageType=None`, so `M23` ships `PC5.exe` without a manifest or a signature). A clean
  machine with no runtime will fail to activate `Microsoft.WindowsAppSDK` types at launch, and
  that is a host prerequisite rather than a defect — check it before filing one. The packaged
  route, which removes it, is `M29`'s.

| Item | Requirement | How to check |
|---|---|---|
| Windows edition | Windows 11 x64 (the target host). Windows 10 21H2+ may build it; it is not the stated target | `winver` |
| .NET SDK | a **feature band the Windows App SDK accepts**: 8.0.109, 8.0.305 or 8.0.402 or later, per its own `Microsoft.WindowsAppSDK.targets` message. `app/global.json` floors at `8.0.100` with `rollForward: latestMinor` so the selection can reach that band | `dotnet --version` |
| Visual C++ runtime | needed by the Windows App SDK runtime at run time | the unpackaged build declares nothing; `winget install Microsoft.VCRedist.2015+.x64` if launching fails to find a runtime |
| Developer mode / signing | **not needed by `M23`**: the workflow builds unpackaged, so there is no package to install. It returns with `M29`, whose manifest and certificate are deliberately absent from this repository | Settings → System → For developers |
| Virtualisation (only for later milestones) | not needed for E1 | `Get-ComputerInfo -Property HyperV*` in an elevated PowerShell |

Nothing here needs administrator rights for build and test. Installing an unsigned package
locally is the one step that changes system state, and `Add-AppxPackage -Register` (step 6)
avoids even that.

## 2. Build and test

```powershell
cd app
dotnet restore src/PC5.Core/PC5.Core.csproj
dotnet build   src/PC5.Core/PC5.Core.csproj -c Release
dotnet test    tests/PC5.Core.Tests/PC5.Core.Tests.csproj -c Release `
               --logger "trx;LogFileName=core.trx" --results-directory build/trx
dotnet build   src/PC5.App/PC5.App.csproj -c Release -p:Platform=x64
```

Expected: four exit codes of 0, and a TRX whose `Passed` count equals its test count. The `dotnet
test` line deliberately has **no `--no-build`**: the commands above build `PC5.Core` but not the test
project, and `--no-build` on an unbuilt test project fails with a harness error that looks like a
test failure — which is precisely how CI's run `46109851242` lost its unit-test step. If you want the
speed, add `dotnet build tests/PC5.Core.Tests/PC5.Core.Tests.csproj -c Release` above it and keep the flag.
Record the SDK version printed by `dotnet --version` — the version is pinned *from a
successful run*, not from assumption, so this line is where the pin comes from.

**Run these commands from inside `app/`, and print `dotnet --version` before believing any pin.**
`global.json` binds to the invocation's working directory, not to the project file's folder: `dotnet build
app/src/PC5.App/…` from the repository root silently uses whatever SDK the machine defaults to. CI did exactly
that for five runs and met `MSB4062` in `MrtCore.PriGen.targets`, naming a `sdk\11.0.100` toolset path no pin
wrote (EXP-T). This procedure was always run from `app/`; the workflow was the one that drifted.

**A vocabulary note for whoever edits these projects:** expect WPF words in a WinUI 3 codebase, and
look for them before the compiler has to. The first compile of `PC5.App` produced two errors that were
   first compile of `PC5.App` produced two errors that were one sentence: `MainWindow = new MainWindow(...)`
   reads as idiomatic WPF and is meaningless in `Microsoft.UI.Xaml`, where `Application` has no `MainWindow`
   property and the window must be held by the app. The third class of error the same run found is a missing
   `using` for an extension-method namespace — which `tests/test_pc5_app_structure.py` now checks lexically,
   so neither needs a Windows runner again.

## 3. Package

```powershell
dotnet publish src/PC5.App/PC5.App.csproj -c Release -o build/publish
Get-ChildItem build/publish -Include *.exe,*.msix,*.appx,*.pri -Recurse |
    Get-FileHash -Algorithm SHA256 | Format-Table Hash, Path -AutoSize
```

Expected: `build/publish/PC5.exe` exists. Keep the hash table — it is the artifact record,
and the CI job writes the same list to `build/app-publish/artifact-hashes.txt` so the two can
be compared.

## 4. Launch, and what the window must show

```powershell
Add-AppxPackage -Register build/publish/AppxManifest.xml   # or double-click the .msix
```

The window must show, without you asking it for anything:

| Field | Required content |
|---|---|
| Title line | `PC5 <version> - evidence ceiling: ApplicationBuilds. genuine PlayStation 5 operating-system execution has not been demonstrated` |
| State | `NotInitialized` before you press anything |
| Firmware input | `Absent` (or `PointerOnly` if you point settings at the repository's pointer file) |
| Host capabilities | populated only after **Detect host capabilities** |

If the window opens and says anything stronger than that — any wording in which a PlayStation
is running, booted, or "supported" — that is a **defect to report**, not a success.

## 5. Diagnostics checks

1. **Detect host capabilities** → the pane fills with `name: yes|no|unknown`, each with an
   `evidence`, `meaning` and `does not` line. `unknown` lines **must** remain; a machine
   reporting no unknowns at all means a probe fabricated an answer.
2. A report file is written under `%LOCALAPPDATA%\PC5\reports\host-capabilities-*.txt`;
   the same text the pane shows.
3. `logs\pc5.log` under `%LOCALAPPDATA%\PC5\` contains `app.001`, `ui.001`, and one line per
   state transition with its reason.
4. **Start test backend** → state `Running`, and the claim line must read
   `a generic guest ran under test-backend; this is not PS5 execution`.
5. **Stop** → state `Stopped`. Closing the window afterwards must leave no `PC5.exe` process
   (`Get-Process PC5 -ErrorAction SilentlyContinue` prints nothing).
6. Point `FirmwarePath` at the repository's `PS5UPDATE.PUP` and restart: the window should say
   `PointerOnly`, i.e. PC5 correctly recognising a 135-byte LFS pointer as *not* a package.

## 6. Failure reporting

Attach, in this order: the log file, the report file, the TRX, the hash table, `dotnet
--version`, and the exact command that failed. Then, and only then, describe what you saw.

If the failure is "the app built and the capability pane says `yes` to something PC5 then
cannot use", that is the most important class of defect this project can receive: an
over-claim in a diagnostics surface. File it as such.

## 6b. What the hosted runs have actually shown, and how to read them

Four things, each of them learned from a run rather than assumed:

1. **Restore is a verdict, not a formality.** `Restore the application` succeeded on
   `windows-latest`, which is what makes `Microsoft.WindowsAppSDK 1.6.2` a verified pin instead
   of a plausible guess. A build failure *after* a successful restore is therefore never a
   version-resolution problem, and it should not be triaged as one.
2. **`Tee-Object -FilePath` writes UTF-16.** Every step that pipes `dotnet` output into a log
   file for later reading does so through `Tee-Object`, and the reporter that turns those logs
   into CI annotations had to learn to decode them; a UTF-8 reader saw no `error` substring in a
   file that was full of them. If you follow §6 by hand on Windows and attach a log that an
   issue tracker renders as mojibake, re-export it as UTF-8 (`Get-Content x | Set-Content -Encoding utf8 x.txt`);
   nothing about the content changes and everything about whether it can be read does.
3. **The failure line is often shaped `project : error NU1102:`**, without the `(line,column)`
   pair a compiler diagnostic carries. `Select-String -Pattern 'error [A-Z]+[0-9]+' build/logs/*.log`
   is the shortest way to see the real cause of a Windows build failure in this repository, and
   `tools/ci_annotations.py` now accepts both shapes so the Checks tab carries them too.
4. **A step whose verdict comes after the reporter must capture the exit code first.** In
   PowerShell `$LASTEXITCODE` belongs to the last native command, so `python tools/ci_annotations.py`
   between `dotnet build` and `exit $LASTEXITCODE` silently converts a failed build into a green
   step. The workflow does `$status = $LASTEXITCODE` immediately, and `tests/test_ci_annotations.py`
   enforces that ordering per `run:` block, because §6's instructions are only as good as the
   evidence the pipeline files.
5. A Windows-only test failure in the **file log** is a sharing-mask question, not a flake. `PC5.Core`'s
   suite ran 49 green and 1 red on the runner while passing 50 of 50 on Linux, and the difference was
   `FileShare.Read` versus `FileShare.ReadWrite` in `FileLog` — Windows honours the mask, POSIX does not.
   If a case fails only on Windows, read its file-handle and encoding assumptions before suspecting the
   test. (Run `46153950435` found it; run `46154901478` showed 50 of 50 green after the fix; EXP-O, EXP-P.)
7. **A blank in an error is a missing *item*, not a missing patch level.** A Windows build that fails with
   `requires Microsoft.Windows.SDK.NET.Ref  or later` and no version has not been given a too-small number:
   the Windows App SDK's `WindowsAppSDKVerifyCsWinRtVersions` target composes that number from a resolved
   `Microsoft.Windows.SDK.NET.Ref` reference, and when there is nothing to read it prints its own requirement as
   empty. The consumer rule, from the 1.6 release notes, is `Microsoft.Windows.SDK.NET.Ref` `*.*.*.38` or later,
   set as `WindowsSdkPackageVersion`; for a `net8.0-windows10.0.19041.0` project that is
   `10.0.19041.38`, which `PC5.App` declares (EXP-R). A project copying this tree's TFM shape needs the same
   pairing, and `test_the_windows_sdk_reference_pack_is_paired_to_the_target_platform` is what keeps them
   together — read it before touching either number.
8. **`global.json` and the CI channel are two different knobs.** `setup-dotnet` decides what is installed and
   `rollForward` decides what MSBuild selects from what is installed. A feature-band floor (`latestFeature`
   on `8.0.100`) will sit in band 1 politely while a newer SDK is already on the machine, and a dependency
   that requires band 3 or 4 will say so in its targets file rather than in your release notes. If a Windows
   build fails with `requires Microsoft.Windows.SDK.NET.Ref`, check `dotnet --version` from step 4 of the job
   and `app/global.json` together — `tests/test_pc5_app_structure.py` reads both for exactly this reason.
6. **The jobs are deliberately independent, so a red `structure gates` run is not a Windows
   result.** `structure-gates` carries no `needs` and nothing depends on it; the Windows job depends
   only on `core-portable`. If you are reading a run where `PC5.exe builds and packages on Windows`
   says `skipped` and the core job says `success`, the `paths-filter` output is the explanation, not
   a build failure.

## 7. What CI does instead

The `windows app` workflow ([`../../.github/workflows/windows-app.yml`](../../.github/workflows/windows-app.yml))
runs steps 2–4 and uploads the artifacts; it files `app-windows-evidence.json` through
`tools/app_evidence.py`, which derives status from the TRX and refuses "passed" over zero
executed tests. Steps 4–6 need a desktop session and cannot be automated by that workflow,
which is why this page exists.
