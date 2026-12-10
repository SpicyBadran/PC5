# Validating PC5 on Windows 11 — the procedure CI cannot replace

| | |
|---|---|
| Status | **interactive Windows desktop acceptance remains unexecuted.** The available Linux environment has no Windows desktop and no .NET SDK; hosted builds and headless self-checks cannot show, focus, or drive the WinUI window. This document and the packaged PowerShell harness define the evidence a person on Windows must collect |
| Proves | evidence level **E1** (the application builds), **E1+** for verified startup/diagnostics observations; interactive acceptance is reported separately and is not a new evidence-ladder level |
| Does not prove | that a guest operating system runs, and above all that PlayStation 5 system software runs. Nothing in this procedure can produce E5 or E6 |
| Related | [`../../app/README.md`](../../app/README.md), [`../research/VIRTUALIZATION_BACKENDS.md`](../research/VIRTUALIZATION_BACKENDS.md), [`../PROGRESS.md`](../PROGRESS.md) |

**Non-developer route:** use §1b and §1c with the exact-run `pc5-windows-test-build` artifact. Its packaged `PC5-Windows-Acceptance.ps1` uses Windows PowerShell already on Windows 11; no SDK, Git, compiler, or administrator rights are needed. §§2–3 are only for maintainers building from source; §§4–6 remain the manual fallback and reviewer checklist.

## 1. Prerequisites on the host

- **The hosted test build carries the .NET and Windows App SDK runtimes, but a clean-host launch still has to be observed.**
  `PC5.App` builds unpackaged (`WindowsPackageType=None`, so `M23` ships `PC5.exe` with no manifest
  and no signature), with `.NET` self-contained deployment (`SelfContained=true`) and
  `WindowsAppSDKSelfContained=true`. The latter followed run `46265659235`, where a host without the
  Windows App Runtime raised a modal install prompt before `Main`. The `pc5-windows-test-build`
  artifact is the complete published folder, not a lone executable. A green hosted self-check is
  *evidence about the runner's ability to initialize*, not proof that a person's Windows 11 machine
  can launch it or that every system prerequisite is present. §1b closes that deployment gap. If a
  clean-host launch fails, record the exact dependency/error and fix the build; do not relax the test.

| Item | Requirement | How to check |
|---|---|---|
| Windows edition | Windows 11 x64 (the target host). Windows 10 21H2+ may build it; it is not the stated target | `winver` |
| .NET SDK | Only for maintainers building/testing from source in §2; **not required to extract or launch `pc5-windows-test-build`**. The artifact is published self-contained for `win-x64`. Source builds need a feature band the Windows App SDK accepts: 8.0.109, 8.0.305 or 8.0.402 or later, per its own `Microsoft.WindowsAppSDK.targets` message. `app/global.json` floors at `8.0.100` with `rollForward: latestMinor` so the selection can reach that band | `dotnet --version` (source-build path only) |
| Visual C++ runtime | Windows App SDK native components may require the Microsoft Visual C++ runtime, which is an OS-level prerequisite and is not a PC5 package dependency | If launch names a missing VCRuntime DLL, record the exact message and install the official Microsoft x64 redistributable only after verifying the artifact; do not treat that as an app pass |
| Developer mode / signing | **not needed by `M23`**: the workflow builds unpackaged, so there is no package to install. It returns with `M29`, whose manifest and certificate are deliberately absent from this repository | Settings → System → For developers |
| Virtualisation (only for later milestones) | not needed for E1 | `Get-ComputerInfo -Property HyperV*` in an elevated PowerShell |

The hosted M23 test build requires no .NET SDK or MSIX registration. It is configured with
`WindowsPackageType=None`; there is no `AppxManifest.xml` or `.msix` to install. Extract the
`pc5-windows-test-build` artifact and launch its `PC5.exe` directly while keeping the rest of the
published runtime folder beside it. MSIX/package registration and signing belong to M29, not this
validation.


## 1b. The clean-host check: does `PC5.exe` need a runtime it does not have?

One machine, thirty minutes, no developer toolchain on it. This is the only test in the project that
answers a *deployment* question, because CI has no desktop and no second machine.

**Download and extract the exact build (no SDK or Git required).** In a browser, open the repository's
GitHub **Actions** tab, choose the successful **windows app** run for the full commit SHA you were told
to test, and confirm that SHA on the run page before downloading anything. Under **Artifacts**, download
`pc5-windows-test-build`. If that artifact is absent, expired, or belongs to a different SHA, stop:
do not use a nearby run or a file from an earlier checkout. Keep the downloaded ZIP unchanged and
extract it with File Explorer's **Extract All…** into a new, empty folder. The artifact is the full
self-contained publish directory; keep all files and subdirectories together. It contains `PC5.exe`,
`README.txt`, `provenance.json` and `SHA256SUMS.txt`. Do not copy only the executable or flatten the
runtime files. Locate `PC5.exe` and verify the executable against the recorded provenance and checksum
manifest in PowerShell:

```powershell
$extract = Join-Path $env:USERPROFILE 'Downloads\PC5-artifact-extracted'
$executables = @(Get-ChildItem -LiteralPath $extract -Filter 'PC5.exe' -File -Recurse)
if ($executables.Count -ne 1) { throw "Expected one PC5.exe in the extracted artifact; found $($executables.Count)" }
$exe = $executables[0]
$buildDir = $exe.DirectoryName
$provenance = Get-Content -LiteralPath (Join-Path $buildDir 'provenance.json') -Raw | ConvertFrom-Json
$actualHash = (Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256).Hash
$expectedHash = [string]$provenance.executable.sha256
if ($actualHash -ne $expectedHash) { throw "PC5.exe hash mismatch: expected $expectedHash, measured $actualHash" }
$sumLine = Get-Content -LiteralPath (Join-Path $buildDir 'SHA256SUMS.txt') |
    Where-Object { $_ -match '  PC5\.exe$' } | Select-Object -First 1
if (-not $sumLine) { throw 'SHA256SUMS.txt has no PC5.exe entry' }
$sumHash = ($sumLine -split '  ', 2)[0]
if ($actualHash -ne $sumHash) { throw "SHA256SUMS.txt mismatch: expected $sumHash, measured $actualHash" }
$provenance | Select-Object sourceCommitSha, workflowRunId, workflowRunAttempt,
    windowsProductName, windowsVersion, windowsBuildNumber, dotnetSdkVersion,
    visualStudioMsbuildPath, visualStudioMsbuildVersion | Format-List
$exe.FullName
Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256
```

Compare the full source SHA, `workflowRunId`, and `workflowRunAttempt` in `provenance.json` with
the exact successful workflow run you selected. Compare all 40 hexadecimal SHA digits and both run
fields—never only a short hash prefix or file size. Record the
ZIP's SHA-256 too if preserving the exact downloaded archive. Any mismatch means stop and report it;
do not launch the file or relabel it as the run's build. The workflow annotation and JSON manifest
are provenance, not substitutes for independently hashing the extracted executable.

**Campaign 37 provenance note.** Historical sections §145.14–§145.18 preserve earlier audit data and its
date discrepancy. Their GitHub timestamps postdate the audit entry that recorded them; this chronology is
preserved rather than reconciled. The older run hashes and test counts remain unverified prior-audit metadata; do not treat them as current. The earlier live snapshot recorded PR #55 merged at
`147158746171b20e5c8714e514b0c12cbf5aa314` and `main` at
`c8f3fcd8c4640ac2b595979094b2eeae91ce5e8e`; a later fresh fetch advanced `main` to
`ccf5af293a925e1348f7c2f675b701f17eee9f40`. Windows-app run `48421126389` completed successfully at the
merge SHA and uploaded `pc5-windows-test-build` (artifact `16343337399`, 65,177,524 bytes). Its jobs
covered build/tests, headless startup, and a generic guest lifecycle; none showed a Windows desktop or
genuine Sony PS5 OS execution. One bounded download attempt of that exact-main ZIP failed with `EOF`
after redirect to `productionresultssa5.blob.core.windows.net`; the archive was not inspected and its
executable digest was not independently measured. It predates the new acceptance harness. Build workflow
run `48421126398` also completed successfully at that merge SHA; its filed record reports 1,977 host tests
with 3 skipped and successful generic-guest/OVMF jobs, not desktop acceptance. Neither run validated the
uncommitted Campaign 37 harness. For a new candidate, use only the artifact attached to the successful
Windows-app run for its exact source SHA; if retrieval fails, report the blocker rather than substituting
an older run or local build. The live API snapshot and timestamp provenance are recorded in
`docs/TEST_RESULTS.md` §145.19.

**What the headless self-check must print, and what it must not.** Run `PC5.exe --selfcheck
--diagnostics` first, and read three lines before the summary: `ceiling-declared-before-use`,
`probe-ceiling-is-honest` and `ceiling-is-a-limit-not-a-claim`. They are the ones EXP-BF changed, and they
check two different things on purpose — the shipped backend *declares* `generic-guest` as its ceiling (the
limit `M24` asks for) while the level it has *earned* stays `application-builds`, so a passing run says the
app knows the difference between the highest level it may never exceed and the level it may print. A box that
reports both lines as passing with `level=generic-guest` in the status is the inflation back again, whatever
the summary says; `ok=true` alone does not exclude it, which is why the detail is what you are reading.

**What to prepare.** A Windows 11 x64 host (or a fresh disposable VM of it) and the `pc5-windows-test-build`
artifact from one specific workflow run. Its folder contains the self-contained .NET and Windows App SDK
output, `README.txt`, `provenance.json`, `SHA256SUMS.txt`, and—on a run built from a revision that includes
it—`PC5-Windows-Acceptance.ps1`. Do not separate `PC5.exe` from the folder. It is an unpackaged
direct-launch test build, not an MSIX. Keep the run id, exact source SHA, runner/toolchain versions, archive
digest, and independently measured executable SHA-256 together; annotations do not replace local hashing.
An existing Windows App Runtime package does not block the ordinary GUI smoke test. It only means this host
cannot answer the separate clean-host deployment question. Do **not** uninstall runtimes or alter a personal
machine to make a test appear clean; record the host as non-clean/unknown and use a fresh disposable VM for
that question. `Get-AppxPackage` is only a current-user observation, not proof that a machine has never had
a runtime installed.

**The three deployment models, and how to tell them apart on the machine itself.**

| Model | What the host must already have | How to see it | Which PC5 this is |
|---|---|---|---|
| self-contained, unpackaged | .NET and Windows App SDK files travel with the output; the Visual C++ runtime may still be an OS prerequisite (§1) | inspect `provenance.json` and `SHA256SUMS.txt`, then hash the exact `PC5.exe` from the selected run (no fixed byte-size baseline) | project declares `SelfContained=true` and `WindowsAppSDKSelfContained=true`; clean-host launch remains unobserved until §1b passes |
| framework-dependent, unpackaged | the Windows App Runtime, machine-wide | the same `Get-ChildItem` finds nothing, and launching without the runtime shows the install prompt | the build before the fix; it is what run `46265659235` proved fails silently on a clean host |
| packaged (`M29`) | the `.msix`/`.pfx` route, or a dependency framework the manifest names | `Get-AppxPackage *WindowsAppRuntime*` returns a package; `PC5.exe` is inside `WindowsApps` | not built yet; `M29` is untouched by this row |

**The procedure, in order.**

1. `winver` and `systeminfo | findstr /B /C:"OS Name" /C:"OS Version"` — record the exact build.
2. Record `Get-AppxPackage -Name *WindowsAppRuntime*` output as a current-user observation. If it prints a
   package, this is not a clean-host deployment run; do not uninstall it. Continue the ordinary GUI acceptance
   if appropriate, and use a fresh disposable Windows 11 VM for the clean-host question. Empty output alone
   does not prove that the machine has never had a framework package installed.
3. From the directory containing `PC5.exe`, record the number of runtime files and the executable
   digest with `Get-ChildItem -LiteralPath . -Recurse -File | Measure-Object` and
   `(Get-FileHash -LiteralPath .\PC5.exe -Algorithm SHA256).Hash`. Confirm the full hash against
   `provenance.json` and `SHA256SUMS.txt`. `$PSScriptRoot` is not defined for commands typed into an
   interactive shell; `$PWD` is. A digest mismatch means stop: you are testing different bytes.
4. Launch it the way a person does — double-click, or `Start-Process .\PC5.exe`. Record the PID:
   `(Get-Process PC5 -ErrorAction SilentlyContinue).Id`.
5. **The window is the verdict.** It must appear, take focus, paint the app's own content, accept a
   click on a control, and survive being dragged and resized. Screenshot it; keep the raw
   `%PC5_HOME%\logs\pc5.log` (or the default `%LOCALAPPDATA%\PC5\logs` if `PC5_HOME` is unset) and
   the screenshot from the same minute. A log line `pc5.selfcheck.result ok` with no window is the
   headless result CI already has — it is not this row's answer.
6. Close it. Allow up to 35 seconds for the exact PID returned by `Start-Process`: the window-close
   handler permits a bounded guest stop of up to 30 seconds. A process that remains after the bound is
   a shutdown defect; record it and do not force-kill it before preserving evidence.
7. Repeat the launch five times, and once after a reboot. Record each PID and each `pc5.log` size. A
   first-run-only failure that disappears on the second launch is still a failure.
8. Then run the headless path with a separate disposable home — `$env:PC5_HOME = Join-Path $env:TEMP ("PC5-M23-diagnostics-" + [guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $env:PC5_HOME | Out-Null; .\PC5.exe --diagnostics` — the switch `StartupSelfCheck.Argument` actually reads, and the one the workflow passes. Both halves are then filed together: the window a person saw, and the marker line
   `pc5.selfcheck.result ok` in `%PC5_HOME%\logs\pc5.log`.

**What each outcome means.** A window on a fresh, disposable Windows 11 image whose image provenance
and runtime-package state are documented supports a self-contained unpackaged launch on that measured
image. An empty current-user `Get-AppxPackage` result alone is not proof of a clean host. `M23`'s
interactive criteria still require the saved screen, hash, process and settings evidence; MSIX remains
`M29`'s separate work. No window but a
dialog asking to install a runtime: the published output did not satisfy its self-contained deployment
claim — inspect both `SelfContained` and `WindowsAppSDKSelfContained` in
`app/src/PC5.App/PC5.App.csproj`, the published folder and the exact dialog, then fix and rebuild. No
window and no dialog: that is the interesting failure, and the apphost has already been ruled out as a
witness: the apphost's own `--diag` redirection yields nothing on this build, and mini-dump capture was
tried and abandoned. What the box can say instead: `Get-WinEvent -LogName Application -MaxEvents 40` filtered on
`Application Error` and `.NET Runtime`, the last lines of `pc5.log` if it exists at all, and whether
`%LOCALAPPDATA%\CrashDumps` gained a file. Record all three even when they are empty — an empty
capture is a measurement, which is a lesson this project has already paid for.

**What this must never become.** Not a screenshot of a mock shell, not a headless type-resolution
success relabelled as a window, not a "PC5 opened" that means a console printed text. The row moves
from *unknown* only when a person has clicked the thing, and the evidence is the screenshot, the log,
the PID list and the host's `winver`, all four.

## 1c. One-command non-developer acceptance harness

The workflow packages `PC5-Windows-Acceptance.ps1` beside `PC5.exe` and includes it in
`SHA256SUMS.txt`; the Windows job uses Windows PowerShell 5.1's parser and runs the packaged script's
`-VerifyOnly` mode against the staged bundle before upload. Use an artifact only if that file is present,
its hash is listed, and `sourceCommitSha`, `workflowRunId` and `workflowRunAttempt` in
`provenance.json` match the exact successful run you selected. An older artifact
without the harness is not upgraded by this documentation: use the manual fallback below or wait
for the exact-SHA artifact that contains it.

Open ordinary, non-elevated Windows PowerShell in the extracted artifact folder. Compare `sourceCommitSha`, `workflowRunId`, and `workflowRunAttempt` in `provenance.json` with the
selected Actions run before trusting the local manifest. Verify the harness itself before running it:

```powershell
$line = Get-Content -LiteralPath .\SHA256SUMS.txt |
    Where-Object { $_ -match '  PC5-Windows-Acceptance\.ps1$' } | Select-Object -First 1
if (-not $line) { throw 'The selected artifact has no acceptance-harness checksum; stop.' }
$expectedHarnessHash = ($line -split '  ', 2)[0]
$actualHarnessHash = (Get-FileHash -LiteralPath .\PC5-Windows-Acceptance.ps1 -Algorithm SHA256).Hash
if ($actualHarnessHash -ne $expectedHarnessHash) { throw 'Acceptance-harness hash mismatch; stop.' }
# Enter these three values from the selected successful Actions run, not from provenance.json alone.
$expectedCommit = Read-Host 'Paste full sourceCommitSha from selected Actions run'
$expectedRunId = Read-Host 'Paste workflowRunId from selected Actions run'
$expectedRunAttempt = [int](Read-Host 'Paste workflowRunAttempt from selected Actions run')
.\PC5-Windows-Acceptance.ps1 -ExpectedCommit $expectedCommit `
    -ExpectedRunId $expectedRunId -ExpectedRunAttempt $expectedRunAttempt -VerifyOnly
```

After that read-only verification succeeds, run the same command without `-VerifyOnly`. The script
checks every runtime/support file against `SHA256SUMS.txt` and `PC5.exe` against both the manifest
and provenance. It then makes a unique evidence directory under `Desktop\PC5-Acceptance`, creates
fresh `PC5_HOME` and corrupt-test homes inside it, and runs the visible GUI twice (first-run and
settings restart), a bounded headless corrupt-settings/quarantine test with a collision sentinel,
and a normal GUI launch after quarantine. It asks the human to record `yes`, `no`, or `unknown`
for the visible content and controls; capture a screenshot showing only PC5 into the printed
session folder. The JSON records distinguish measured file/process facts from those human
observations.

The verifier bounds the recursive file inventory, total bytes, manifest and metadata sizes, and
manifest-path length. It rejects reparse points, manifest paths that use alternate-data-stream syntax,
reserved Windows device names, duplicate paths and any ordinary file not covered by the manifest; it
repeats verification before launches. It does not enumerate arbitrary NTFS streams such as the
browser's `Zone.Identifier` mark-of-the-web stream. These SHA-256 checks detect inconsistency with the selected bundle, not publisher
authenticity: the artifact is unsigned. The Windows workflow also runs a synthetic regression suite
against the staged harness before upload. Its fixture executable is never run. Until an exact-SHA
Windows run has executed the Windows PowerShell parser and regression suite, local Python source
checks are not PowerShell validation.

No SDK, Git, compiler, administrator rights, installer, runtime install/uninstall, or machine-wide
execution-policy change is part of this procedure. The harness uses no `PC5_HOME` from a real user
profile, does not delete its output, and does not kill a process that exceeds the 35-second GUI
shutdown bound. It restores the caller's process-scoped `PC5_HOME` after its launch/observation
sequence; child processes inherit the disposable value at startup, and a process that exceeds its
wait bound may remain running. All generated files and logs are retained for review. If Windows blocks the downloaded script,
first verify its checksum, source SHA, run ID and attempt; then, if allowed by local policy, unblock only that file
with `Unblock-File -LiteralPath .\PC5-Windows-Acceptance.ps1`. Do not use `Bypass`, lower a
machine-wide policy, or circumvent organization controls; if it remains blocked, stop and use the
manual procedure.

The harness reports `m23Disposition = not accepted` on every run. It cannot see pixels or operate
the mouse, so screen observations are self-reports until a reviewer inspects the supplied screenshots,
logs, process records and all seven roadmap criteria. A successful harness run is not M23 acceptance,
not a new evidence-ladder level, and not guest execution. Genuine Sony PS5 operating-system execution
remains **not demonstrated**.

## 2. Build and test

Use the same toolchain split as the repository's `windows app` workflow: the portable core and its
xUnit suite use the selected .NET SDK; `PC5.App` is built with Visual Studio MSBuild so the Windows
App SDK's PRI task resolves from the Visual Studio toolset. Do not substitute `dotnet build` for the
app project: on the supported Windows workflow it resolves `MSBuildExtensionsPath` to the SDK tree,
which does not contain the required `AppxPackage` PRI toolset.

```powershell
function Invoke-Checked {
    param([Parameter(Mandatory)][string]$FilePath,
          [Parameter(Mandatory)][string[]]$ArgumentList)
    & $FilePath @ArgumentList
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) { throw "$FilePath $ArgumentList failed with exit $exitCode" }
}

Set-Location app
Invoke-Checked -FilePath dotnet -ArgumentList @('--version')
Invoke-Checked -FilePath dotnet -ArgumentList @('restore', 'src/PC5.Core/PC5.Core.csproj')
Invoke-Checked -FilePath dotnet -ArgumentList @('restore', 'tests/PC5.Core.Tests/PC5.Core.Tests.csproj')
Invoke-Checked -FilePath dotnet -ArgumentList @('build', 'src/PC5.Core/PC5.Core.csproj', '-c', 'Release', '--no-restore')
Invoke-Checked -FilePath dotnet -ArgumentList @(
    'test', 'tests/PC5.Core.Tests/PC5.Core.Tests.csproj', '-c', 'Release', '--no-restore',
    '--logger', 'trx;LogFileName=core.trx', '--results-directory', 'build/trx')
Invoke-Checked -FilePath dotnet -ArgumentList @('restore', 'src/PC5.App/PC5.App.csproj')

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere)) { throw "vswhere not found: $vswhere" }
$msbuildCandidates = @(& $vswhere -latest -requires Microsoft.Component.MSBuild `
    -find 'MSBuild\**\Bin\MSBuild.exe')
$vswhereExit = $LASTEXITCODE
if ($vswhereExit -ne 0) { throw "vswhere failed with exit $vswhereExit" }
$msbuild = $msbuildCandidates | Select-Object -First 1
if (-not $msbuild) { throw 'Visual Studio MSBuild with the Windows App SDK PRI toolset was not found' }
Invoke-Checked -FilePath $msbuild -ArgumentList @(
    'src\PC5.App\PC5.App.csproj', '/p:Configuration=Release', '/p:Platform=x64', '/v:minimal')
$repo = (Resolve-Path '..').Path
$publishDir = Join-Path $repo 'build\app-publish'
$publishDirWithSeparator = $publishDir.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
Invoke-Checked -FilePath $msbuild -ArgumentList @(
    'src\PC5.App\PC5.App.csproj', '/t:Publish', '/p:Configuration=Release', '/p:Platform=x64',
    '/p:RuntimeIdentifier=win-x64', '/p:SelfContained=true',
    ("/p:PublishDir=" + $publishDirWithSeparator), '/v:minimal')
```

Expected: the restore, core build, test, app build and publish commands all exit 0, and the TRX reports
`Passed` equal to the executed test count with zero failed/skipped tests. The `dotnet test` line
deliberately has **no `--no-build`**: the commands above build `PC5.Core` but not the test project,
and `--no-build` on an unbuilt test project fails with a harness error that looks like a test
failure — which is precisely how CI's run `46109851242` lost its unit-test step. If you want to
separate test compilation, add `dotnet build tests/PC5.Core.Tests/PC5.Core.Tests.csproj -c Release`
above the test command and then add `--no-build`; otherwise leave it as shown. Record the SDK
version printed by `dotnet --version`; `app/global.json` selects from the 8.0.4xx channel used by
the supported Windows workflow.

**The snippet starts at the repository root, enters `app/` for its `dotnet` and MSBuild commands, and leaves the shell in `app/` for §§3–5.** Print `dotnet --version` before believing any pin.
`global.json` binds to the invocation's working directory, not to the project file's folder: `dotnet build
app/src/PC5.App/…` from the repository root silently uses whatever SDK the machine defaults to. CI did exactly
that for five runs and met `MSB4062` in `MrtCore.PriGen.targets`, naming a `sdk\11.0.100` toolset path no pin
wrote (EXP-T); this procedure runs its build invocations from `app/`, while the workflow was the one that drifted.

**A vocabulary note for whoever edits these projects:** expect WPF words in a WinUI 3 codebase, and
look for them before the compiler has to. The first compile of `PC5.App` found the WPF-shaped assignment
`MainWindow = new MainWindow(...)`, which is meaningless in `Microsoft.UI.Xaml`: `Application` has no
`MainWindow` property, so the app keeps a reference to its window and activates it. The same run also
found a missing `using` for an extension-method namespace. `tests/test_pc5_app_structure.py` now checks
the source wiring lexically; that is a regression guard, not a replacement for compiling on Windows.

## 3. Build output (unpackaged)

Run after §2, from the `app/` directory. `PC5.App` targets x64, declares
`WindowsPackageType=None`, `.NET` `SelfContained=true`, and `WindowsAppSDKSelfContained=true`.
The publish output is a directly launched runtime folder, not an MSIX installation.

```powershell
$repo = (Resolve-Path '..').Path
$output = Join-Path $repo 'build\app-publish'
$exe = Join-Path $output 'PC5.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "PC5.exe not found at $exe" }
Get-ChildItem -LiteralPath $output -Recurse -File |
    Get-FileHash -Algorithm SHA256 | Format-Table Hash, Path -AutoSize
```

Expected: `PC5.exe` and the publish-time runtime files exist in `build/app-publish`. Keep the full
hash table and tie it to the source SHA and build command. The hosted artifact adds `README.txt`,
`provenance.json` and `SHA256SUMS.txt` around the published folder. There is no `AppxManifest.xml`
or `.msix` in this M23 project; packaging and registration remain M29 work.

## 4. Launch, and what the window must show

Use an ordinary, logged-in Windows desktop session so a person can see and interact with the
window. Do not run this through the workflow's `--diagnostics` path, a service, or a session with
no interactive desktop. Make one evidence directory per run and keep artifact provenance separate:
for a hosted build record the Actions run id/attempt, source SHA, artifact name and SHA-256 of the
extracted `PC5.exe` bytes; for a local build record the source SHA, exact build command,
`dotnet --version` and local executable SHA-256. Do not assign a hosted run id or annotation hash
to a locally built binary. The example below uses the `$exe` `FileInfo` selected and hash-checked in §1b. For a local build,
set `$exe = Get-Item -LiteralPath '..\build\app-publish\PC5.exe'` from `app/` and record the local
source/toolchain provenance separately. Set `PC5_HOME` in this same PowerShell session so the app
and its later restarts use the isolated validation directory.

```powershell
$evidenceParent = Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory)) 'PC5-M23-Evidence'
if (-not (Test-Path -LiteralPath $evidenceParent -PathType Container)) {
    New-Item -ItemType Directory -Path $evidenceParent | Out-Null
}
$evidence = Join-Path $evidenceParent ("run-" + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $evidence) { throw "Evidence directory already exists; choose a new run: $evidence" }
New-Item -ItemType Directory -Path $evidence | Out-Null
Start-Transcript -Path (Join-Path $evidence 'powershell-transcript.txt')
Get-ComputerInfo -Property WindowsProductName, WindowsVersion, OsBuildNumber |
    Format-List | Out-File (Join-Path $evidence 'windows-build.txt') -Encoding utf8
winver
# Capture the visible winver dialog to $evidence, then close it before launching PC5.
$env:PC5_HOME = Join-Path $env:TEMP ("PC5-M23-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $env:PC5_HOME | Out-Null
$exePath = $exe.FullName
Get-FileHash -LiteralPath $exePath -Algorithm SHA256 |
    Format-List | Out-File (Join-Path $evidence 'pc5-exe-sha256.txt') -Encoding utf8
if ($buildDir -and (Test-Path -LiteralPath (Join-Path $buildDir 'provenance.json'))) {
    Copy-Item -LiteralPath (Join-Path $buildDir 'provenance.json') -Destination $evidence
    Copy-Item -LiteralPath (Join-Path $buildDir 'README.txt') -Destination $evidence
    Copy-Item -LiteralPath (Join-Path $buildDir 'SHA256SUMS.txt') -Destination $evidence
}
$process = Start-Process -FilePath $exePath -WorkingDirectory (Split-Path $exePath) -PassThru
[pscustomobject]@{
    ProcessId = $process.Id
    ProcessName = $process.ProcessName
    StartedUtc = $process.StartTime.ToUniversalTime().ToString('o')
} | ConvertTo-Json | Set-Content (Join-Path $evidence ("process-start-" + $process.Id + '.json')) -Encoding utf8
```

The window must show, without you asking it for anything:

| Field | Required content |
|---|---|
| Title line | `PC5 <version> - evidence ceiling: ApplicationBuilds. genuine PlayStation 5 operating-system execution has not been demonstrated` |
| State | `NotInitialized` before you press anything |
| Firmware input | `Absent` (or `PointerOnly` if you point settings at the repository's pointer file) |
| Runtime readiness | populated only after **Probe runtime readiness**; the report includes host findings and the exact selected backend's own bounded probe, status/ceiling, and guest-record gate |

If the window opens and says anything stronger than that — any wording in which a PlayStation
is running, booted, or "supported" — that is a **defect to report**, not a success.

## 5. UI and diagnostics acceptance checks

The current application exposes one window and no page/tab navigation surface. Record that screen
inventory; do not mistake scrolling for navigation or invent additional screens. If the build presents
any menu, tab, or navigation control, visit each destination and return path, capture the resulting
screen, and record whether state is retained. If the M23 requirement expects screens or navigation
that this build does not provide, mark that criterion **not demonstrated**—a working single window does
not waive it.

Exercise every control that is present:

1. **Probe runtime readiness** → the pane shows the host findings (`yes|no|unknown` with
   `evidence`, `meaning`, and `does not` lines) plus the settings-selected backend id/name,
   target description, bounded probe result, the backend-declared and probe-reported ceilings,
   status-level and backend-identity checks, current engine state, image-record requirement/readability,
   and any blockers. `unknown` host findings
   must remain unknown. The preflight must state that it starts no guest and does not establish
   a boot; a successful QEMU version probe is not generic-guest evidence.
2. Matching text and JSON files are written under `$env:PC5_HOME\reports\runtime-readiness-*.txt`
   and `runtime-readiness-*.json`. Verify the pane text matches the `.txt` file and the JSON
   records `pc5.runtime-readiness/1`, blocker rows, and the same selected backend. Confirm it
   reports no aggregate completion percentage. For a QEMU selection, the image record may be
   readable while the kernel/initramfs bytes remain unchecked until initialization; the report
   must not call that a successful guest start.
3. `$env:PC5_HOME\logs\pc5.log` contains `app.001`, `ui.001`, and one line per state
   transition with its reason. Save both report files and the log with the screenshot.
4. **Start the selected operation.** The button label must change with the selected backend.
   With the default `test-backend`, expect `Start PC5 test workload (not a guest)`; when the
   settings select QEMU, expect `Start generic guest (not PS5)`. For the test workload, a
   `Running` state remains E1 and must say `the PC5 application exists; no guest has been started`;
   saying a generic guest ran under the test workload would be an overclaim. For QEMU, only the
   guest's own completion line can establish a generic boot; record a refusal or failure as such
   and do not substitute the workload. While a start attempt is in its selected-backend preflight or
   `Initializing`, Start and Probe must be disabled while Stop remains enabled; stopping during preflight
   must cancel before backend initialization or process creation. Start remains disabled through `Starting`,
   `Running`, `Paused`, and `Stopping`, and an already-`Stopping` lifecycle must not invite a second UI stop.
   Verify that history retains each accepted transition. Close the window during preflight, `Initializing`,
   and an active lifecycle to exercise the bounded close-time stop; a timeout's `may survive` log is not
   evidence of a successful stop.
5. **Stop and process lifetime.** The history shows the declared stop path ending at `Stopped`.
   Start a continuous screen recording immediately before launch (or take timestamped screenshots
   when the window first appears and after each interaction if recording is unavailable); capture
   the visible window and button interactions and save the media under `$evidence`. Exercise
   both the **Exit** button and title-bar close on separate launches. After each close, wait up to
   35 seconds for the exact process returned by `Start-Process` (the close handler allows up to 30 seconds
   for a guest stop), capture its exit code/time if it
   exited, and record a still-running result otherwise:

   ```powershell
   $exited = $process.WaitForExit(35000)
   $process.Refresh()
   $exitCode = $null
   $exitTime = $null
   if ($exited) {
       $exitCode = $process.ExitCode
       $exitTime = $process.ExitTime.ToUniversalTime().ToString('o')
   }
   [pscustomobject]@{
       ProcessId = $process.Id
       HasExited = [bool]$exited
       ExitCode = $exitCode
       ExitTimeUtc = $exitTime
   } | ConvertTo-Json | Set-Content (Join-Path $evidence ("process-exit-" + $process.Id + '.json')) -Encoding utf8
   Get-Process -Id $process.Id -ErrorAction SilentlyContinue
   ```

   The final command must print nothing for a clean shutdown. Do not force-kill a lingering
   process before recording it; a process that remains after its window closes is a shutdown
   defect to report.
6. **Write settings and restart.** Use the isolated `$env:PC5_HOME` set in §4. Click **Write
   settings**, verify `settings.json` is valid JSON, and record its SHA-256. Close the app and
   record the process result as in step 5; launch the same binary again with the same
   `$env:PC5_HOME`, then verify the settings file is still present and its SHA-256 is unchanged,
   and that the visible app starts without a settings parse warning. Copy the raw log and report
   into `$evidence` after each launch. This observes persistence across a restart. It does not
   simulate power loss; atomicity is a source property of the same-directory temporary-file/rename
   implementation, and the Windows test suite must also pass.
7. **Corrupt-file startup result.** Use a second, fresh `PC5_HOME` and write a known malformed
   file, saving its hash before launch:

   ```powershell
   $env:PC5_HOME = Join-Path $env:TEMP ("PC5-M23-corrupt-" + [guid]::NewGuid().ToString('N'))
   New-Item -ItemType Directory -Path $env:PC5_HOME | Out-Null
   $settingsPath = Join-Path $env:PC5_HOME 'settings.json'
   [System.IO.File]::WriteAllBytes($settingsPath, [System.Text.Encoding]::UTF8.GetBytes('{ this is not json'))
   $corruptHash = (Get-FileHash -LiteralPath $settingsPath -Algorithm SHA256).Hash
   $process = Start-Process -FilePath $exePath -WorkingDirectory (Split-Path $exePath) -PassThru
   ```

   The Windows quarantine adapter compares the current path's file id with the still-open parse
   handle, then renames that same handle to `settings.json.bad` (or the first available `.bad.N`
   sibling without overwriting an earlier file). If the path changed or is a reparse point, it
   fails closed and leaves the replacement untouched; record that as a quarantine failure. On the
   normal unchanged-path case it throws a configuration error, and `App.OnLaunched` logs and
   rethrows it before `window.Activate()`. Therefore the **first
   corrupt-settings launch is expected to fail**, not to open on defaults. Capture the desktop
   before launch and after process exit (or the window if one unexpectedly appears), the process
   lifetime/exit result, `cfg.002`/`app.003` log lines, and the
   quarantined file's SHA-256. Require that digest to equal `$corruptHash`; do not report quarantine
   alone as startup recovery or as an M23 pass.

   To exercise collision safety, use another fresh `PC5_HOME`, write a sentinel byte sequence to
   `settings.json.bad`, then write malformed `settings.json` and launch. Confirm the sentinel's
   hash is unchanged and the malformed bytes are in `settings.json.bad.1` (or the next free suffix);
   the first-launch failure expectation is unchanged. Never use a real user's settings directory.

   After a successful move, a **separate subsequent launch** with the same `PC5_HOME` has no
   `settings.json`, so the source path can load defaults. Test that second launch independently:
   a successful startup claim requires a real visible window, default settings evidenced in the UI
   or log, and an observed clean close. If no window appears or the process does not exit normally,
   record the failure; do not call the first launch recovered. The C# unit test of a subsequent
   `SettingsStore.Load()` is not a substitute for this Windows observation.
8. Point `FirmwarePath` in a separate isolated `settings.json` at the repository's `PS5UPDATE.PUP`
   and restart: the window should say `PointerOnly`, i.e. PC5 correctly recognizing the tracked
   135-byte LFS pointer as *not* a package. Read it only; do not replace, download, or modify it.

## 6. Failure reporting

Attach a run-specific evidence folder containing the source/artifact provenance, executable SHA-256,
`winver` screenshot and saved OS-build text, screen recording or timestamped screenshots, PowerShell
transcript, process start/exit observations (PID, UTC start/end, exit code or still-running result),
raw `PC5_HOME` logs and reports, settings hashes before/after restart, and the corrupt/quarantine
hashes including any pre-existing `.bad` sentinel. Include the exact command that failed, the TRX,
hash table and `dotnet --version` for a local build. Keep hosted run id/attempt/hash separate from
local build provenance. Then, and only then, describe what you saw; finish with `Stop-Transcript`.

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
restores, builds and tests the application/core, runs the headless `PC5.exe --diagnostics`
self-check, records the executable hash and derived test evidence, and uploads the build output.
It does **not** show or interact with the window, exercise buttons, perform a settings restart, or
prove a human-visible clean shutdown. Those checks need an authorized, logged-in Windows desktop
and are the unexecuted manual procedure in §§1b and 4–5.
