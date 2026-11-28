# PC5.exe built on a Windows runner — the first time, and what that proves

**Milestone**: `M23` (the first runnable `PC5.exe`), with the Windows half of `M24`'s evidence loop.
**Commit under test**: `f24f471` on `arena/5e36f38b-pc5`, PR #55.
**Hosted runs**: `46179606230` (push) and `46179611205` (pull request) — both with **all thirteen steps
of `app-windows` success**, `core-portable` green at the same commit, and the Windows job now independent
of it (`needs: []`, so a red xunit case in the portable half can no longer make this half report
`skipped` — EXP-AA). The two runs at `9876f72`, `46161846423` and `46161850904`, are the first green build
of `PC5.exe` and are kept below as history.
**Runner**: `windows-latest`, `GitHub Actions 1000000495`, `MSBuild.exe` from
`C:\Program Files\Microsoft Visual Studio\18\Enterprise\MSBuild\Current\Bin\`.

Every number and sentence below was read out of the runs' **annotations**, which is the channel this
project uses because a runner's log *body* and its artifacts are served from a blob host the reviewing
sandbox cannot reach (`…/actions/artifacts/15270295453/zip` answers 302 to
`productionresultssa18.blob.core.windows.net`, where the TLS handshake fails). Re-derive any line with
the command quoted above it.

## What the run said

| Fact | Verbatim | Command |
|---|---|---|
| the executable exists, with a size and a hash prefix | `PC5.exe: 152064 bytes, sha256 0D5088735EFED696 under D:\a\PC5\PC5\app\src\PC5.App\bin\x64\Release\net8.0-windows10.0.19041.0\win-x64` | `gh api repos/SpicyBadran/PC5/check-runs/141085965852/annotations` |
| the same file at the previous commit, one core source away | `PC5.exe: 152064 bytes, sha256 93702DE9C9606B79 …` at `9876f72` | `gh api repos/SpicyBadran/PC5/check-runs/141030873401/annotations` |
| the suite, at its present size | `status passed (54 of 54 tests passed (0 skipped)), milestones M23, tests 54/54 passed, 0 failed` | `gh api repos/SpicyBadran/PC5/check-runs/141085965852/annotations` |
| its hashed siblings | `hashed siblings: 2 file(s), directory listing archived in build/app-hashes.txt` | same |
| the derived evidence record, with its own ceiling | `evidence record: subsystem app-windows, status passed (54 of 54 tests passed (0 skipped)), milestones M23, tests 54/54 passed, 0 failed, ceiling: application-builds (E1); no guest of any kind ran here` | same |
| the toolchain the build actually used | `MSBuildExtensionsPath = C:\Program Files\dotnet\sdk\8.0.428\`, `VisualStudioVersion = 17.0`, `PriToolsPath` and `AppxPackageDir` empty | same |
| where the PRI task lives, which is why `dotnet build` cannot reach it | `C:\Program Files\Microsoft Visual Studio\18\Enterprise\MSBuild\Microsoft\VisualStudio\v18.0\AppxPackage\Microsoft.Build.Packaging.Pri.Tasks.dll` | same |

The three step conclusions that carry the weight, from
`gh api repos/SpicyBadran/PC5/actions/runs/46161850904/jobs`: `Build PC5.exe` **success**,
`Test the core on Windows` **success** (its sixth consecutive green), and
`Confirm the deliverable is named PC5.exe and hash what was produced` **success** — a step that now
exits 1 when neither search root contains the file, so its green is an assertion and not an echo.
`core-portable`, `structure-gates` and `which app milestones this touches` succeeded on both runs.

## What this establishes, and what it does not

Established, by this record:

* `app/src/PC5.App` **compiles and links on Windows**, with the pins this tree declares:
  `net8.0-windows10.0.19041.0`, `TargetPlatformMinVersion 10.0.17763.0`,
  `WindowsSdkPackageVersion 10.0.19041.38`, `Microsoft.WindowsAppSDK 1.6.2`, `x64`, unpackaged
  (`WindowsPackageType=None`).
* The deliverable is **named `PC5.exe`** at the TFM-derived output path, and its size and hash prefix are
  recorded above so a later run can be compared against this one.
* `PC5.Core`'s 54 unit tests **pass on Windows**, which is the acceptance line in `M23` about tests and
  pinned versions, and the boundary that made it possible: the same 54 pass on `ubuntu-latest` in the
  same run, from the same sources.
* The executable's two recorded builds — same 152,064 bytes, different hash prefix — are kept as two
  facts rather than reconciled. `PC5.Core` is linked into `PC5.exe`, and a source file changed between
  them. Nothing here claims a reproducible build, because reproducibility would mean byte-identical
  output and nobody has measured that; what is measured is that the same sources give the same
  annotations on both hosts.
* The Windows evidence loop (`M24`) **derives** its own status from the TRX rather than from a human
  sentence, and prints the ceiling in the same breath as the pass count.

Not established, and not claimable from this directory:

* **nothing ran.** No window was shown, no navigation was exercised, no settings file was written, no
  restart was performed, no process was observed on exit. `M23`'s other six acceptance lines are
  desktop measurements; the procedure for them is
  [`../../engineering/WINDOWS_VALIDATION.md`](../../engineering/WINDOWS_VALIDATION.md).
* no guest of any kind, generic or PlayStation, was started — the ceiling in the record's own sentence is
  `application-builds (E1)`, and no row of `docs/EXPERIMENTS.md` raises it.
* no package, manifest or signature exists here. `M29` owns those, with a signing identity held outside
  this repository; `2 file(s)` hashed is an executable and its apphost sibling, not an `.msix`.
* the `sha256` above is a **16-hex-digit prefix**, which is what the annotation carries; the full digest
  is in the run's artifact, which this record cannot fetch. The prefix is recorded to detect change, not
  to certify a build.

## Why this directory exists instead of a green badge

Four runs failed before this one passed, one link at a time, and each link is worth more than the tick:
`no AppxManifest is specified` (EXP-O) → an SDK reference error whose version was *blank*, because the
dependency composes its own requirement and had no item to name (EXP-P…R) → the shell's first-ever C#
errors, including `MainWindow` used as a variable and three calls to an extension method whose namespace
was never imported (EXP-S) → `MSB4062` in `MrtCore.PriGen.targets`, which was a **host** fact about
`MSBuildExtensionsPath` and could not be fixed from `app/` at all (EXP-T…V). The register rows carry the
reasoning; this directory carries the numbers. See [`../../EXPERIMENTS.md`](../../EXPERIMENTS.md).
