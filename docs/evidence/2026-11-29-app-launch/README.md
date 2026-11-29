# Launching `PC5.exe` on a host that cannot show a window

**Milestones**: `M23` (its first acceptance line, which no run had yet touched) and the evidence half of `M24`.
**Commit**: `a8ad260` on `arena/5e36f38b-pc5`, PR #55.
**Hosted attempt**: run `46207792409` at `691bdf8` — **red at `Build PC5.exe`**, with nine `CS0227` annotations that named no source file. Nothing was launched. The section below records it.

**Status of this record**: a **mechanism**, not a measurement. It is filed before the result it exists to
produce, and every row that would need a hosted log says `no run` rather than borrowing the neighbouring
record's green tick. [`record.json`](record.json) is its machine-readable twin.

## Why this directory exists

`M23`'s first acceptance line reads *"PC5.exe starts to a navigable window with no dialog and no crash, and
shuts down leaving no process"*. Nine commits of CI have produced a compiler verdict, a test tally and a
hash — never any of that line. The gap is not a missing assertion in the workflow; it is two different
sentences that had been quietly sharing one word:

| Sentence | What proves it | Who can read it |
|---|---|---|
| the OS loaded `PC5.exe` | a `ProcessStart` that returned a pid | any runner |
| PC5 finished composing its services | the line `` `pc5.selfcheck.result ok` `` in PC5's own log | any runner |
| a window appeared and could be used | a human observation | nobody in CI |

The marker is the whole contract, and it is spelled in exactly one place in the code —
`StartupSelfCheck.PassedLine`, composed from `ResultMarker` and `PassedSuffix` — because the writer,
the CI reader and the record must not each carry their own copy of it.

A GUI executable that segfaults in the WinUI bootstrap, one that opens a window, and one that hangs waiting
for a desktop all answer a bare `exit 0` check the same way: with silence. So the launch step does not ask
"did it exit cleanly". It asks PC5 to say so, in a channel PC5 already owns.

## What was added

1. **`app/src/PC5.App/Diagnostics/StartupSelfCheck.cs`** — the headless half of startup. It composes the
   shipped `HostComposition` (log, settings, service registry, `Pc5TestBackend`, `WindowsHostProbe`) and
   asserts against the real objects: the settings pass the application's own `Problems()` validation, the
   resolved backend is the one PC5 ships and declares its ceiling before use, the status carries its own
   claim sentence, the capability report renders `unknown` for anything unmeasured and never renders
   support for it. It calls **read-only** members only — no `InitializeAsync`, no `StartAsync`, no
   `MoveTo` — because a self-check that started a guest would be reporting on its own side effects.
   Exit codes are the contract: `0` every check passed, `4` a check failed, `3` the check itself threw.
2. **`app/src/PC5.App/App.xaml.cs`** — `--diagnostics` is read in the constructor **before**
   `InitializeComponent()`, and `OnLaunched` returns without touching the window when it is present. The
   ordering is the point: running the check after the XAML runtime starts would put the failure exactly
   where the check was supposed to look.
3. **The step `Launch PC5.exe headlessly and read its own verdict`** in
   [`.github/workflows/windows-app.yml`](../../../.github/workflows/windows-app.yml) — starts the built
   binary with a per-run `PC5_HOME`, waits at most 300 s, kills the child on timeout, reads the marker with
   `-SimpleMatch`, copies the log into `build/logs/pc5-launch.log`, and files two separate columns:
   `process created=…`, `application initialized=…`. Both failure branches `exit 1`.
4. **`tools/app_evidence.py --launch`** — the launch block enters the derived record with the same keys in
   every branch (`not_measured`, `not_run`, `failed`, `verified`), because a consumer that has to guess at a
   missing field eventually reads absence as consent. A timeout, or an exit `0` with no marker, is
   `failed`. `window_shown: true` makes the tool **refuse the record outright**.
5. **The full digest.** `Confirm the deliverable…` now prints
   `::notice::PC5.exe sha256 (full): <64 hex>` and passes it to the record as `--artifact sha256:<digest>`.
   The 16-hex prefix was enough to tell two builds apart and is not enough to prove that a copy on another
   machine is *this* build — and this project has already caught two builds sharing a byte count
   (`EXP-AB`), so equal sizes are not identity and local reproduction is not available from the sandbox.

## The first hosted attempt: a red build, and an annotation that could not find its source

`Build PC5.exe` failed; `Test the core on Windows` stayed green at **54 of 54**; the deliverable step and
the launch step both reported `skipped`, which is the correct answer to a build that produced nothing — the
steps were written so that a launch claim cannot be manufactured from a failed compile, and they held.

The failure itself is **not yet diagnosable from the channel we have**, and that is worth recording as
precisely as the defect:

| What arrived | What it said | What it hid |
|---|---|---|
| nine `failure` annotations | `CS0227: Unsafe code may only appear if compiling with /unsafe` | the file and line the compiler meant |
| their positions | `.github` at lines 14, 25, 43, 66, 88, 275, 286, 304, 327 | those lines in the two sources I changed are doc comments and blanks |

So the position GitHub printed is not the position Roslyn reported: `tools/ci_annotations.py` passes the
path out of the log verbatim, and an unresolvable path is re-anchored onto the workflow file. Reading the
line numbers against the wrong file is how a diagnosis goes somewhere false — this project has already
retracted two remedies applied on an inference (`EXP-P`, `EXP-Q`) — so no cause is claimed here. What is
done instead is a change to the step: it now greps the build log for `: error ` and files up to four raw
lines verbatim in one annotation, where the path, the line and the code cannot be lost by a remapping.

What the log *would* have had to say, and now will: MSBuild's console logger wraps a long diagnostic to the console width, and `tools/ci_annotations.py` reads one physical line at a time. A wrap before the colon leaves the address ownerless and a wrap after it leaves the message addressless — so the record's new `build_diagnostics` folds physical lines into logical ones before matching, and files the compiler's own sentence. With that in hand: no hand-written file in `app/` contains an `unsafe` block, a pointer or a `fixed` statement (the one `->` in `PC5.App` is a lambda arrow at `MainWindow.xaml.cs:33`), while `CS0227` is the error a source with `unsafe` produces when `AllowUnsafeBlocks` is off. The WinUI 3 toolchain generates exactly such sources into `obj/` for a projected app, so the property is now set — in `PC5.App.csproj` alone, because `PC5.Core` builds portable, has no projection, and keeps it off.

That is a remedy, not a conclusion. If `CS0227` survives the next run, the folded log will name the file that still trips it, and the record will be read rather than argued with.

Two rules were added with it, both enforced by `tests/test_app_evidence.py::BuildLogTests` (6 cases): a subsystem record may not read `passed` while its build printed errors (the tally stays verbatim inside `status_reason`, because it is also true), and a clean log may not lift a red tally. An absent log is `build_log_found: false` — a fact about the step, never a defect and never a pass.

## What is asserted without a .NET SDK, and how the gates were checked

| Gate | Cases | Host | Verdict |
|---|---|---|---|
| `tests/test_pc5_app_structure.py::LaunchEvidenceTests` | 6 | `python3`, no .NET | passed |
| `tests/test_app_evidence.py::LaunchRecordTests` | 8 |
| `tests/test_app_evidence.py::BuildLogTests` | 6 | `python3`, no .NET | passed | `python3`, no .NET | passed |
| `tests/test_pc5_app_structure.py::LaunchRecordTests` (this file's twin) | 3 | `python3`, no .NET | passed |

The assertions over the step exist to survive an attempt to make them vacuous, so the whole class was
run against eighteen deliberate mutations of the launch step: dropping the bounded wait while keeping the
drain-wait, replacing `Kill($true)` with a no-op, treating a timeout as success, reading the marker with an
unescaped regex instead of `-SimpleMatch`, setting `window_shown` true, merging the two columns into
"it ran", removing the `::error::` half of either failure branch, launching a globbed path instead of the
hashed one, and dropping the log copy. Every mutation reddened the gate; the file was restored afterwards.
That is the whole value of these tests — none of them can tell a working self-check from a broken one,
because **none of the C# in this change has been compiled yet**.

## What this record does not establish

- that `PC5.exe` has been launched. The one run that reached the launch step skipped it, because the build before it was red.
- that the new C# compiles. `EXP-Y`, `EXP-Z` and `EXP-AA` are three separate payments for assuming otherwise.
- that a window appears, takes focus, accepts input, or shuts down leaving no process. A headless runner
  cannot see any of it, and `docs/engineering/WINDOWS_VALIDATION.md` remains the procedure for a person with
  a screen.
- that any guest runs — generic, test-workload or PlayStation. The self-check takes no lifecycle transition.
- that the Windows App SDK runtime exists on a clean machine; `WindowsPackageType=None` makes it a
  prerequisite, and `M29` owns the package that would carry it.
- anything about reproducibility. The full digest makes the question answerable; it does not answer it.

The ceiling stays `application-builds (E1)` even if the next run is green. The ladder's own words for the
next rung are "a generic guest boots", and nothing here touches a guest: starting a process and composing
services is a step beyond compiling one, and it is still not `generic-guest (E2)`.

## Next

Push, read `launch verdict:` and `launch record:` out of the run's annotations, then replace the `no run`
rows above with the numbers — and if the marker never appears, record `started without initializing` as the
finding it is. A red launch step is this mechanism working, not failing.
