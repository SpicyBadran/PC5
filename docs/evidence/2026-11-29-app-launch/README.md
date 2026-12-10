# Launching `PC5.exe` on a host that cannot show a window

**Milestones**: `M23` (its first acceptance line, which no run had yet touched) and the evidence half of `M24`.
**Commit**: `a8ad260` on `arena/5e36f38b-pc5`, PR #55.
**Hosted attempts**: `46207792409` and `46208435112`, both red at `Build PC5.exe`; then `46209871954` at `867c0ca`, where the build was **green**, `PC5.exe` was hashed with its full digest, and the **launch step failed** while filing one line of explanation. Recorded below.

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
| `tests/test_pc5_app_structure.py::LaunchEvidenceTests` | 43 | `python3`, no .NET | passed; held against 36 mutations of the step, `App.xaml.cs` and the workflow — 33 caught, and the 3 that were missed reword a `-Bad` annotation while keeping the refusal and `exit 1` |
| `tests/test_pc5_app_structure.py::LaunchRecordTests` (this file's twin) | 4 | `python3`, no .NET | passed; holds this record to its own bans, and its attribution rule was probed with three mutations, all caught |
| `tests/test_app_evidence.py::LaunchRecordTests` | 32 | `python3`, no .NET | passed, including the refusal of a window claim at the tool boundary |
| `tests/test_app_evidence.py::BuildLogTests` | 6 | `python3`, no .NET | passed; both wrap directions, mark hygiene, and the two demotion rules |
| `tests/test_docs_check.py::RepositoryTest` | 8 | `python3`, no .NET | passed; appended at §141 of `docs/TEST_RESULTS.md`, when the gate's own document inventory was found to count two harness files that are not documentation — the class compares that inventory with `git ls-files` set-for-set |

The harness and its residue are described in the section at the end of this file, with the three mutations it
did not catch named rather than smoothed over. What the harness cannot do is say whether the self-check works:
`Build PC5.exe` was green at `867c0ca` with the headless path compiled in, and the synchronous rewrite that
followed it has been compiled nowhere. A gate over a workflow is a gate over text.

## Run `46209871954`: the build is green, the executable is hashed, and the launch is still unobserved

| Fact | Verbatim annotation |
|---|---|
| the deliverable, as run `46209871954` filed it, with its full digest | `PC5.exe: 152064 bytes, sha256 1AD3B09245ADC2CB under …\win-x64` and `PC5.exe sha256 (full): 1AD3B09245ADC2CB96F16B964E3B7420968AFC8CAC5473E5FD54EA79E5DFD9E1` |
| the test dimension | `evidence record: subsystem app-windows, status passed (54 of 54 tests passed (0 skipped)) … ceiling: application-builds (E1); no guest of any kind ran here` |
| the launch step | `Process completed with exit code 1.` |
| what the record made of it | `launch record: not_run: the launch step named build/app-launch.json and no such file exists` |

`AllowUnsafeBlocks` was the right call: `Build PC5.exe` went green for the first time with the headless
path compiled in, and the deliverable assertion passed on the same run. The digest is now on the record in
full, and 152,064 bytes was also the size in two earlier records (`f24f471`, `9876f72`)
while their digests differed — which is
precisely why size is never treated as identity here, and why the prefix above is quoted next to all 64
characters rather than instead of them.

The launch step is the remaining red, and its one annotation is the second defect. Two explanations fit
what the runner made readable, and they are not the same bug:

1. **`PC5.exe` exited before PC5 opened its log.** The headless path was dispatched as an un-awaited task
   from the constructor; with no window activated nothing holds the message loop, so the process could
   finish its exit before the composition wrote a word. The path now runs synchronously — `RunSelfCheck()`
   blocks on the check, then disposes the log, then calls `Environment.Exit` with the check's code — which
   is safe on the UI thread only because every await the check reaches ends in `ConfigureAwait(false)`.
2. **The step wrote its evidence after its guards.** `build/app-launch.json` was emitted just before the
   two `exit 1` checks, so when a guard fired the record step correctly reported `not_run` — a *step*
   defect reading like an *application* finding. The record is now written before any guard, its own path
   is absolute in both directions, and the step reads the file back and annotates whether it exists.

Both fixes go together because the honest verdict is that the run could not distinguish them. Every fact the
step learns (`start threw`, `process created=… pid=… exit=… timedOut=…`, `application log … exists=…`, the
log tail, the marker, the record-file check) now goes through one `Say` helper that both prints and files a
notice, so the next run either shows the marker line or names where the process stopped — and the ceiling
stays E1 either way, because neither outcome is a guest.

## How the gates were tested against their own vacuity

A gate that reads a workflow is only as good as the mutation it would catch, so 36 mutations were applied to
the launch step, the workflow and `App.xaml.cs`, one at a time, and `LaunchEvidenceTests` had to redden. Among them: drop
the bounded wait; drop the `Kill`; preset the timeout flag to false; never clear it once the wait returns;
ignore the child's exit code; ignore the timeout in the verdict; widen the marker glob to `*pc5*`; drop
`-SimpleMatch` when reading the marker; claim a window; launch a globbed binary instead of the hashed one; drop
the log copy; delete the start guard; delete the initialization guard; merge `process created` and `application
initialized` into one undifferentiated line; remove `-Bad`; drop `step_lines`; drop the read-back that says
whether the record file exists; un-catch the record write; write the record after the guards; stop filing
notices; re-introduce the fire-and-forget dispatch; run `InitializeComponent()` before the argument is read;
skip the log's `Dispose`; lose the exit code; and three probes that reworded a guard's message instead of
removing its teeth. 33 were caught. The three that were missed are the rewording ones: they change what a
`-Bad` annotation *says* while keeping both the switch and the `exit 1`, so the step still fails and the reader
still sees an error; a mutation that removes `-Bad` itself is caught. That residue is recorded here rather than
hidden behind one more string match, because the honest limit of a textual gate is text.

One caveat about the harness itself, because it produced two wrong verdicts before it was fixed: a mutation
that preserves the source's byte length can leave a restored file matching its cached `.pyc` in both mtime
and size, after which Python imports stale bytecode and the harness judges a file that no longer exists. The
counts above were re-derived with every `__pycache__` cleared (`EXP-AG`, `docs/TEST_RESULTS.md` §44.5).


## Run `46235456801`: the C# compiles, and the silence had a reason

| Fact | Verbatim annotation |
|---|---|
| the build | `Build PC5.exe` **success**, with `Diagnostics/StartupSelfCheck.cs` and the blocking `RunSelfCheck()` compiled in |
| the deliverable, as run `46235456801` filed it | `PC5.exe: 152064 bytes, sha256 832EBF10A4C5C251 …` and `PC5.exe sha256 (full): 832EBF10A4C5C251183A93CC81E3FDAC0E3FA1285265E4F3F2180109DF702FC2` |
| the test dimension | `evidence record: subsystem app-windows, status passed (54 of 54 tests passed (0 skipped))` |
| the launch step | `Process completed with exit code 1.` — and nothing else, again |
| what the record made of it | `launch record: not_run: the launch step named build/app-launch.json and no such file exists` |

Two things changed status here. **The C# compiles**: the synchronous headless path that `867c0ca`'s run
could not have proved was built green, so the sentence "`Build PC5.exe` was green … but the rewrite has
been compiled nowhere" is no longer the state of the record. **And the launch step's silence is explained**,
not guessed: the step's first statement files a notice, and no notice arrived in four runs. A PowerShell
step behaves that way only when it never starts, and it never starts when the script cannot be parsed.

The construct was a backtick. The step read

```powershell
$initialized = ($marker -like `*pc5.selfcheck.result ok*`) -and (-not $timedOut)
```

In PowerShell a backtick escapes the next character; it is not a string delimiter. Wrapped around a word
with no spaces it happens to survive, which is why `-Pattern `pc5.selfcheck.result`
never complained, and wrapped around a glob with a space inside it, the parse aborts and the whole script —
including the record write that was deliberately moved first, and every `Say` added to make the step
explain itself — is discarded before line one. That is why the fixes aimed at *what the step reported*
produced no change in *what the step reported* at run `46235456801`: they were never executed.

Two changes, both aimed at the mechanism rather than the diagnosis:

1. the operands are single-quoted, which is what PowerShell treats as a literal string;
2. a new step runs **before** the launch step and hands the launch step's own script to the runner's
   PowerShell parser — `System.Management.Automation.Language.Parser::ParseInput` — annotating every error
   and failing the job if there is one. A step that cannot parse can no longer hide behind exit code 1;
   the gate that validates it says so, in words, on the annotations.

Both gates are local and textual, so they were checked by mutation rather than trust: 9 mutations of the
workflow (re-insert the backtick glob; unbalance a quote; delete the gate; move it after the step it
validates; remove its `exit 1`; print the parser's message to the log instead of annotating it; drop the
clean-parse notice; give it `if: always()`; point it at a different step name) reddened the gate in all 9
cases. The CA1822 warning the run printed on `RunSelfCheck` ("does not access instance data and can be
marked as static") is left alone deliberately: `EXP-J` already treats analyser advice as advice, and
chasing it would put the one fact this run *did* establish — that this C# compiles — back into the
unverified column for no change in behaviour.


## Run `46237827081`: the gate pays for itself on its first execution, and the diagnosis doubles

| Fact | Verbatim annotation |
|---|---|
| the parse gate | `launch step parse error at line 19 column 37: Variable reference is not valid. ':' was not followed by a valid variable name character. Consider using ${} to delimit the name.` — and the same sentence at lines 90 and 140 |
| its verdict | `the launch step cannot be parsed, so PC5.exe was never started by it; the run says nothing about the application` |
| the launch step | `skipped` — the designed answer to a script that could not be validated, and the first honest verdict this step has ever produced |
| the deliverable, as run `46237827081` filed it | `PC5.exe: 152064 bytes, sha256 B55A23FC52D9ADCF …` and `sha256 (full): ` B55A23FC52D9ADCFA64AB851B8EEC5E305BAFAFE4244C5C95BED050DCB5921C0 |

Five runs, and this is the first in which the workflow said something true about the launch step instead of
nothing. The backtick was real but it was not the whole story: three more parse defects were waiting behind
it, all of the same shape — `Say "… at $exePathFile: the deliverable step …"`, `"… at $log: exists=…"`,
`"… written to $out: exists=…"`. In a double-quoted PowerShell string a colon after a name opens a
**scope-qualified variable reference**, so those colons were never punctuation; the parse aborted, the script
was discarded, and the step could not report any of the four facts its `Say` helper exists to file.

Which is the lesson worth keeping: a parse report is a **list**, and a fix that removes one entry from it has
not removed the class. The remedy is the parser's own suggestion — brace the interpolation (`${out}`) — plus a
lint on this host that flags a `$name:` followed by anything that cannot continue a variable name, inside a
double-quoted string, on any non-comment line of a `pwsh` block. It deliberately leaves `$env:COMPUTERNAME`
and the `::notice title=$label::$escaped` idiom alone, because those parse and hosted runs prove it; the lint
was checked in both directions, three ways, before it was trusted.

- that `PC5.exe` has been launched and heard from. The step has now executed once (run `46238536254`): it
  created the process, waited its bound, killed the child and read a log that was not there. That is a started
  binary with no word from the application, which is narrower than the five runs before it and is not a launch.
- that the **new** steps work. `Build PC5.exe` is green with the headless path and the blocking
  `RunSelfCheck()` compiled in, so the C# is no longer the unverified part; the parse gate and the
  single-quoted operands are PowerShell that has never run anywhere, and `EXP-Y`, `EXP-Z` and `EXP-AA` are
  three payments for assuming that about a shell step too.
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

## Run `46238536254`: the gate went green, the step ran, and PC5 said nothing

Sixth hosted attempt, at `3fabb5e`, twin push run `46238534123`, job `141269891724`. This is the run the
previous five were preparation for: the step that starts the application executed, and the guard in front of it
passed. No launch succeeded, and that is still the honest headline — but the shape of the failure
changed, and a changed shape is what a probe is for.

**The gate, first.** `Parse the launch step before letting it run` reported `launch step parses: 149 lines,
867 tokens` and succeeded. On the previous commit it had failed with three annotated parse errors; the four
braces and quotes between those two commits are the difference. For the first time in this workflow, PowerShell
text was validated by the runner's own parser before the runner was asked to depend on it.

**What the step then measured**, in its own notices, verbatim:

```
candidate: D:\a\PC5\PC5\app\…\win-x64\PC5.exe (exists=True)
start threw:
process created=True pid=3952 exit= timedOut=True
the wait expired at 300 s; the child was killed, so this is 'no answer', not 'a clean exit'
child stdout chars: 0
child stderr:
application log at D:\a\PC5\PC5\build\pc5-home\logs\pc5.log: exists=False
launch record written to D:\a\PC5\PC5\build\app-launch.json: exists=True bytes= error=''
launch record: failed: the launch step hit its timeout, which is a runner giving up rather than an application answering
```

**What that establishes.** `PC5.exe` has been created as a process on a hosted Windows runner — pid 3952, for
300 seconds, reported by the operating system rather than inferred from a green step. `Start-Process` did not
throw. The bounded wait, the kill, the record write and the recorder's read of it all worked end to end, so the
channel built to replace the unreachable artifact is proven: the record's `launch record:` line is the step's
own JSON, arriving. The build stayed green at 54 of 54 core tests, and the sixth `PC5.exe` of the same size
arrived with its own digest: 152064 bytes, `BDF55157ED7CD0CD`, run 46238536254.

**What it does not establish, and why the question is now narrower.** PC5 never wrote its marker, and it never
wrote the log the marker is read from. Two readings fit every line above, and this run cannot separate them:

1. the child died before its first statement — the Windows App SDK bootstrap on a session with no desktop, which
   is where a WinUI executable that creates a process, prints nothing and exits nowhere usually goes; or
2. the child ran, consulted `Pc5Paths.Root()`, did not see `PC5_HOME` (which the step sets for itself and passes
   through `Start-Process`'s environment only in the way the parent's was inherited), and wrote its log into
   `%LOCALAPPDATA%\PC5\logs\`, where nothing was looking.

Reading 2 would mean this repository has had a launch result it never read. The step now searches those fallback
roots and says which way it found: `PC5 wrote its log somewhere else` is a defect of the step, `no log at
PC5_HOME and none at the fallback roots` places the failure above PC5's own composition.

**A third finding, about the step rather than the application.** `bytes=` printed with no number after it. The
interpolation was `$((if (Test-Path $out) { (Get-Item $out).Length } else { 0 }))`, and `$(( … ))` is not a
PowerShell interpolation form — it yields nothing, so the notice was silently empty. It is the same class of
defect as the swallowed `pwsh` exit code two runs earlier, arriving from the opposite direction: a measurement
that prints nothing is indistinguishable, in an annotation, from a fact. So the step now audits its own output
before the recorder reads it — re-read `build/app-launch.json`, parse it back, and confirm the six keys
`tools/app_evidence.py` reads exist — and it prints `record self-check:` with either the confirmation or the
named defect. The local gate holds that audit in place, and forbids the `$((` form in that notice.

**The recorder, meanwhile, learned the distinction this run could not make.** `initialized` is now what the
application said and nothing else: a marker found in a log at any path the step names — including the fallback
roots — sets `initialized: true` even when the step timed out, with `state: failed` beside it and a detail that
says which file the word came from. A GUI process that printed its verdict and then had no reason to exit has
initialized; the missing fact is an exit. Folding those together would have filed "PC5 never started" over a run
in which PC5 started and answered, which is the opposite finding. A log with no marker in it recovers nothing,
and a named path that is not a file is neither a marker nor a crash — both are tested.

## Run `46240557562`: the child waited, the log is nowhere, and two notices went missing

Seventh attempt, at `48afc6f`, twin push run `46240550902`, job `141276171580`. The gate went green again on a
bigger script (`launch step parses: 201 lines, 1185 tokens`) and the step ran its two new probes. Both answered,
and the answers are the first thing this workflow has ever said about *PC5* rather than about the step:

```
process created=True pid=2336 exit= timedOut=True
child cpu at the deadline: 62.5 ms
child stdout chars: 0
application log at D:\a\PC5\PC5\build\pc5-home\logs\pc5.log: exists=False
no log at PC5_HOME and none at the fallback roots: PC5 never reached its own first line, which places
the failure above PC5 — the Windows App SDK bootstrap on a session with no desktop — and not in the composition
launch record: failed: the launch step hit its timeout, …; child cpu at the deadline: 62.5 ms
```

**62.5 ms, twice three hundred seconds.** The CPU sample was added to separate a process that is waiting from one
that is working, and it separated them decisively: 62.5 ms across a 300 s bound is 0.02 % of the wall clock. No
startup loop, no retry storm, no runtime spinning to find a missing SDK — the child was parked. And the
fallback search closed the other candidate: `Pc5Paths.Root()` would have used `%LOCALAPPDATA%\PC5\logs` or
`%APPDATA%\PC5\logs` had the child not seen `PC5_HOME`, and there is no `pc5.log` in either, nor next to the
executable. So reading 2 of the previous section — *the step was listening in the wrong place* — is closed, and
what remains is that PC5 never reached the statement that opens its log.

That is a statement about where the stop is, arrived at by elimination, and it is worth being exact about how
little it explains. The process existed and parked; the composition it was supposed to exercise was never under
test; `PC5.exe` produced its seventh distinct digest at the same size,
152064 bytes and `9D25B583216A3B75`, as run `46240557562` filed it; and the core half still passed 54 of 54 on that same runner, which is the control that
keeps this from being read as "Windows cannot run PC5" — PC5.Core runs there, the shell never reached its first
line.

**The witness that does not need PC5.** A process that has not executed a statement cannot testify, so the step
now asks the .NET host to keep its own record: `COREHOST_TRACE=1` and `COREHOST_TRACEFILE` on the
child's `ProcessStartInfo` — answered by hostfxr before any managed code runs, written as it goes. Its size and
last eight lines are filed into the step's JSON (`corehost_trace_bytes`, `corehost_trace_tail`) and quoted by
the recorder into the `launch record:` notice, so the reading is: a trace that does not exist means the process
died before hostfxr could write, and a trace of tens of kilobytes ending inside startup means the host handed
over and something above PC5's code took the process aside. That probe was installed after this run and has
never executed; it is PowerShell and C#-adjacent plumbing, and its first opinion belongs to the runner.

**Two notices went missing, and the inference is the interesting part.** `launch record written to …` and
`record self-check:` are absent from the annotation list. Both are certainly executed: the file they report on
exists, the recorder read it, and the `::error::` printed by the guard on the line *after* them arrived — so
execution passed both `Say` calls. Cause not established, and deliberately not guessed; what is established is
that an annotation is not a storage medium, so the record audit moved into `tools/app_evidence.py` (Python,
testable on this host, printed in a notice that has survived every run) and the host trace goes into the record
file rather than only to the log.

**The audit caught its own author.** The first version of the audited key list — written from memory — named
`mode` and `started`, keys the step never wrote and the recorder never reads, and would have filed every future
run defective. `LaunchEvidenceTests` now reads both files and requires every audited key to appear in the
step's `$record` *and* in a `raw.get("…")` in the tool, so the list cannot be remembered again into existence.
`tools/app_evidence.py` also distinguishes two kinds of emptiness: a blank `marker` is PC5 saying nothing, which
is the finding, and a blank `cpu_at_deadline` is the step not having looked, which is a defect of the step.

## Run `46242258185`: the loader found its runtime, and the child parked anyway

Eighth attempt, at `921041d`, twin push run `46242253148` (job `141281460246`), PR job `141281476832`. The
gate green on a bigger script again — `launch step parses: 244 lines, 1384 tokens` — and then, in the
recorder's own notice, the answer to the question the CPU sample had opened:

```
process created=True pid=3892 exit= timedOut=True
child cpu at the deadline: 546.875 ms
child stdout chars: 0
application log at D:\a\PC5\PC5\build\pc5-home\logs\pc5.log: exists=False
no log at PC5_HOME and none at the fallback roots: …
launch record: failed: the launch step hit its timeout, …; child cpu at the deadline: 546.875 ms;
  the .NET host wrote 223313 bytes of COREHOST_TRACE and its tail is "Property HOST_RUNTIME_CONTRACT =
  0x168dcaff938 ;; CoreCLR path = 'C:\Program Files\dotnet\shared\Microsoft.NETCore.App\8.0.34\coreclr.dll',
  CoreCLR dir = 'C"
```

**What that settles.** hostfxr wrote 223,313 bytes of trace and its last words name `coreclr.dll` under
`Microsoft.NETCore.App\8.0.34`: the runtime was found and resolved. So "the apphost could not find a runtime" —
the reading a WinUI process with no desktop most often gets — is retired by the loader's own writing rather than
by inference. And the wait reproduced at a different magnitude: 62.5 ms on one run, 546.875 ms on this, both
against the same 300 s bound. The CPU figure is therefore a statement about *where* a process stops, not a
clock; an order of magnitude between runs changed no reading, which is what makes it usable as a discriminator.

**What it leaves open, precisely.** Between "the runtime is resolved" and "PC5's first statement" sits
everything the trace has not yet been asked about: the Windows App SDK bootstrap, `Microsoft.UI.Xaml`
activation, the runtime's own start-up. The step's notice names the bootstrap, and this record keeps that as the
step's hypothesis rather than as a finding, because naming a loader's reputation is how `EXP-P` and `EXP-Q`
happened. The next sentence is measurable: the step now pulls the SDK probe lines out of the trace
(`Microsoft.WinUI`, `WindowsAppSDK`, `WindowsAppRuntime`, `MicrosoftUIXaml`; the last six matches), files them as
`corehost_sdk_lines`, and the recorder quotes 1200 characters of tail instead of the 300 that cut this run's
notice in the middle of a path.

**The channel finding, now measured twice.** `launch record written to …` and `record self-check:` did not
arrive — the same two positions as on run `46240557562`, at the tail of a step that ends in `exit 1`, with the
guard's `::error::` from after them arriving on both runs. A repeated loss is a property of the channel, not
luck: a step's last lines are the least reliable place to put a fact. The mechanism is still not established and
none is claimed. What follows is a rule for this workflow — load-bearing output goes in the record file and is
printed by the *next* step, which is exactly how every number in this section arrived.

**The build, as ever.** Eighth `PC5.exe`: 152064 bytes, digest `4FFC6DB65131B88E`, run 46242258185 — and 54 of
54 core tests green on the same runner, which is the control that keeps this from being read as Windows failing
to run PC5.

## Run `46246196080`: the loader finished its own work, and a probe said more than its pattern could see

Tenth attempt, at `1449566`, twin push run `46246190538`, PR job `141293782859`. Gate green on a 290-line script
(`launch step parses: 290 lines, 1717 tokens`); the recorder's notice came back 2,639 characters long and arrived
whole. Five things in it are worth separating.

**Hostfxr finished, and it said so in the same words as last run.** The clause the step quotes from its own trace is
six lines here and was six lines on `46244990459`: `Probed deps dir and matched
'…Microsoft.WindowsAppRuntime.Bootstrap.Net.dll'`, `Adding tpa entry: … AssemblyVersion: 1.6.0.0, FileVersion:
1.6.0.0`, `Processing native/culture for deps entry [Microsoft.WindowsAppSDK, 1.6.240829007,
runtimes/win-x64/native/Microsoft.WindowsAppRuntime.Bootstrap.dll]`, `Local path query …
Microsoft.WindowsAppRuntime.Bootstrap.dll (skipped file existence check)`, `Probed deps dir and matched
'…Microsoft.WindowsAppRuntime.Bootstrap.dll'`, `Property TRUSTED_PLATFORM_ASSEMBLIES = C:\Program
Files\dotnet\shared\Microsoft.NETCore.App\8.0.34\System.Collections.NonGeneric.dll;…;D:\a\PC5\PC5\app\src\P`. It runs
to 1,157 characters in every notice this record holds of the clause — the ninth run's, this run's and this run's
twin's — byte for byte identical, all three stopping mid-path at the same `…\app\src\P` because the 1,200-character
budget that cut them is the recorder's and not the loader's: a cut in the *quoting*, not in the *file*. Three
processes, three different `PC5.exe` binaries, one identical self-description. Building that property is hostfxr's
last substantive act before launching the runtime, and the breadcrumb block is its last act at all. The stop is
therefore not "the host got stuck mid-look-up": the host completed, in four runs now (three PR attempts and this one's
twin), at 223,313 bytes each time. A loader's account of itself that survives a commit change and three different
binaries is the difference between a fact and a reading of one file.

**`Microsoft.WinUI.dll` was offered to the runtime — and only the deeper quote can see it.** The
trusted-assembly list is one line, and the recorder's 1,200-character SDK clause never reaches the entry: the
sighting comes from the notice's separate `last:` quote, which carried 400 characters of the line the step's
pattern matched last and shows `…\win-x64\Microsoft.WinUI.dll;…` inside it. Both halves of that matter. The offer
is real — the host wrote the DLL into the list it hands the runtime — and it is a fact about the *offer*: the list
is built by the host without asking the application anything, so its contents say nothing about what the
application later tried to load, and one line of it is long enough that a 400-character window can miss the word
that put it in the count. The system-wide unpackaged runtime stays a prerequisite owned by `M29`, unmeasured.

**And the probe overreached.** `managed lines in the trace: 8, WinUI named: yes` was designed to answer "was
managed code ever entered", and it does not. `managed` is a bare word, `Select-String` is case-insensitive by
default, and the largest lines in a host trace are property dumps thousands of characters long: in the notice's
own quotation of the line that produced the last match, the first 400 characters do not contain `managed` at all,
so the match sat deeper in a line too long to display. A count of such lines is a measurement
of line length. The notice, as it stands in the change that carries this section, says so about itself —
`a loose count — it matches the host's assembly-list dump, so it cannot say whether managed code ran` — quotes
200 characters of the match rather than 400, and replaces the yes/no with the narrower question the pattern can
actually answer: whether Microsoft.WinUI.dll was in the list the host handed the runtime. That wording has not
been executed by a runner, and this record says nothing beyond its having been installed. The handover question
itself moved to a witness that cannot be misread: `DOTNET_LogFile`/`DOTNET_LogLevel=3` on the child, because
CoreCLR cannot write a startup log before it is started. A test pins the tie between the pattern and the claim it supports, which is the generalisable rule
this run paid for: **a probe may only be described by what its pattern can see.**

**The channel, one hypothesis poorer.** The 2,639-character notice arrived intact while short notices from the
same job went missing, so the loss is not a length cap. It remains unexplained (`EXP-AM`), and it remains
without consequence for this record: every number in this section is a recorder quotation of
`build/app-launch.json`. The CPU sample read 765.625 ms against the same 300 s bound, and its twin's read
734.375 ms: the fourth and fifth samples, all five in the same parked category.

**The twin, and what it costs.** The push run at the same commit — `46246190538`, job `141293765118` — failed in the
same step with the same reading: `launch step parses: 290 lines, 1717 tokens`, `child cpu at the deadline: 734.375
ms`, `process created=True pid=8232`, 223,313 trace bytes, and a recorder notice 2,639 characters long that arrived
whole too. It is the most useful pair this record has, for two reasons. Run `46246190538` measured `PC5.exe` at
**152064 bytes with digest `5C616DD6165BFBB7`**, while run `46246196080` measured 152064 bytes with
`8008AB01B2982506`: one commit, two files. So a digest identifies an output and never a commit — this is the eleventh
measured build and the eleventh distinct digest, and eight of the ten runs were built from commits that touched no
`app/src` file at all. And the twin's trace opens with `Property HOST_RUNTIME_CONTRACT = 0x21e15c7c778` where the PR
run's is `0x2617d1ef188`. So what repeats is the **stopping point**, not the bytes: the record says "the same
223,313th byte ends the file in four processes", and a reader should not upgrade that into "the same trace", because
the file plainly is not the same. Two notices of equal length, one differing at offset 150 — the shape of a channel
finding and a determinism finding in one diff, which is why the comparison is worth doing before drawing any
conclusion from a size.

**The build, as ever.** Tenth `PC5.exe` on the PR run: 152064 bytes, digest `8008AB01B2982506`, run 46246196080;
its twin's eleventh: 152064 bytes, digest `5C616DD6165BFBB7`, run 46246190538; core 54 of 54 on both hosts.

## Run `46249003046`: the runtime was asked to write a log, and did not

Eleventh attempt, at `d96144e`, twin push run `46248998558`, PR job `141302651965`. The step grew to 336 lines and
ran: `launch step parses: 336 lines, 2007 tokens`, and the recorder's notice — 2,742 characters, the longest this
record has ever carried — arrived whole. Inside it is the first sentence any run has produced about the handover
itself:

> `CoreCLR's own startup log: 0 bytes, SDK/load-error lines: none, last: 'no log' — the runtime was never
> launched, so the wait is inside hostfxr`

and the twin said the same words. Two runners, two binaries, two processes, one answer, obtained the way the last run
said an answer had to be obtained: not by counting words in somebody else's log but by asking the component in
question to produce a file and checking whether it did.

**What that does and does not establish.** It is measured that **CoreCLR wrote nothing**. The record stops there.
Reading "wrote nothing" as "was never launched" needs the assumption that a retail `coreclr.dll` honours
`DOTNET_LogFile` when it starts, and that has never been tested here — no positive control has been run, and the
suspicion that release builds compile their logging machinery out is strong but is not a measurement. The second gap
is smaller and is my own: `0 bytes` is what the step files both when the file is absent and when it exists and is
empty, and the notice that distinguished them (`coreclr log: exists=…`) is one of the four tail notices this run lost
— so the disambiguator exists in the step and not in the record. Both readings keep PC5 unaccused: an unwritten log
and an empty one are equally far from a process that initialised, wrote nothing, and was parked for 300 s.

**The reproduction, which is now the strongest line in this record.** The trace was 223,313 bytes for the sixth run
running, and the SDK clause the step quotes from it is **byte-identical at 1,157 characters across five notices** —
run `46244990459`, run `46246196080` and its twin, and both runs of this pair. Five processes, five different
`PC5.exe` binaries, one unbroken self-description: `Probed deps dir and matched
'…Microsoft.WindowsAppRuntime.Bootstrap.Net.dll'`, `Adding tpa entry: … 1.6.0.0`, `Processing native/culture for deps
entry [Microsoft.WindowsAppSDK, 1.6.240829007, runtimes/win-x64/native/Microsoft.WindowsAppRuntime.Bootstrap .dll]`,
`Local path query … (skipped file existence check)`, `Probed deps dir and matched '…
Microsoft.WindowsAppRuntime.Bootstrap.dll'`, and the opening of `Property TRUSTED_PLATFORM_ASSEMBLIES`, cut where the
recorder's own 1,200-character budget runs out. Meanwhile `Property HOST_RUNTIME_CONTRACT` carries a different address
in each notice. So the loader's *account* is deterministic and its *addresses* are not, and the boundary this record
keeps pointing at — hostfxr finished, PC5 never started — is now drawn by two witnesses that agree, one of them the
absence of a file.

**The relabelled clause worked.** `host-trace lines mentioning 'managed': 8 (a loose count — it matches the host's
assembly-list dump, so it cannot say whether managed code ran), and `Microsoft.WinUI.dll` was in the list the host
handed the runtime: yes, last match: '…'` is the wording installed in the previous commit, and it is what executed:
the count is still printed, still 8, and is now printed as what it is. The TPA predicate, computed from the
assembly-list line alone, answered yes on both runs.

**The channel, and the design paying for itself.** Four notices from the end of the step were lost again — `coreclr
log:`, `corehost managed:`, `record self-check:` and `launch record written to …` — while a 2,742-character notice
from the next step arrived whole. That is `EXP-AM`'s pattern holding for a fifth pair of runs with no mechanism, and
it is precisely why the four facts above were not lost: each one is read out of `build/app-launch.json` by
`tools/app_evidence.py`, in a step that exits zero. A step that explains itself in annotations can be silenced; a step
that files its measurements cannot.

**The build, as ever.** Run `46249003046` measured `PC5.exe` at 152064 bytes, digest `8689DB46EDDDD07D`; its twin run
`46248998558` at the same 152064 bytes with digest `B678463ECE8294D5` — thirteen measured outputs, thirteen digests,
and nine of the eleven PR runs built from commits that touched no `app/src` file at all. Core suite 54 of 54 on both
hosts.


## Run `46251321443`: the module list said what the log could not — `coreclr.dll` is in the process

Twelfth attempt, at `91e4d36`, twin push run `46251317924`, PR job `141309972848`. Three instruments went in at
once and two of them answered; the third exposed a way its own reporting could mislead. The step is 559 lines and
parses (`launch step parses: 559 lines, 3573 tokens`), the recorder's notice is over 3,000 characters — the longest
yet — and it arrived whole, carrying this:

> `the module snapshot taken from outside the child at its deadline: coreclr=yes hostfxr=yes hostpolicy=yes
> WindowsAppRuntime=yes total=42 status=ok`

and the twin reported the same line, the same 42 modules and the same four flags.

**What that settles.** The startup log's answer — `state=absent bytes=0` — could not distinguish "the runtime was
never launched" from "the runtime does not log", so it was load-bearing on an uncalibrated assumption. The module
list is not: enumerating a process's loaded images asks nothing of the code inside it, and the enumeration happens
in the parent, which is not the thing under test. `hostfxr.dll`, `hostpolicy.dll`, `coreclr.dll` and a Windows App
SDK module are **mapped into `PC5.exe`'s address space on two runners**, and `status=ok` says the collector read
them rather than failing to. So the boundary this branch has been pushing inward moves again, in a direction no
reading of the log could have shown: the failure is at or after CoreCLR's initialisation, with the SDK's native
side already present in the process. `proven: loaded` and `unknown: initialised` are separate rows of
`startup_sequence`, because a mapped image is not an executing runtime and this record has paid for that
distinction before.

**The sequence, written down at last.** `record.json` now carries `startup_sequence`: twelve stages from process
creation to clean shutdown, each naming the record key that decides it, with a verdict of `proven`, `unknown`, `not
reached on the evidence available`, or `no`. Seven are `proven`, and six of those seven are measurement where they
used to be inference: process creation, executable image mapping, hostfxr, framework and TPA resolution, hostpolicy,
the `coreclr.dll` load, and a Windows App SDK native module. Three are `unknown` — `coreclr` initialisation, the
managed entry point, and the window — one is `not reached on the evidence available` (application initialisation,
which is PC5's own silence and a finding rather than a mystery), and one is `no`: clean shutdown, because the wait
expired and the child was killed.

**The control, which failed in a way that could not be read.** Instrument A was meant to calibrate the logging
probe, and its notice said only `managed-entry marker not looked, so DOTNET_LogFile on this runtime is unknown`.
That is *correct* — the control did not establish a managed entry — and *useless*, because `control_project_build`,
`control_exit` and `control_stderr`, which say whether `dotnet build` failed or the process failed to start or the
marker was printed and never matched, were filed in the record and never printed. An instrument that cannot report
its own failure is indistinguishable from a subject that did nothing: the same defect class as a step whose tail is
lost, seen from the other end. The notice now leads with `built=<status> exit=<code>` and a test pins it, so the
next run either says `failed exit=1` — a build problem, and a 40-line project with no packages to have one — or
`ok` with `marker yes`, which would make the startup log `void` on a retail runtime and retire it honestly.

**What was reproduced, and what was not.** Eight runs at 223,313 trace bytes; nine CPU samples in one parked
category, 62.5 ms to 812.5 ms against the same 300 s bound; nine reported process creations (this pair:
`pid=1332`, twin `pid=9180`). The module list is the only *reproduced* new fact in the pair, and it is the one that
changed the diagnosis. The binaries differ as ever: run `46251321443` reports `PC5.exe: 152064 bytes, sha256
10BFFFF61E21AE3D` and its twin `46251317924` reports 152064 bytes with `B7A77DC6458A0B68` — fifteen measured
outputs, fifteen digests, and three consecutive commits each building the same source into two different files.

**The channel, unchanged and unanswered.** The two new tail notices — `coreclr log:` and `instrument control:` —
were lost again, while a 3,011-character notice from the *next* step arrived whole and the hashing step's notices
delivered. The loss is still not length, not position in the job and not a step boundary: it is the last few `Say`
calls of a step that goes on to exit 1, on a fifth run pair, for a reason nobody has established (`EXP-AM`). Nothing
here depends on it, because every figure in this section is the recorder quoting `build/app-launch.json`.

## Run `46253068873`: the names behind the flags, and a control that never compiled

Thirteenth attempt, at `0a97dc0`, twin push run `46253062810`, PR job `141315456495`. This is the run §52's
`## Next` asked for, and both of its answers came back — one useful, one embarrassing.

> `the module snapshot taken from outside the child at its deadline: coreclr=yes hostfxr=yes hostpolicy=yes
> WindowsAppRuntime=yes total=42 status=ok, loaded=hostfxr.dll,hostpolicy.dll,coreclr.dll,clrjit.dll,
> sdk=Microsoft.WindowsAppRuntime.Bootstrap.Net.dll,Microsoft.WindowsAppRuntime.Bootstrap.dll`

and the control's own verdict, which had been filed and unprinted a run earlier:

> `the positive control: built=failed exit=1 exit=not run, managed-entry marker not looked, so DOTNET_LogFile on
> this runtime is unknown`

**What the names undo, honestly.** §52 read `WindowsAppRuntime=yes` as "the SDK's native side is reached", and the
names say why that was too kind: the only two Windows App SDK modules in the child are the **bootstrap shims**, and
`hostpolicy` maps the native dependencies named in `deps.json` *before any managed code runs* — the trace shows it
doing exactly that (`Processing native/culture for deps entry [Microsoft.WindowsAppSDK, 1.6.240829007,
runtimes/win-x64/native/Microsoft.WindowsAppRuntime.Bootstrap.dll]`). So the flag records what the host resolved,
not what PC5 did. It is *not* evidence that `Microsoft.WindowsAppRuntime.dll` or `Microsoft.UI.Xaml.dll` are absent
from the process either, because the patterns that produced this list never looked for them by name: an absence
from a list is bounded by what the list asked for, which is the rule this branch keeps having to re-learn. The
instrument now asks — `child_modules_entry_assembly` for `pc5.dll`, `child_modules_winui_mapped` for the WinUI
assemblies, `child_modules_entry_names` for the anchored whole list — and a mapped entry assembly is a different
kind of fact from a mapped dependency: the runtime opens `PC5.dll` to go looking for an entry point, and
`Microsoft.WinUI.dll` only maps once managed code asks for a WinUI type.

**The control, which failed for a reason inside this repository.** `built=failed exit=1` is the sentence the
notice was rewritten to print, and it converted "the control found nothing" into something fixable: the fixture
could not compile. Its first version used top-level statements under a file-scoped namespace (CS8803) and named
`RuntimeInformation` without `System.Runtime.InteropServices` (CS0103). No gate on this host could have caught
that, because this host has no C# compiler at all — the same asymmetry that let the backtick-quoted pattern list
through, found again one layer down, in a file whose only job was to calibrate the other instruments. It is now an
explicit `internal static class Program` with an explicit `Main`, every `using` written out,
`<ImplicitUsings>disable</ImplicitUsings>`, and a test that reads the fixture's source: namespace shape, entry
point, brace and bracket balance, and every BCL type it names against the `using` that would import it.

**The notice's own second defect.** `built=failed exit=1 exit=not run` prints two exit codes under one word, where
the first is the build's and the second is the process's; and the build's actual words, filed by the step as
`control_build_tail`, reached nobody. Both are fixed the way the first was: the clause reads `built=… run-exit=…`
and appends `the build's own words: …` whenever the build did not say `ok`, and a record whose instrument failed
without its tail on file is audited as incomplete, because an instrument that reports a failure it cannot explain
has told the reader nothing about why it failed.

**Reproduction and its limits.** 42 modules, the same four flags and the same two name lists on two runners — the
module witness has now reproduced twice and is the most reliable thing in this record. `child cpu at the deadline:
468.75 ms` (twin `937.5 ms`), the tenth and eleventh samples in the parked category, against the same 300 s bound
and `process created=True pid=8652` (twin `pid=8988`); 223,313 trace bytes for a ninth run; `launch step parses:
570 lines, 3657 tokens`; `152064` bytes of `PC5.exe` with `sha256 2AACDB3AA43A6CCF` on run `46253068873`, and the
same size with `sha256 DCD12F2EA62AB46F` on twin `46253062810` — seventeen measured outputs of one input. `args: --diagnostics` is visible
in the tail again, with `app: D:\a\PC5\PC5\app\src\PC5.App\bin\x64\Release\net8.0-windows10.0.19041.0\
win-x64\PC5.dll` beside it, so the file the runtime was handed to enter is named in the host's own words.

**One thing this run did not settle, recorded so it stays unsettled.** The `build` workflow's PR run `46253068857`
at this same commit was **cancelled** in its gate step (`Verify, test and stage the release assets`) while its twin
push run `46253062852` passed. A cancelled run is no answer in either direction, so the green suite this pair
rests on is the twin's; the cancellation is written down and not explained, and the local figures below come from
this checkout rather than from either runner.

**Counts.** `Ran 1504 tests OK (skipped=148)` locally; core 54 of 54 on both hosts, as the recorder's notice says.
No launch observed, no marker, no window, no guest; ceiling `application-builds (E1)`.

## Run `46256975019`: the control entered managed code and wrote nothing, and the child had opened `PC5.dll`

Fourteenth attempt, at `a9c8a7c`, twin push run `46256970107`, PR job `141327678457`. The fixed fixture and the
opened-assembly list shipped together and both answered on both runners, which ended two readings at once.

> `the positive control: built=ok run-exit=0, managed-entry marker yes, so DOTNET_LogFile on this runtime is void`

> `what the child had opened: entry-assembly=yes winui=no names=PC5.dll`

**The first sentence retires an instrument.** The control built, started, printed its marker from managed code and
exited 0 with `DOTNET_LogFile` and `DOTNET_LogLevel=3` set in its own environment — and no CoreCLR startup log
appeared, from inside the process or from outside it. A retail `coreclr.dll` does not honour that variable at all.
So the startup log, which §50 built and §51 spent a run calibrating, is not a weak witness that has been saying
"nothing yet": it is a witness that *cannot* speak, and every `state=absent bytes=0` in this record — six of them —
is a fact about the instrument and no fact about PC5 or the runtime. That is a stronger statement than §52's
"superseded", and it is only available because the calibration ran: the module list contradicted the log's
*reading*, and the control proved the log's *capability*. The recorder now prints the retirement beside the
observation whenever the control says `void`, and prints the old reading only while the control has not spoken —
`LaunchRecordTests` pins both halves, because the sentence that survives a refuted instrument is the sentence a
later reader mistakes for evidence.

**The second sentence moves the boundary into PC5's own path.** `PC5.dll` is mapped in the child. `Microsoft.WinUI.dll`,
`Microsoft.UI.Xaml.dll` and `PC5.Core.dll` are not, and this time the absence means something, because the pattern
asked for those whole names: `^(pc5|pc5\.core|microsoft\.winui|microsoft\.ui\.xaml|microsoft\.windowsappruntime)\.dll$`.
Opening the entry assembly is what `coreclr_execute_assembly` does, and the host reaches that call only after
`coreclr_initialize` has returned, so `startup_sequence` now carries `coreclr initialisation` as `proven` on the
strength of a load rather than of the log that was supposed to show it. What is *not* proven is that `Main`
executed: a mapped file is not a running thread, and `managed entry point reached` stays `unknown` beside a `proven`
row two lines above it — which is the shape this table exists to keep.

**So the diagnosis this branch has been carrying is wrong in a specific, useful direction.** "The failure is above
PC5, in the Windows App SDK bootstrap on a session with no desktop" required the stop to come before managed code.
The runtime initialised, the entry assembly was opened, and no WinUI type was ever resolved: the interval is
*between* those two, inside the path PC5's own generated startup walks before it needs a WinUI type. That is not
yet a cause, and it must not be read as one — what it rules out is hostfxr, and what it leaves standing is a
process that began managed startup and got stuck, silent, parked at 703.125 ms of CPU against a 300 s wait.

**The hypothesis that fits all of it, and the instrument for it.** A managed executable that throws on the way into
`Main` on a session with no desktop does not always die: Windows Error Reporting can hold it, and the dialog
belongs to `WerFault`, so PC5's own stdout, stderr and log stay empty forever and the process neither exits nor
advances. That explains the shape of all fourteen attempts — created, parked, silent, killed by us. Nothing on
this step could see it, so instrument D was added in the same commit as this reading: at the deadline, before the
kill, the child's own `MainWindowTitle` and every titled top-level window in the session, filed with
`host_window_status` so `count=0` (nobody to wait on) and `not attempted` (nobody looked) stay different findings.
If the list comes back empty, the dialog hypothesis dies too and the next instrument is the runtime's own crash
dump (`DOTNET_DbgEnableMiniDump`, `DOTNET_DbgMiniDumpType`, `DOTNET_DbgMiniDumpName`), which is honoured on retail
where `DOTNET_LogFile` is not, and which would show the managed stack `dotnet-dump` can read.

**Reproduction and numbers.** Both answers came back identical on two runners and two processes: 42 modules, the
same opened-assembly verdict, `void` logging. `child cpu at the deadline: 703.125 ms`, twin `718.75 ms` (samples
twelve and thirteen, still the parked category); `process created=True pid=1312`, twin `pid=1616`; `launch step
parses: 589 lines, 3764 tokens`; 223,313 trace bytes for a tenth run; the recorder's notice 3,245 characters; and
`152064` bytes of `PC5.exe` with `sha256 24B55575799991D4` on run `46256975019` against `D4BE6C1FFF102694` on twin
`46256970107` — nineteen measured outputs of one input, nineteen digests, the last five PR/push pairs each building
the same commit into two files.

**Counts.** `Ran 1509 tests OK (skipped=148)` locally; core 54 of 54 on both hosts, per the recorder's notice. No
launch observed, no marker from PC5, no window, no guest; ceiling `application-builds (E1)`.

## Run `46258872821`: the child was sitting in a box that says it could not be started

Fifteenth attempt, at `3b73570`, twin push run `46258868620`, PR job `141333706517`. Instrument D shipped to test
one hypothesis — that a Windows Error Reporting dialog was holding the process — and it came back with something
better and different:

> `what was on screen at that instant: status=ok count=1 child-window='PC5.exe - This application could not be
> started' windows='WindowsTerminal = C:\ProgramData\GitHub\HostedComputeAgent\hosted-compute-agent'`

word for word on both runners.

**What that retires.** Fifteen attempts have been read as a startup that got somewhere and stopped: hostfxr, then
the handover, then initialisation, then "inside PC5's own managed path" one run ago. None of those readings can
survive the child owning a titled modal box that says the application could not be started. The process was not
proceeding slowly; it was **refused and parked in a message nobody could read** — which is the whole explanation
for the shape every run has had: created, 453.125 ms to 937.5 ms of CPU against a 300 s wait, no stdout, no
stderr, no log, no exit code, killed by us. The record's `startup_sequence` now carries the box as `proven` and
keeps `the application's own window shown` at `unknown`, because a window owned by the process is the *opposite*
of a composed window, and `window_shown` stays false in the record while this row is true.

**What it does not settle, and why nothing is claimed.** The caption is the process name plus one sentence; who
wrote it is not in it. An apphost that cannot start the app shows exactly such a box, and so can other failure
paths around a GUI-subsystem executable. Windows Error Reporting is ruled out — the window belongs to `PC5.exe`,
and the session's only other titled window is the agent's own terminal — but "the apphost said it" is a
hypothesis, not a finding, and §53's lesson holds: a later-looking string is not a promotion.

**The instrument that answers it, in the same commit.** `dotnet <dir>/PC5.dll --diagnostics`: the same assembly,
the same hostfxr and hostpolicy, no apphost in front, stdout and stderr read as tasks, bounded at 120 s, killed as
`no answer in 120 s` if it parks and its pipes deliberately left unread so a stuck route cannot deadlock the step.
`dotnet_route_status/_exit/_marker/_stdout/_stderr` are filed and the notice prints them, because the step already
knows what happened to fields that only the record keeps. Three readings and all of them actionable: **stderr text**
naming a missing framework or a config problem is the blocker in the host's own words, and the fix moves to
`app/`'s `RuntimeFrameworkVersion`/`WindowsAppSDK` dependency wiring; **`self-check marker=yes` with exit 0** means
PC5 runs when it is not asked to wear an apphost, and the fix moves to packaging; **`no answer in 120 s`** clears
the apphost and sends the search to the runtime's own error path. `no dotnet on PATH` and
`no managed entry assembly beside the apphost` are filed as defects of the instrument, in its own status field, so
this instrument cannot fail the way its predecessor did.

**Retired, and seen retiring.** The notice also carried §54's consequence for the first time: `CoreCLR's own
startup log: state=absent bytes=0 … — and the control has shown this runtime ignores DOTNET_LogFile, so an absent
log here is a property of the instrument and no evidence about the runtime`. The sentence changed because the
control spoke, and the field it describes is still filed unchanged: a retirement removes a reading, never an
observation.

**Numbers, reproduced where they were.** 42 modules and `what the child had opened: entry-assembly=yes winui=no
names=PC5.dll` again on both runners; `host_window_status=ok`, `count=1`; `child cpu at the deadline: 453.125 ms`
(twin `562.5 ms`); `process created=True pid=9472` (twin `pid=8468`); `launch step parses: 624 lines, 3979 tokens`;
223,313 trace bytes for an eleventh run; notices 3,536 and 3,534 characters; run `46258872821` measured `152064`
bytes of `PC5.exe` at `sha256 46AE823206577263`, against `9649355241923889` on twin `46258868620` — twenty-one
measured outputs of one input, twenty-one digests.

**One thing this turn owes the record about itself.** Two of its edits consumed their own anchors: the first
deleted `test_the_launch_step_cannot_claim_a_window`, the second deleted the case that had just been added to
police deletions while adding another case in its place, so the *count* stayed correct and only the names gave it
away. Both were restored, and `gates_added` now carries `case_names` for every launch gate with set equality
checked in `LaunchEvidenceTests` — an invariant a compensating error cannot cancel. Verified locally:
`Ran 1511 tests OK (skipped=148)`, `make check` green. No launch observed, no marker from PC5, no application
window, no guest; ceiling `application-builds (E1)`.


---

## Run `46260500831` at `f15adfe` — the route answered, and it cleared the suspect instead of naming one

The sentence this branch asked for arrived, and it arrived as a refusal to say anything:

> the same assembly through `dotnet` instead of the apphost: status=no answer in 120 s exit=not run self-check
> marker=not looked

and beneath it, unchanged from the run before, with the new label the tool now adds on its own:

> what was on screen at that instant: status=ok count=1 child-window='PC5.exe - This application could not be
> started' (a box, not the application's window)

Instrument E did what it was built to do. `dotnet <dir>/PC5.dll --diagnostics` means *the same managed entry
assembly, the same directory, the same hostfxr and hostpolicy and `Microsoft.WindowsAppSDK`, and no native header
in front of it*; the bounded `WaitForExit(120000)` was resolved before the pipes were read, so `no answer in 120 s`
is a parked process and not a deadlock of my own making; the answer is identical on twin `46260496864`, down to the
`578.125 ms` of CPU each runner reports for the apphost child. Of the three readings filed in
`mechanism.route_instrument.reading` before this ran, the third is the one that came true.

**What that costs, stated plainly because it is the useful part.** Last week's comfortable story was that
`This application could not be started` is the apphost's verdict about a bundle it cannot launch, and that the fix
therefore lives in `app/`'s framework and deployment wiring. A process with no apphost parks in exactly the same
place and produces even less, so that story is dead: the caption and the silent route are one event seen from two
sides, the sentence describes a refusal to finish rather than a verdict about packaging, and the fix list is empty
by rule until something names a frame. Nothing here says the apphost is *innocent* in the engineering sense — an
apphost that cannot find a framework is still a bug — only that this evidence cannot see the difference, because
the difference stopped mattering at the second an apphostless process did the same thing.

Two honesty notes about this run's own reporting, because both are places a reader could go wrong:

* `(a box, not the application's window)` is the *tool* speaking. The record said last turn that labelling the
  caption was the next commit's job; it shipped in `f15adfe`, so the annotation no longer leaves the word `window`
  in front of anyone who has not opened `record.json`.
* `dotnet_route_stdout_chars` and `_stderr_chars` are `not read`, and the notice carries no `stderr:` clause. The
  route's pipes are abandoned by design once the wait expires, so nothing in this record claims the route printed
  nothing — only that nothing was read from it. An instrument's silence is that instrument's silence, which is the
  lesson instrument B paid six runs for.

Measurements as reported: `process created=True pid=1988 exit= timedOut=True` (twin `pid=3272`), `child cpu at the
deadline: 578.125 ms` on both, `launch step parses: 679 lines, 4319 tokens` for the step as committed at `f15adfe`,
the control `built=ok run-exit=0, managed-entry marker yes, so DOTNET_LogFile on this runtime is void`, the child's
snapshot `entry-assembly=yes winui=no names=PC5.dll` over 42 modules, 223,313 trace bytes for a thirteenth run, and
run `46260500831` measuring `152064` bytes of `PC5.exe` at `sha256 BB7370EB50CD5116` against `1DA42B92C8825A80` on
its twin — twenty-three measured outputs of one input, twenty-three digests, and the paragraph that sentence keeps
is that every run since has produced a fresh digest while producing byte-identical *behaviour*.

**What is left is one question, and it is the one this step cannot answer by construction:** *where* is that process
parked? No field on this launch step can read a managed stack out of a live process. The next commit therefore ships
one instrument and calibrates it in the same run it ships in, and the ceiling does not move before it reports.

## Run `46263647769` at `b751999` — the child's stack names the call, and `managed entry point reached` is proven

For the first time this branch has a sentence from inside the parked process rather than about it:

> managed stacks: control frame-lines=5, parked child status=reported frame-lines=3, parked route
> status=reported frame-lines=3; child top: 'Microsoft.WindowsAppRuntime.Bootstrap.Net!Microsoft.Windows.
> ApplicationModel.DynamicDependency.Bootstrap.TryInitialize(unsigned int32,class System.String,value class
> Microsoft.Windows.ApplicationModel.DynamicDependency.PackageVersion,value class I…'

and on twin `46263642577`, the same three frame-lines and the same top frame, with `control frame-lines=3`.

**The calibration held, which is what makes the rest of it evidence.** The control's own managed stack was read by
the same tool in the same step on both runners — 5 and 3 frame-lines — so when the child reports 3 and the route
reports 3, those are measurements, not instrument silence. That is the whole reason instrument F shipped with its
calibration in the same commit, and it is the difference between this reading and the nine runs of `absent` that
instrument B produced.

**Two claims move on this one sentence.**

* `managed entry point reached` goes from `unknown` to **proven** in `startup_sequence`. A managed frame belonging
  to `Microsoft.WindowsAppRuntime.Bootstrap.Net.dll` can only be on the child's stack if coreclr executed managed
  code in PC5's process. Phrased as the task asks it: *yes, the managed runtime is entered* — and it is entered
  often enough to be sitting in PC5's own startup call when the deadline arrives.
* The wait has a **place**: the Windows App SDK's *dynamic dependency bootstrap* — `Bootstrap.TryInitialize`, the
  managed wrapper that asks the host to resolve and activate a `Microsoft.WindowsAppSDK` framework package for an
  unpackaged process. §9 asked what `hostfxr` was attempting on the SDK's behalf; the answer is no longer inferred
  from a module list (`WindowsAppRuntime=yes`, `winui=no`) but read off the thread, and it explains why stage 11 —
  *a WinUI type resolved* — has never been reached: the process has not got past the call before it.

**What it does not say, and is not allowed to say.** A frame is a *where*. `TryInitialize` could be blocked on a
cross-process call, waiting on a modal loop of its own, or spinning; nothing in this run distinguishes those, and
the error the call would have reported is still unread. The claim `the bootstrapper is the cause` is filed in
`claims_kept_apart` as **insufficient for any fix**, which is why `blockers[1]` says no change to `app/`'s SDK
wiring is justified until the two sentences below arrive. The apphostless route parks in the same frame count
without a box, so the box's ownership — bootstrapper, apphost, or runtime — is still open too.

**The channel cost this run, which is worth its own paragraph.** The step printed 34 `Say` lines and the job
carried 30 annotations: instrument F's four readings were *dropped*, and the tool's single composed notice arrived
cut at 4,092 characters, mid-word, inside the frame text — the newest reading was the one that almost did not
land. Nothing was lost from the payload, so nothing was lost from the record; what was lost was the sentence a
reader sees. So the notice is now part of an instrument's definition: `tools/app_evidence.py` leads with the stack
and dialog sentences, spends its longest remaining budget on the host trace tail (a length earned by run
`46242258185`, which lost a path to a 300-character cap) and trims the clauses that have been read for ten runs,
and it prints `notice cut at 4000 characters` with a pointer to the payload instead of letting the channel do the
cutting silently. `LaunchRecordTests::test_the_notice_fits_the_channel_that_carries_it` pads every long field past
any sane budget and asserts both tops are still present under the limit — and `mechanism.notice_channel` files the
caps themselves, so no future instrument is designed against an imagined transport.

**What ships in the same commit as this filing, because the next question is already known.** *Instrument G* reads
the box's body: at the same deadline, from the handle the caption was read from, `Add-Type` exposes `GetWindow`,
`GetWindowText` and `GetWindowTextLength`, and the dialog's child controls are walked with `GW_CHILD` then
`GW_HWNDNEXT` under a 12-step guard — no enumeration callback, because a delegate is the part this host cannot
marshal. Filed as `dialog_body_status`, `dialog_child_count`, `dialog_body_texts`, and printed as
`the box's own words:` immediately after the frame sentence. Its four readings are pre-registered in
`mechanism.dialog_body`, including the one that matters most for not repeating instrument B: an
`access failure:` from a reader that could not be built is filed as a broken instrument, and an
`ok` with no readable text is filed as a finding about the controls — never as "the box said nothing".

Measurements as reported: `process created=True pid=8256 exit= timedOut=True` (twin `pid=5920`), `child cpu at
the deadline: 671.875 ms` on both, `launch step parses: 754 lines, 4830 tokens`, the module snapshot at 42 modules
`coreclr=yes hostfxr=yes hostpolicy=yes WindowsAppRuntime=yes` with `entry-assembly=yes winui=no names=PC5.dll`,
the control `built=ok run-exit=0, managed-entry marker yes`, 223,313 trace bytes for a fourteenth run, and run
`46263647769` measuring `152064` bytes of `PC5.exe` at `sha256 AAD030BBCDDAD724` against `3B7BCB3D39D4DB4E` on its
twin — twenty-five measured outputs of one input, twenty-five digests, and now two runs in which that differing
output produced an identical stack.

## Run `46265659235` at `75b1eb8` — the box asks a question, and that is the cause

Instrument G read the dialog's controls at the same deadline, and both runners printed the same four of them:

> the box's own words: '&Yes | &No | This application requires the Windows App Runtime\n    Version 1.6\n
>     (MSIX package version >= 6000.242.101.0)\n\nDo you want to install a compatible Windows App Runtime now?'
> (from 4 controls under that window)

and the stack, now that the notice leads with it, came through whole — for the apphost child *and*, line for line,
for the apphostless route:

> managed stacks: control frame-lines=1, parked child status=reported frame-lines=3, parked route
> status=reported frame-lines=3; child top: 'Microsoft.WindowsAppRuntime.Bootstrap.Net!Microsoft.Windows.
> ApplicationModel.DynamicDependency.Bootstrap.TryInitialize(unsigned int32,class System.String,value class
> Microsoft.Windows.ApplicationModel.DynamicDependency.PackageVersion,value class InitializeOptions,int32&) ;;
> PC5!Microsoft.Windows.ApplicationModel.DynamicDependency.BootstrapCS.AutoInitialize.AccessWindowsAppSDK() ;;
> PC5!<Module>.cctor()'

**That is the answer to the question this record has been asking since its first line.** Nineteen 300-second waits
were not a runtime proceeding slowly, not a crash, and not a log misplaced: a framework-dependent unpackaged
`PC5.exe` needs the Windows App Runtime *package* registered on the machine, the hosted runner has nothing at or
above `6000.242.101.0`, and the Windows App SDK bootstrapper's remedy is a Yes/No question addressed to a person.
On a session with no desktop and nobody to click, the process simply waits — with no stdout, because the question
is asked from a module initializer, before `Main`, and with no exit code, because nothing has failed yet. Every
oddity this branch catalogued has a place in that sentence: the missing log, the 42 modules with no WinUI among
them, the ~500–900 ms of CPU, the box titled `PC5.exe - This application could not be started`.

**The two frames under the bootstrap call belong to this repository's own assembly.** `PC5!<Module>.cctor()` and
`PC5!…BootstrapCS.AutoInitialize.AccessWindowsAppSDK()` are the SDK's *auto-initializer* compiled into `PC5.dll`:
the application never calls `TryInitialize` itself, which is why the call happens earlier than any code PC5 owns
and why no self-check line could ever have been written before it. `record.json`'s `startup_sequence` gains a
seventeenth row — *the Windows App Runtime package the bootstrapper requires is registered on the host* — verdict
`no`, and it is the first row in that list that the host itself declared.

**What this commit changes, and why that is the smallest thing.** `WindowsAppSDKSelfContained`, set to `true`, in
`app/src/PC5.App/PC5.App.csproj`: the SDK's documented deployment mode for an
application that carries the runtime in its own output instead of resolving a registered package — and, because
the auto-initializer is the framework-dependent path, the mode that makes the question stop being asked. No
version moves (`Microsoft.WindowsAppSDK 1.6.2` is the pin restore has verified since run `46110354254`), no
package family or identity is introduced, `PC5.Core` is untouched, and `WindowsPackageType=None` stays, so the
deliverable is still the unpackaged `PC5.exe` this milestone names. The project file carries the dialog's sentence
and both run ids in its comment, in this repository's house rule for a property change, and
`LaunchEvidenceTests::test_the_application_carries_the_runtime_the_box_asked_to_install` refuses the property
without that evidence and refuses any identity change beside it.

**What is *not* claimed.** That the fix works. Self-contained deployment has its own requirements — the runtime
assets have to land in the output — and this host cannot build or run `PC5.exe`, so the correction ships with its
measurement already wired: the re-run is judged by `child_stack_top` no longer naming `Bootstrap.TryInitialize`,
by `dialog_body_texts` having no prompt to hold, and by `pc5.selfcheck.result ok` appearing in a log under
`PC5_HOME`. If the prompt survives, the property is wrong or insufficient and the comment gets rewritten against
new evidence rather than widened; if the *build* breaks first, the record files the compiler's own sentence before
anyone concludes anything.

Measurements as reported: `process created=True pid=1492 exit= timedOut=True` (twin `pid=3400`), `child cpu at
the deadline: 718.75 ms` on both, notices 3,929 and 3,930 characters each still carrying `notice cut at 4000
characters` for their *tails* while the two leading clauses survived intact, `launch step parses: 795 lines, 5086
tokens`, 223,313 trace bytes for a fifteenth run, and run `46265659235` measuring `152064` bytes of `PC5.exe` at
`sha256 8A6A49B25C2F8E21` against `44C0107F92D242A2` on twin `46265655032` — twenty-seven measured outputs of one
input, twenty-seven digests, and two of them now sharing a stack, a dialog and a frame count.

One caution the record keeps on purpose: the calibration was thinner this run (`control frame-lines=1`, against 5
on the run before). Non-zero is still the condition the retirement rule checks, so the readings stand — but a
control that sees one frame is a reader close to seeing none, and if the next run returns `0` the frame evidence
above has to be re-earned, not assumed.

## Run `46267691162` at `6717b91` — the application answered, and the ceiling stayed where the ladder puts it

The correction ran, and these are the four lines that decide what it proved:

> `process created=True pid=5324 exit=0 timedOut=False`

> `marker: 2026-11-29T13:32:49.3394266+00:00 INFO  [selfcheck] pc5.selfcheck.result ok`

> `the box's own words: the reader could not look (None)` — and, in the same notice,
> `record audit incomplete: the step measured no cpu_at_deadline`

**What changed, and how big the change is.** `WindowsAppSDKSelfContained` is `true`, so the executable carries the
runtime it used to ask the host to install, and the artifact shows it: the `152064` bytes every earlier run
reported became `280576`, at `sha256 D53A0E9BAA3722C1` on run `46267691162` and `326887DFDB578C76` on twin push run
`46267684511`, which answered the same way at `13:32:48.8309264` with `pid=6436` and `control frame-lines=3`.
Instruments D and G are the deadline's instruments, and a child that exits in milliseconds leaves no deadline to
sample: the sweep never ran, so *no box was witnessed* rather than a box was seen to be empty, and the stack
reader filed `not taken` instead of reporting an empty stack. The prompt's absence is therefore inferred from the
exit — from `exit=0` arriving at all, where nineteen runs produced no exit code whatever — and not observed. That
is the weaker claim and the true one, and it is still the finding this branch could not have made from any of the
nineteen earlier runs: all nineteen were the question, and this one is not.

**Three stages move, and they move on PC5's words rather than on inference.** `application initialization` is
`proven` by the marker line itself, written by the application into
`D:\a\PC5\PC5\build\pc5-home\logs\pc5.log` — the `PC5_HOME` the step set, which is the path the log
instrument was rebuilt around and had never produced. `a WinUI type resolved` is `proven` by behaviour: all
fourteen self-check lines read the composed application (settings store, engine claim, status ceiling), and none
of that is reachable without the projection resolving; the `winui=no` flag fifteen runs reported was the
bootstrapper's question, not a missing dependency. `clean shutdown` is `proven` by `exit=0` twice where nineteen
earlier runs had `exit=` with nothing after it — the blank was always the wait, never the crash. `where the parked
process waits` stops applying, and the row that says so is kept rather than deleted.

**The claim this section made, and now corrects.** The `## Next` this file carried read: *"the ceiling moves to
`launch-observed (E2)` on that line and on nothing else."* The line arrived, and the ceiling did not move, because
the sentence was wrong about the ladder and not about the evidence: `docs/PRODUCT_VISION.md` section 5 fixes `E2`
as *a generic guest boots*, no guest booted here, and PC5's own log printed
`build ceiling ApplicationBuilds; version 1.0.0+d98256a409bfd3dcf0767868cb1cd5ed55065d54` on the run in which it
first ran. `record.json` files that refusal as `ceiling_refused`, quoting the application as the authority and
`Contracts.cs` as the code behind it, because a pre-registered claim that turns out to overreach is corrected in
place — it is not quietly dropped and it is not honoured.

**The step is still red, and the fault is the record's, not the application's.** The only failure left in
`Launch PC5.exe headlessly and read its own verdict` is the audit clause above: `cpu_at_deadline` is sampled *at
the deadline*, and a child that answers has no deadline, so the audit demanded a measurement only a park can give
and called the first verified launch an incomplete record. Fixed in this commit, narrowly: the waiver covers that
one field and only when the child exited rather than timed out, so `bytes`, `sha256`, `exe`, `log` and
`child_modules_status` stay compulsory and a parked run's blank stays a defect — `LaunchRecordTests` pins the
parked case as failing, which is the half that keeps this from being a way to make the error go away. The step also
states how far its tail got — `launch step state: started=… exit=… timedOut=… initialized=… marker-chars=…
record=…` — carried on the `record self-check:` notice it already writes rather than on one of its own, because
the job's channel is 30 annotations deep and run `46240557562` lost the readings in the middle.

**The `(None)` was instrument G's own gap, and it is the third time this branch has had to fix an instrument's
silence.** The reader's states were initialised inside the branch only a parked child enters, so a run that
answered reached the record as a JSON null and was reported as a reader that could not look. The states are hoisted
into the step's unconditional prologue, every filed value is cast to a string, and the recorder now says *"no
dialog was open at the deadline, because the child answered instead of parking"*. An absence is a finding only when
the instrument is known to have been able to see it — the lesson instrument B was retired for teaching, applied
one instrument later.

**Measurements as reported.** Both runners: `launch step parses: 795 lines, 5086 tokens`, the same figures as run
`46265659235` — the step's *parse* is unchanged while its *answer* is not, which is what a fix in `app/` looks like
from this side; the `launch record:` notice is 453 characters on both hosts and arrived whole for the first time in
this record (no `notice cut` clause, because there was no dialog body and no stack to print) over a log tail of
2,235 characters carrying sixteen entries, fourteen of them `[selfcheck]`:
`log-open`, `settings-valid`, `engine-is-the-shipped-backend`, `ceiling-declared-before-use: declared
GenericGuest`, `status-carries-its-own-claim: state=NotInitialized level=ApplicationBuilds`, `no-guest-was-started`
and `findings-answer: 8 finding(s), unestablished: 3`. The state line this section quotes next is not from these
runs — it is added by the same correction and first appears on the re-run.
`LaunchEvidenceTests` is 26 cases, the tool's `LaunchRecordTests` 31, both recomputed from the tree by the
self-counting gate.

Twenty PR runs, twenty-one reported creations, a verified headless launch repeated at a second commit, one cause named by the host and then
removed by one property, one dialog absence, one audit that failed a run for a measurement only a park can give and
was corrected without lowering its floor, and one ceiling that did not move because the ladder says it may not. No
window observed, no guest of any kind, no shipped package; the ceiling stays `application-builds (E1)`.

## Runs `46271956955` and `46271947545` at `1b964ee` — the audit floor held, and the channel lost the answer

The commit that filed the verified launch also narrowed the audit, and the second pair of runs is where both
consequences show up. `launch record: verified` on both hosts, `process created=True pid=8068 exit=0
timedOut=False` (twin `pid=1776`), the marker line again —
`2026-11-29T14:19:56.8616866+00:00 INFO  [selfcheck] pc5.selfcheck.result ok` (twin `14:20:28.8589410`) — and no
`record audit incomplete` clause anywhere in the notice. That absence is the fix working: `cpu_at_deadline` is no
longer demanded of a run that never reached a deadline, while a parked run's blank stays the defect it was, which
is the half `LaunchRecordTests` holds.

**And the step is still red, with no sentence to say why.** The whole job annotation set for the launch step is:
`candidate:`, `start threw:`, `pipe read threw:`, `process created=…`, `child stderr:`, `child stdout chars:`,
`application log … exists=True`, `log tail:`, `marker:` — and then `Process completed with exit code 1.` Nothing
after the marker arrived: not `corehost trace`, not the stacks, not `record self-check:`, not `launch verdict:`.
Thirty is the channel's depth and this step asks it for more, so the decisive sentences are the ones lost, exactly
as at run `46240557562`. The record can therefore say what the step is *not* failing on — the audit clause is
gone, `exit=0`, `initialized=True` in the tool's own verdict, the control calibration at its strongest
(`control frame-lines=15`, twin `4`, against `1` and `2` and `5` before) — and cannot say what it *is* failing on.
That is filed as a gap rather than guessed around: no cause is named for this red step anywhere in this record.

**The fix is to stop asking the channel to be an archive.** The step now builds one value,
`$stepState = "started=… exit=… timedOut=… initialized=… marker-chars=… record=…"`, and files it in the launch
record as `step_state`, beside `step_self_check` and `step_tail_error`, through the indexer an `[ordered]`
dictionary actually adds with; the recorder echoes the state into
`launch record:`, which has arrived from every run since the channel was mapped, and prints only the *defect* half
of the self-check because the passing half is what `verified` already says. The audit's key loop is wrapped, so a
terminating error becomes the filed sentence `step audit threw: …` instead of an exit code, and the write-back of the three fields is
wrapped for the same reason, saying its failure as an error annotation because that is the one level this channel has
never lost. Two clauses in `LaunchEvidenceTests` and three in the tool's `LaunchRecordTests` pin
it, including that a run which filed no state prints no empty clause about one.

**The dialog reader, one lesson later.** The hoisted initialiser did its job: the field read `not attempted`
instead of `None`. The notice still called that `the reader could not look (not attempted)` — wrong in the same
direction as the null it replaced — so the recorder now says `no dialog was opened before the answer, because the
child exited instead of parking`, and says it only when the run actually answered (`exit_code == 0`), so a run that
exited 4 is not described as having parked happily.

**Deliverable.** `280576` bytes on both hosts, `sha256 B6A6DA96C80754D9` on the pull request and
`AE0030F060820B83` on the twin: the self-contained build reproduces the size and not the digest, which is this
record's oldest fact restated on a new build model. `launch step parses: 800 lines, 5108 tokens`.

## Run 22 — `46283211830` at `00fecdf`: the step's colour became its own verdict, and it is green

Everything run 21 predicted, and one thing it did not: the same commit ran two `build` jobs and two `windows app`
jobs, the launch step passed on **both** twins (`46283211830` on the pull request, `46283207163` on the push), and
**one of the two `build` jobs went red** — on `tests/test_tss64.py`, which had nothing to do with PC5's app.

* **the launch step is `success`**: steps 10 through 15 — `Package the app`, `Locate and identify PC5.exe`, `Launch
  PC5.exe headlessly and read its own verdict`, `Record launch evidence into the job summary`, `Test the record
  claims no hosted measurement` — and the run's 30 annotations contain **no failure-level entry at all**.
* **the state clause arrived inside the record**, as it was built to: `the step's own state: started=True exit=0
  timedOut=False initialized=True marker-chars=75 record=True`, beside `launch record: verified`, the marker line
  `2026-11-29T16:21:26.4910961+00:00 INFO  [selfcheck] pc5.selfcheck.result ok`, `process created=True pid=8152
  exit=0 timedOut=False`, `PC5.exe: 280576 bytes, sha256 6E320A254147EB11`, `control frame-lines=4`, `launch step
  parses: 827 lines, 5246 tokens`.
* **the corrected wordings are in the wild**: `marker-age: 0 s at a 600 s ceiling`, and `no dialog was opened before
  the answer, because the child exited instead of parking` — the `not attempted` clause that used to imply a broken
  reader now says what it means.
* **the ceiling sentence is in the same notice**: `ceiling: application-builds (E1); no guest of any kind ran
  here`. A green step moved the milestone's last open question and nothing else: `application initialized` and `a
  WinUI type resolved without an App` from a launched process are now `proven`, and the window line is a person's.
* **one measurement this run could not give**: the annotation channel reports a 16-hex prefix, `6E320A254147EB11`,
  and no full digest. The size `280576` reproduces across every self-contained build since `D53A0E9B…`; the digest
  has never reproduced twice, and this record still says `the build is not reproducible` rather than treating that
  as a rounding error.

**The red twin, since it is the honest part.** At `00fecdf`, `build and verify` on the push runner failed with
`ImportError: Failed to import test module: tests/test_tss64.py … AssertionError: cannot place 1048576 bytes at
0x40000000 for the host test (mmap returned …)` while the pull-request twin of the same commit passed. One line of
that test file *demanded* a host `mmap` at a fixed address at **import time** — and demanded it with
`MAP_PRIVATE_ANONYMOUS_NOREPLACE`, whose `0x100` is not Linux's `MAP_FIXED_NOREPLACE` (`0x100000`), so the kernel
was free to relocate the map and the test called the relocation a repository defect. It was a coin flip conducted by
a runner's memory layout. The fix, in this same commit, asks strictly — `MAP_FIXED_NOREPLACE` first — and when the host
still refuses, the module records `HOST_RAM_ERROR` and the five batteries **skip with the host's own words** as the
reason, instead of reddening a job before a single test is collected. Three new gates in
`Tss64HostContractTests` pin it: no `_slab(...)` call at module scope, the strict bit present, and the refusal
path producing a `SkipTest` whose reason quotes the host. The suite is `Ran 1528 tests OK` here, and no claim about
PC5 changed in the process.

## Run 23 — `46294340843` at `6d9ae3f`: the green is a measurement now, not an event

The same step, a different commit, a different runner, a different `pid` (`1964`), a different digest
(`1B31DF1FF8213712`) at the same size (`280576`): steps 10–15 `success`, zero failure-level annotations, `launch
record: verified` ending `the step's own state: started=True exit=0 timedOut=False initialized=True
marker-chars=75 record=True`, marker at `18:20:26.2789460`, `launch step parses: 827 lines, 5246 tokens`. Two
adjacent facts, both filed as-is: the ceiling notice still reads `application-builds (E1); no guest of any kind ran
here`, and the seventh distinct digest at one size is why this record says *the build is not reproducible* rather
than celebrating a stable artifact.

What a re-run can still settle at this head: `build and verify`'s own twins, which had disagreed at `00fecdf`
because `tests/test_tss64.py` demanded a host `mmap` at import time. What no re-run can settle: the window — and
that gap now has a procedure with numbers in it, `docs/engineering/WINDOWS_VALIDATION.md` §1b, written for the one
question CI is structurally unable to ask: does `PC5.exe` launch on a host that never installed the Windows App
Runtime?

## Runs 24 and 25 — `46295167126` at `7139b11`, `46295617494` at `bd2533e`: repetition, which is the point

Step 12 `success` at both heads; at `bd2533e` the annotations were read in full (`pid=2812`, `280576 bytes,
sha256 D402E3E11A3D1405`, `launch step parses: 827 lines, 5246 tokens`, the state clause `started=True exit=0
timedOut=False initialized=True marker-chars=75 record=True`, 30 annotations of which none is a failure), and at
`7139b11` only the job's step list was read — which is stated that way because it is how much was read. Three
heads, three runners, three pids: the mechanism is no longer argued, it is observed. `control frame-lines=3` at
this head against `4` before is the control instrument's host trace, not a PC5 measurement, and it is filed so that
nobody mistakes a runner's stack depth for progress.

One CI housekeeping fact worth writing down: this branch's pushes **cancel** the in-flight runs of the head before
them, which is why the two `build` twins at `6d9ae3f` and `7139b11` ended `cancelled` rather than reporting the
`tests/test_tss64.py` fix. The fix is therefore verified by the `build` pair at the *final* head, and this file
says so instead of assuming it.

## Run 26 — `46298957359` at `de2973b`: a head with no code change, and the CI cycle closed

Steps 10–15 `success`, 30 annotations with none a failure, `pid=5700`, `exit=0`, marker `19:10:00.3561595`,
`280576 bytes, sha256 B489A86FB9F9983C` (the ninth digest at that size), `launch step parses: 827 lines, 5246
tokens`, state clause `started=True exit=0 timedOut=False initialized=True marker-chars=75 record=True`. This head
touched only research and evidence files, so its green is a *control*: the step's verdict is not borrowed from the
change it rides along with.

The owed CI fact is also closed. Both `build` twins of `de2973b` completed `success`, each reporting the same
totals — `Ran 1550 tests in 485.19s`/`485.23s`, `OK (skipped=13)` — which is what a collected suite looks like
after the import-time host assertion in `tests/test_tss64.py` stopped being an import-time assertion. Two numbers
are kept apart on purpose: the hosted `build` job's `1550` and this branch's `make check` `1528` are different
scopes, not a discrepancy to reconcile, and the job's `skipped=13` says nothing about whether the five TSS
batteries ran or skipped — so no per-battery verdict is filed.

## Run 27 — `46310451956` at `9f83fda`: the guest backend compiled, and the ceiling sentence printed anyway

**Command:** `gh run list --branch arena/5e36f38b-pc5`; `gh api repos/SpicyBadran/pc5/actions/runs/46310451956/jobs`;
`gh api repos/SpicyBadran/pc5/check-runs/141495416976/annotations` — 2026-11-29.

`evidence record: subsystem app-windows, status passed (76 of 76 tests passed (0 skipped)), milestones M23,
tests 76/76 passed, 0 failed, ceiling: application-builds (E1); no guest of any kind ran here`

That sentence is the reason this section exists. `9f83fda` is the head where `app/src/PC5.Core/Execution/GuestProcess.cs`
and `EmulatorGuestBackend.cs` were compiled for the first time anywhere — no host in this sandbox has a `dotnet`, so
every line of them had been verified only by `GuestEvidenceTests`, ten gates that read the shipped source and
pin its *shape* — and the same job that compiled them also ran the 22 contract cases they were written against,
green on `ubuntu` (`PC5.Core builds and tests cross-platform`) and on `windows-latest`
(`PC5.exe builds and packages on Windows`). Steps 7–15 are `success`, 39 annotations carry nothing at failure
level, `process created=True pid=1828 exit=0 timedOut=False`, and `PC5.exe: 280576 bytes, sha256 68AE1F894206EC4E`
is a new digest at an unchanged size — the same pair of facts this record has been making since `f24f471`.

**The two red heads before it are part of the filing, not footnotes.** At `8d5c4fe`, `Build` was already success
and `Unit tests` died on one compiler line — `CS1739: The best overload for 'FakeLauncher' does not have a
parameter named 'monitorOnStdin'`, a named argument aimed at an `init` property. At `ae9bdcc` the suite ran:
`Failed: 6, Passed: 70, Skipped: 0, Total: 76`, the same six names on both hosts. Three of those six were
mis-written tests stopped by the thing they were written around: they handed the backend a launcher that wrote
nothing, and `StartAsync` refused to call an empty serial log a boot
(`no `PC5-GUEST-BOOT-COMPLETE` from the guest within 00:00:05; last guest line: the serial log is empty`). Two
asserted a paraphrase of a message instead of the message. The sixth asked the `E1` claim sentence to contain
"not PS5" — and `the PC5 application exists; no guest has been started` does not, because "not PS5 execution" is
`E2`'s wording and this backend cannot reach `E2`. None of the six was fixed by loosening an assertion; the
detail gained a three-way shutdown clause instead, so a kill can never be narrated as a graceful stop.

**What this run does not say.** No emulator ran, so no guest ran, so the rung above `E1` is empty —
`E2` needs `a generic guest ran under {BackendId}`, and the only `BackendId` this run exercised is one that
started nothing. The remaining `E2` step is a host with `qemu-system-x86_64` and OVMF pointed at one small,
self-describing, non-PS5 image with a declared marker, driven through `EmulatedGuestBackend`; the window line
still belongs to a person with a screen.

## Between runs — EXP-BG, on a host that cannot provision QEMU (no run filed, and none invented)

This cycle produced tooling and one measurement, and it files neither as a run. There is no entry 43, because
an entry in this file's ledger is a hosted run and this cycle has not had one: the work happened on a host
whose apt index returns `E: Unable to locate package qemu-system-x86` for the package the experiment needs.

**The measurement first, because it changes what "untested" means here.** `apt-get install -s qemu-system-x86`
does not find the package — so the absence recorded in `docs/TEST_RESULTS.md` §66 was not a missing binary
among installed ones, it is a repository with no QEMU in it. In the same minute, `pip download unicorn` fetched
`unicorn-2.1.4-cp37-abi3-manylinux_2_17_x86_64.whl`, and `unicorn` is the QEMU-derived TCG engine this
repository already drives from `tests/kernel64_machine.py`, `tests/uefi_stub_firmware.py` and
`tests/boot64_stub.py`. `/boot` is empty and `cpio` does not exist, so a guest kernel cannot be copied from
this host and the initramfs has to be written by hand. Net effect: the guest *image* can be built here, and
the guest cannot be *booted* through the production C# backend here. That half is therefore a CI-only
experiment, and the gap is filed as the gap rather than filled with a substitute.

**The guest.** `tools/guest_init.c` is 100 lines of PC5-authored C that opens `/dev/ttyS0`, then
`/dev/console`, then falls back to stdout; prints `PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING`; prints
`PC5-GUEST-BOOT-COMPLETE nonce=<compile-time constant> bootid=<the running kernel's boot id>`; and `pause()`s.
The nonce being compiled in (`-DPC5_GUEST_NONCE`) is what makes the marker a property *of the image*, and the
boot id being read from a mounted `/proc` is what makes it a property *of the guest* — the two together are
the difference between "a file contains this string" and "this kernel executed that binary". It is not a PS5
guest: it is a distribution kernel with one line to print, and `tools/guest_image.py` records exactly that in
its `not_claimed` field.

**The two defects, both caught before any of it could be filed as a boot.** `tools/guest_image.py --self-test`
round-trips the archive it wrote against an independent reader, and the first version of that reader parsed
zero entries (110-byte headers assumed, twelve fields read from the wrong offset). Fixing the reader then made
the second failure appear: the compiled payload's first `write` length was written as `sizeof(MARKER_PREFIX) +
12`, one byte short of its newline, so the notice and the marker arrived as a single line — in a real guest's
serial log, a marker that had printed correctly would have been unfindable, and the boot would have been
called a failure. A hand-written binary format needs a second implementation of the same format to be checked
against, not a second look at the writer. The self-test now ends `cpio round-trip 496 B, gzip round-trip 131
B, nonce-in-binary=yes`.

**The verdict is a program.** `tools/real_guest_evidence.py` decides E2 from artifacts against eleven criteria
and its exit code is the CI step's. It requires the emulator's own version banner, the recorded kernel version
inside the guest's serial output, one marker per boot carrying that boot's nonce, a `bootid` that differs from
the building host's and appears in no build log, the pre-marker notice, the backend's `exec.012 emulator
started pid=…` and `exec.014 completion observed` lines with a `pgrep` capture agreeing on the pid, image
digests re-hashed at verdict time, a classified shutdown with no surviving emulator, two boots with two
distinct nonces, `GuestKind.GenericGuest` recorded in the image, and no string from `FORBIDDEN_CLAIMS` anywhere
in the material. `tests/test_real_guest_evidence.py` (`RealGuestEvidenceTests`, 22 cases) runs it as a
subprocess over fixtures — no emulator needed, green — and its strongest case is the one this host can actually run: compile the payload,
execute it **here**, feed the real output to the decider, and require `exit 1`, because the boot id it prints
is this machine's. A line the host's own kernel printed is not evidence another kernel ran.

**What the next run has to say.** `.github/workflows/build.yml` gained `real-guest` (*Real emulator guest
integration*), and it is written to fail rather than skip: `exit 1` if `qemu-system-x86_64` is absent after
provisioning, `exit 1` if `linux-image-generic` will not install, and a `dotnet test` that runs
`app/tests/PC5.Core.RealGuest.Tests/` — an assembly only this job builds, with no `--filter`, because a filter
that matches nothing would silently test nothing. Two boots, and the decider's status as the step's. `tests/test_tools.py` caught
its one unpinned action (`actions/setup-dotnet@v4`) before it could cost a run; the pin is
`67a3573c9a986a3f9c594539f4ab511d57bb3ce9` (`v4.3.1`). If that job comes back with a criterion unmet, the
ceiling in this file stays `application-builds (E1)` and the unmet line is what gets filed.

**What this section does not say.** That a guest booted — none did; that the two `RealGuest` cases compile —
`dotnet` is absent here, so `app/tests/PC5.Core.RealGuest.Tests/RealGuestBootTests.cs` is source (an earlier
draft of this section said the configuration record has no `Label` field; it does, and the run's nonce goes in
it, so the correction is in `docs/TEST_RESULTS.md` §69 rather than deleted); that v86's earlier boot of
`build/pc5.iso` belongs to this rung — no `IExecutionEngine` started it, which is the §6a distinction; or that
anything Sony-specific participated. It is a Linux kernel from the runner's own distribution, one C file from
this repository, and a tool whose job is to say no.

## Entry 43 — the job that could not skip, and the run that proved it: `46346799555` / `46346793038` at `d14e098`

This entry is the first hosted execution of *Real emulator guest integration*, and it is red at step 7 of 9.
That combination is the reason the file exists: a job that cannot skip has to be allowed to fail, and a record
that files only greens cannot distinguish an experiment that did not happen from one that has not finished.

**What the green steps before the failure are evidence for.** Job `141610878696` (pull request) and its push
twin `141610837480` both completed `success` on `Provision the emulator (fail, never skip, when it cannot)`,
`Record the host facts a boot has to be distinguished from`, `Provision a guest kernel (fail, never skip, when
there is none)` and `Install the .NET SDK that builds the backend under test`. On a GitHub runner, not in a
paragraph: apt installed QEMU, a kernel was found or installed, and the SDK channel the app dimension depends on
came up. `UEFI boot under genuine OVMF` stayed green on both twins, so the pipeline's other firmware gate did
not move out of concern for the new one. `tools/ci_report.py`'s line for the failed step, verbatim:
`No gate log held a verdict (none found). The failure came from a step that writes no log, died before flushing
one, or ran before the first recorded gate. Interpreter: cpython 3.12.3.`

**What the failure was.** Not an emulator, not a guest, not a marker: `shutil.copyfile(kernel, copied)` inside
`tools/guest_image.py`, at line 260 of `build()`. Ubuntu runners keep `/boot/vmlinuz-*` at mode 0600 root, and
`Path.is_file()` says *yes* about a file you are not allowed to read, so every existence check in the chain was
truthful while the one operation that mattered was refused. The tool raised instead of refusing, which is a
defect in the tool rather than in the experiment: a CI job whose diagnosis is a stack frame makes its next
reader reconstruct the cause.

**The four changes, and the one that is not about a failure at all.** `tools/guest_image.py` answers "a kernel
exists and I cannot read it" with exit 4 (`EXIT_UNREADABLE`) naming the mode, the uid and the remedy, and
`find_kernel` tests readability rather than existence; the job performs the privileged copy itself
(`sudo install -m 0644 -o $(id -u) -g $(id -g)`), records `ls -l` of the source as `kernel-source.txt`, passes
the copy to `--kernel`, and echoes the tool's exit code; and the job mirrors every fact it must be believed on
into `build/logs/real-guest.log`, because that is what `tools/ci_report.py` quotes and because the artifact zip
is unreachable from a sandboxed environment — `actions/artifacts/15344596183/zip` redirects to a blob host that
answers `SSL_ERROR_SYSCALL`. The fourth change came from reading the tool rather than from the red run: the
bzImage version field is NUL-terminated and the bytes after it are builder padding, so the reader recorded a
version string containing NULs, and the decider's attribution criterion ("the version this image records appears
in the guest's own serial output") could never have matched a *successful* boot. A unit test written with
`assertIn` cannot see that; the case now asserts equality, the absence of `\x00`, and a labelled fallback
(`version_source: "filename"`, `version_from: <the file a reviewer can look at>`) for a kernel whose header
carries nothing.

`tests/test_guest_image.py` (`GuestImageTests`, 8 cases) is the gate that keeps all four honest.

**What the same head proved about the shape of the suite.** The Windows twins are green and unchanged:
`76 of 76 tests passed (0 skipped)`, `launch step parses: 827 lines, 5246 tokens`,
`corehost trace: exists=True bytes=223313`, `process created=True pid=4584 exit=0 timedOut=False`, and the same
E1 ceiling sentence. EXP-BG's gated cases live in their own assembly, referenced by nothing and built only by
the job that provisions an emulator, so an unprovisioned job never sees a case that refuses to skip. That is
what the isolation bought, and it is measurable rather than argued.

**One number that moved with no source change behind it.** `PC5.exe` is `280576 bytes, sha256 86C22575932603F4`
(full `86C22575932603F44908F4092794E6A5EC123963F2352EF4601A5D9CD8F58436`) where run `46310451956` reported the
same size and `68AE1F894206EC4E…`, and `git diff --stat 9f83fda..d14e098 -- app/src` is empty — only files under
`app/tests/` differ. The build is therefore not byte-reproducible in a way this file had been implicitly
assuming, and the honest statement is that the cause is unknown here: `<Deterministic>` is set, and it governs
compiler output, not whatever else a self-contained publish folds in. What the record already does with an
executable is the answer — identity is the full digest, pinned to the run that produced it — and "same size,
different digest" must never again be read as evidence that a source file changed, which is the inference the
previous cycle drew from a similar pair.

**A correction, filed rather than deleted.** An earlier draft of the section above said `ExecutionConfiguration`
has no `Label` field. It has one (`app/src/PC5.Core/Execution/Contracts.cs`, defaulting to `unlabelled`), and
`EmulatorGuestBackend.InitializeAsync` quotes it in `guest backend {Id} initializing for '<label>'`. The test
now sets it to the run's nonce. Nothing in the verdict changes, and that is the point of writing it down: a
sentence about the tree has to come from the tree.

**What this entry does not say.** That a guest booted, on any host, under any backend. That the E2 criteria are
satisfiable — they are now *reachable*, which is weaker and the only claim with a run behind it. And that the
next `real-guest` run will be green: the tooling is fixed against the defect that was seen, and the defect that
has not been seen yet is what step 7 will meet next.

## Entry 44 — the assembly that had never been compiled, compiled: `46351448230` / `46351441456` at `bfb9e1e`

**What ran.** Both `real-guest` twins reached `dotnet test`, built `PC5.Core.RealGuest.Tests.dll (net8.0)`, and
executed it: `Failed! - Failed: 2, Passed: 0, Skipped: 0, Total: 2` in 3 s on the pull-request twin (job
`141625698590`) and 2 s on the push twin (job `141625677089`, run `46351441456`). `Skipped: 0` is the whole
point of that line. This assembly was kept out of `PC5.sln`, out of every unprovisioned job and out of the
portable tally precisely so that it could never be quietly absent; here it was present, refused, and said so.

**What the copy fixed.** §69's `sudo install -m 0644 -o "$(id -u)" -g "$(id -g)"` did its job: `guest_image.py`
read the kernel it had been refused before, wrote the image, and the step moved on. The failure is no longer in
this repository's tooling. It is in the guest, and that is a different kind of red.

**What the guest said, which is the finding.** Both tests die on one backend refusal, quoted in full:
`the guest process exited with code 0 before writing \`PC5-GUEST-BOOT-COMPLETE\`; last guest line:
[    2.063403] Kernel Offset: 0x2ae00000 from 0xffffffff81000000 (reloca…`. The push twin's boot ended at
`[    2.055597] Kernel Offset: 0x6800000 …`. Different timestamps, different randomised offsets — two
independent boots. A kernel prints `Kernel Offset` about two seconds into a successful boot, just before it
unpacks the rootfs and runs `/init`. So: the emulator ran, the arguments were accepted, the copied kernel
booted, the serial file captured real console output, and the payload never spoke before QEMU exited 0. That
retires every hypothesis about provisioning and none about the archive.

**Why the next run will be readable.** Three causes fit a silent `/init` — an initramfs the kernel did not
unpack, a payload that died before its `pause()`, a console that moved — and a refusal message cannot separate
them. So step 5 now mirrors the serial's first 40 and last 40 lines into `build/logs/real-guest.log` (which
`tools/ci_report.py` reads), quotes the backend's `exec.012`–`exec.015` lines, and, when the marker is absent,
emits the **last twenty serial lines as `::error::boot $boot serial tail: …` annotations**. The head of a boot
log proves the emulator; the tail names what stopped it. The reporter's line this cycle confirms the mirroring
is wired: `No gate log held a verdict (real-guest.log=12136B)` — it read 12 KB and found no verdict, which is
exactly right, because no verdict was earned.

**A correction about my own test, filed here rather than quietly changed.** The negative control began with
`Assert.Equal(Pc5ErrorCategory.Capability, failure.Category)`. That category is what `EmulatorGuestBackend`
uses when the *timeout* expires; a process that exits first is refused with `Unknown` and a different sentence,
by design. With the guest dying at 2 s, the case failed on an assertion that had nothing to do with the rule it
exists to pin. It now asserts the marker string appears in the refusal, the state is `Failed`, the level stays
`ApplicationBuilds`, no completion was recorded and no orphan is suspected — and bounds the category to the two
refusals a marker-less run can honestly produce. Narrowing an assertion because reality disagreed with it is
defensible only when the assertion that changed is not the claim under test, and the file says so in the
comment above the line.

**What this entry does not say.** That any guest printed a marker, on any host. That the initramfs is correct —
it is now the open question, and it is a question about bytes this workspace cannot inspect because the evidence
lives in a job's own log. And that E2 moved: it did not, and nothing in a kernel reaching its console earns a
level. The twins' `build and verify` and `UEFI boot` jobs were still running when this was filed; at the
previous head the pull-request `build and verify` finished `success` and its push twin `cancelled`, which is a
push overtaking a run and not a defect.

## Entry 45 — the panic has an address, and the channel has a width: `46352870418` / `46352863548` at `57a36f1`

**What the mirrored serial bought.** §71's fix was to put the guest's own console in a log the reporter reads and
in annotations, and the third hosted run is the first where this file can quote the guest directly: both twins
printed the tail of a kernel panic, at `1.782865` on the push twin and `1.815901` on the PR one — different
timestamps for the same shape, so two boots rather than one string.

```
CPU: 0 UID: 0 PID: 1 Comm: swapper/0 Not tainted 7.0.0-1018-aws #19~24.04.1-Ubuntu PREEMPTLAZY
Hardware name: QEMU Standard PC (Q35 + ICH9, 2009), BIOS 1.16.3-debian-1.16.3-2 04/01/2014
Call Trace: dump_stack_lvl → vpanic → panic → mount_root_generic+0x1a4/0x350 → mount_root+0x98/0x100
```

**What that rules out, which is most of what was on the table.** `PID: 1 Comm: swapper/0` means the idle task was
still PID 1 when the panic fired: the kernel never executed an init at all. So the payload's own code is out of
the frame — a program that ran and exited would have been `Comm: init`, and the panic's own words would have
been `Attempted to kill init! exitcode=…`. The emulator, the machine type, the BIOS, the copied kernel and the
serial capture are all confirmed working by the `Hardware name` line. What is left standing is whether the
archive the kernel was handed was ever unpacked.

**`exit 0` was never politeness.** The last entry treated QEMU exiting 0 as a mystery. It is this job's own
construction: `panic=-1` in the appended command line plus `-no-reboot` in the arguments, which turns a guest
panic into an emulator exit with status 0. Reading it as a guest that shut down nicely would have been a mistake
about a flag we set ourselves, and it is filed here so the next reader does not make it twice.

**Ten annotations per step, not twenty.** Twenty lines were emitted per boot and ten arrived — all of them boot
1's — which left the second boot, the one that decides whether a failure repeats, and the backend's
`exec.012`–`exec.015` lines with nothing at all. GitHub Actions keeps ten `::error::` annotations per *step*.
Step 5 therefore annotates by name and by budget now: three serial lines per boot (the appended command line,
`Unpacking initramfs…`, and whichever of `Failed to execute /init (error -N)`, `No working init found`, `VFS:
Unable to mount root fs` fired), one backend line per boot, refusals in the remaining slots, and the whole file
still mirrored into `build/logs/real-guest.log`. The ceiling shapes what is annotated, never what is recorded.

**A second reader for a format with one author.** `tools/guest_image.py` parses its own newc output with
`read_cpio_newc`; a round trip through the author's own parser cannot distinguish a faithful archive from a
broken one. So the job asks the host: `gzip -t` on the initramfs and `cpio --newc --list --verbose` on the
decompressed stream, statuses captured before printing, compared against the entry list in the record. If the
runner's `cpio` refuses it, the archive is malformed and the kernel's silence about `/init` is explained; if it
lists `init` at 0755 with the recorded size, the archive is fine and the question moves to QEMU's initrd
hand-off or to this kernel's `CONFIG_BLK_DEV_INITRD`. `cpio` is installed as a *witness*, not a dependency, so a
runner that cannot provide it hears "no second reader" rather than a false accusation about its format. Four
shapes were exercised locally with a stub on `PATH` — absent, agreeing, refusing, truncated gzip — and each
leaves the step at exit 0 and annotates only a real refusal. One of the local runs also caught the first draft
killing the step outright: a bare failing pipeline inside a `{ …; } | tee` group is fatal under
`set -euo pipefail`, which is how a diagnostic turns into an unexplained exit 2.

**What this entry does not say.** That the archive is malformed, or that it is sound — no run has compared the two
readers yet. That `/init` was reached. That any guest has printed a marker anywhere. And that E2 moved: an
accurately located failure is still a failure, and the ceiling stays `application-builds (E1)`.

## Entry 46 — the archive was twelve fields short, and only a stranger's parser said so: `46354497802` / `46354493294` at `c3e7f3d`

**What the curated annotations delivered.** Four boots, two per twin, and every one carried its own decisive
lines instead of a call-trace tail: `Kernel panic - not syncing: VFS: Unable to mount root fs on
unknown-block(0,0)`, the exact `Command line:` the kernel was given, the backend's `exec.016` refusal, and the
witness verdict. The budget of ten `::error::` annotations per step is why the *absence* of a line is now as
load-bearing as any presence: none of the four logs contains `Unpacking initramfs…`, so the kernel never
recognised an archive, rather than unpacking a bad one.

**The bug, in one sentence.** newc is six magic bytes and **thirteen** eight-digit fields — `ino, mode, uid, gid,
nlink, mtime, filesize, devmajor, devminor, rdevmajor, rdevminor, namesize, check` — and
`tools/guest_image.py` wrote twelve, dropping `rdevminor`, so every header was 102 bytes where 110 were required.

**Why four green checks had not caught it.** The writer and the reader were both written against
`FIELD_COUNT = 12`. `cpio_newc` → `read_cpio_newc` round-tripped, `--check` re-read the file from disk and agreed
with the record, `--self-test` passed, and the builder's structural claims — names, modes, sizes, 4-byte
alignment, the magic at every member — were all true of an archive no kernel could use. A serialiser and a parser
with one author are one implementation, and this record has been treating them as two.

**How it was found, and how it stays found.** `busybox cpio -itv` — an implementation with no shared author,
already on this host — answered `unsupported cpio format, use newc or crc` after reading one member whose name
came back empty, which is the exact signature of a header whose length is wrong. The fix is 13 fields and a
110-byte header, with a char device's numbers split across `rdevmajor`/`rdevminor` rather than packed; and the
new gate walks the archive using the field names spelled out a second time inside the test, requires the walk to
consume the file to the last byte (`776092` of `776092`), pins `init` at `0o100755` and `dev/console` at
`0o20666` with `rdevmajor` 5 and `rdevminor` 1, and cross-checks with busybox when the host has it — with the
arithmetic half running either way, so it can never become a skip. It was proven to bite by putting the twelve
fields back in a scratch copy: `bad cpio magic at byte 104`, red. Restoring afterwards was verified against a
byte-identical backup, because editing a tool to test a test is exactly when a lost line would go unnoticed.

**The witness needed a fix too, and it is not cosmetic.** The exit code the job reported, 64, is GNU cpio's
`EX_USAGE`: the runner's `cpio` was refusing `--newc --list`, not the archive. The verdict happened to agree with
the kernel's and busybox's, but a diagnostic that cannot distinguish "the format is bad" from "you asked me
badly" will clear a broken image or accuse a good one as soon as the two disagree, so the step now uses
`cpio -i -t -v` and reads cpio's own words first: a usage complaint produces
`the archive is UNVERIFIED rather than cleared or accused` and quotes the complaint, and only a genuine parse
failure accuses. Both shapes were exercised locally with a stubbed `cpio`, and neither ends the step.

**One more thing this entry is a record of, because it is the exception that proves the rule.** A masked
mismatch inside the fix: splitting `rdev` into two fields with `& 0xFFF` on both, against the writer's own
`(major << 8) | (minor & 0xFF)` packing, produced `/dev/console` at `(5, 1281)`. The round trip accepted it. The
spec-level walk in the new test caught it on the first run, which is the argument for writing gates against a
format rather than against a tool.

**What this entry does not say.** That the corrected archive boots: it has been read by busybox and by an
independent walk, and by no kernel yet — that is the next run's evidence, not this one's. That `E2` moved. Or
that `exit 0` from QEMU ever meant the guest was fine: `panic=-1` plus `-no-reboot` is this job's own
construction, and a located cause is not a booted guest.

## Entry 47 — the guest booted, and what completed the boot was a progress line: `46356466719` / `46356457878` at `66bebb9`

**What ran, and what it proved.** §73's archive fix is confirmed by absence: four boots across the two twins, and
not one `boot N kernel says:` annotation among them — no `Kernel panic`, no `VFS: Unable to mount root fs`, no
`Call Trace:`. The backend printed its completion line on every boot, at `04:58:37.7133372` and `04:59:02.7552549`
(PR) and `04:58:47.7779085` and `04:59:12.9642182` (push). A real distribution kernel unpacked the initramfs this
repository wrote, executed `/init`, and ran a PC5-authored payload. That is the first time in five contacts.

**What the completion was, which is the finding.** The line the backend recorded reads, verbatim:

```
INFO  [exec.014] completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING
```

which is the guest's *pre-completion notice*, not its completion marker. It had been spelled
`MARKER_PREFIX "-INIT-RUNNING"`, so it contains the marker the backend awaits, and the await was a containment
test. `Failed: 1, Passed: 1, Skipped: 0, Total: 2, Duration: 20 s` on each twin: the **passing** test is the
negative control — a real guest, booted for real, asked to complete on a marker it never prints, which is now
demonstrated on real hardware instead of in a fixture — and the **failing** one is the positive test, refusing
the false completion because `Assert.Contains(nonce, completion.ObservedLine)` cannot be satisfied by a line with
no nonce in it. `EXP-BG did not earn E2 (exit 1)` and `No gate log held a verdict (real-guest.log=22302B)`.

**Why one assertion is not a gate.** The promotion was refused by a check written for a different purpose (the
nonce exists to tie a marker to an image). A harness that had stopped at `Assert.NotNull(completion)` would have
reached `Running` and spoken the E2 sentence about a progress message, and the decider's notice criterion —
which tested presence, not precedence — would have agreed with it. That is recorded here as the state of the
apparatus, not as a near miss to be glad about.

**What changed, at five layers.** `EmulatedGuestBackend` matches the marker as a whole word
(`CarriesMarker`: letters, digits, `-` and `_` extend a token, punctuation does not);
`tools/guest_init.c` prints `PC5-GUEST-INIT-RUNNING` , spelled independently, with the non-substring
relation asserted at import in `tools/real_guest_evidence.py` ; `tools/guest_image.py` gained
`marker_collisions` and refuses to write an archive for a payload that could print any other
marker-shaped string — a bare `PC5-GUEST-BOOT-COMPLETE` format string is allowed, a longer one is
not; the decider compares the notice's and the completion's byte offsets and requires the `exec.014`
quote to carry this image's nonce; and `tools/ci_report.py` learned the decider's verdict shape, so
the next refusal is quoted as `real-guest criterion … unmet` instead of being answered with silence.
`PC5.Core.RealGuest.Tests` asserts `StartsWith(MarkerPrefix + " nonce=")` on the line the backend
recorded, so the shape of a completion is refused at the caller as well as in the matcher; and the
job counts the two guest events apart — `guest lines notice=N completion=M` , the completion matched
by the same whole-word rule.

**What was measured here, and what was not.** Locally: `guest-image: self-test OK: cpio round-trip 528 B,
gzip round-trip 132 B, nonce-in-binary=yes`; the mutation (a stub compiler building the old colliding notice)
exits 2 with the offending string quoted and leaves no archive and no record; `Ran 1578 tests in 121.135 s`,
`OK (skipped=141)` with every gate green. Not measured: the two new C# cases — `dotnet` is absent from this
sandbox, so `ALongerWordThatBeginsWithTheMarkerIsNotTheCompletionEvent` and
`TheCompletionItQuotesIsTheMarkerLineAndNotTheNoticeThatGotThereFirst` have run only on CI, and the file's case
count moved 22 → 24 on the strength of a Python transcription of the matcher and a brace balance, which is what
this repository has always had to settle for. `docs/TEST_RESULTS.md` §74 is the long form.

**A correction to an earlier entry, filed rather than deleted.** Entry 43 describes this payload as printing
`PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING`, and at `d14e098` that is exactly what it did; the string is
`PC5-GUEST-INIT-RUNNING` since `66bebb9`'s successor. Nothing in that entry's measurements is undone by the
renaming — it is the *naming* that was the defect, and the entry that recorded it is the evidence that the
defect was real.

## Entry 48 — the guard this cycle added refused the image it was given, wrongly: `46361381311` at `9dc51a9`

**What ran.** Nothing booted. Both `real-guest` twins died one step before the emulator, inside
`tools/guest_image.py`, on the guard §74 added:

```
guest-image: refusing: the compiled payload can print a string that the backend would read as the completion
marker, and the boot it produced would be a false one: '/procmissingPC5-GUEST-BOOT-COMPLETE'
```

`real-guest.log` was 672 bytes and `No gate log held a verdict` was the true statement about it — the decider
never ran, so there was no verdict to read, which is the case that reporter note exists for.

**Why the payload was fine and the guard was not.** `marker_collisions` scans the compiled binary for printable
runs, and its loop cleared the accumulator only when a run was long enough to matter. `/proc` and `missing` — two
literals in `guest_init.c`, each shorter than the 23-byte marker — were therefore never flushed, crossed their NUL
separators, and arrived joined to the bare marker. A printable *run* in a compiler's `.rodata` is not a printable
*string* the guest can print; the guard had confused the two, and this repository has now been bitten twice by
testing the shape of the source instead of the shape of the artifact.

**What was also wrong at this head.** `app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs:270` said
`new EmulatorGuestBackend(` and the type is `EmulatedGuestBackend` — the file carries the other spelling — so
`PC5.Core builds and tests cross-platform` and `PC5.exe builds and packages on Windows` both died on `CS0246`
before a single test executed. The two new cases this cycle added have therefore still run nowhere.

**Fixes, with their evidence.** `flush()` on every non-printable byte; the runner's byte layout
(`b"/proc\x00missing\x00" + marker`) added to `test_the_collision_rule_judges_the_artifact_and_not_a_naming_style`,
plus a pile of short runs before the marker, which is the fixture the first version lacked; the type name
corrected in the test, in `ExecutionConfiguration.BootMarker`'s `<see cref>`, and in this cycle's prose (older
sections keep their wording, and §74 carries the dated note). Locally after the fix: `Ran 1578 tests in
122.306 s`, `OK (skipped=141)`, all gates green, and the mutation still bites — a stub compiler that builds the
old `PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` notice is refused with exit 2 and leaves no archive and no record.
The gate was run again over this filed tree and measured `Ran 1578 tests in 124.080 s`,
`OK (skipped=141)`, every gate green.
No level moved: the decider did not run, so nothing here is evidence about E2 either way.

## Entry 49 — the boot was real and ten of eleven criteria were met; what is left is a name and a monitor: `46363632540` / `46363626206` at `30a51e1`

**What ran.** Both `real-guest` twins built an image, booted a generic guest twice each, and were judged. That is
the first contact in this experiment in which every step from the builder to the decider completed and the verdict
was a *judgement* rather than an absence: `real-guest.log` carried eleven criteria and one refusal,
`Failed: 1, Passed: 1, Skipped: 0, Total: 2, Duration: 20 s` came from the two real-guest cases running against a
live emulator, and the `build` twin was otherwise green — `build and verify` and `UEFI boot under genuine OVMF`
both `completed success`, `publish release assets` skipped as it is on any non-tag. Both `windows app` twins were
green in all four jobs, which is where the two `[Fact]`s added at `9dc51a9` finally executed.

**What the ten met criteria mean, stated exactly.** `marker_lines` held one nonce per boot and the nonces were
distinct; `guest_userspace_reached_the_payload` compared byte offsets and found the notice before the completion;
`production_backend_observed_it` accepted the backend's `completion observed:` line only because that line quoted
a completion carrying the boot's own nonce. Those are the three rules §74 filed as the ones a progress message
used to be able to satisfy, and they are now demonstrated on hardware. The C# annotation truncates a failure to its
first line, so the criterion list — not the annotation — is what localises the failing assertion: every
`Assert.Contains` in the positive case before the stop restates a judgement the decider returned as `met`, and the
one assertion it does not share is the sentence about how the emulator was stopped, which `exec.015` explains
(`ended=True graceful=False` on all four boots).

**The unmet criterion was this repository naming itself, not the guest.**

```
real-guest criterion `emulator_ran_this_guest` unmet: serial logs; expected 'unread-from-bzImage-header'
```

The job stages the distribution kernel as `$dir/kernel-src`, because `/boot/vmlinuz-*` is mode `0600` root on an
Ubuntu runner; `tools/guest_image.py` reads the version from the file it is handed, this kernel keeps nothing
readable at `0x236`, and `kernel-src` carries no version in its name — so the record filed a placeholder and the
attribution test compared a real banner against it. Three changes, all local: the stage keeps the source's name;
`kernel_identity` gained a third derivation, the `modules/<version>/` directory holding a digest-identical
`vmlinuz`, recorded as `module-directory-digest` and refused back to `none` when two versions match, because
settling an ambiguity by sort order is a guess with a digest's appearance of authority; and the decider says
*"the guest image names no kernel build to attribute a boot to"* instead of reciting a sentinel that reads as a
mismatch in the guest's own text.

**And the stop was a gate nobody could pass.** `RequestGracefulShutdown` wrote one monitor command,
`system_powerdown`, which on `-machine q35` raises an ACPI power-button event a distribution kernel services from a
*loadable module* — and this initramfs has no modules and no loader, while `/init` correctly idles in `pause()`.
Nothing could answer, the 20 s wait expired, the backend killed, and `ShutdownWasGraceful` reported the truth. The
claim worth keeping is that a kill is never narrated as a graceful stop, and it does not need the emulator to be
asked something it cannot hear: the write is now `system_powerdown\nquit\n`, and the detail speaks about the
emulator (`emulator honoured its monitor and exited`), with the unacknowledged branch naming both ways it happens
so a guest that left before the request landed is not filed as a `Kill`.

**Fixes, with their evidence.** `tests/test_pc5_app_structure.py` reads the monitor request out of
`GuestProcess.cs` (both lines, in that order) and reads the graceful clause out of `EmulatorGuestBackend.cs` and
requires the same sentence in the harness's `Assert.Contains`, which is the third file that used to be free to
drift; `test_a_flavour_kernel_name_is_named_by_the_module_tree_holding_the_same_bytes` builds both the digest match
and the ambiguous tree, and `test_an_image_that_never_named_its_build_says_that_instead_of_naming_a_placeholder`
pins the wording change in the decider. The record's `gates_added` counts moved to 11, 12 and 26 because
`test_the_record_understates_no_gate_of_its_own` noticed the new cases first and was right. Locally, over this
filed tree: `Ran 1581 tests in 121.335 s`, `OK (skipped=141)`, every gate green — the pass covering the code,
before these three documents were written, measured 119.277 s for the same 1581 cases.

No level moved. E2 needs the decider at exit 0 *and* the harness green in the same hosted contact, and this host
has no `qemu` to ask whether a monitor answers `quit`, so both repairs are predictions until the next contact:
`application-builds (E1)`, and no PS5 code was touched.

## Entry 50 — the job that had been red seven times went green, and an exit code granted E2: `46368227229` / `46368218888` at `c01ef9e`

**What ran.** Both `build` twins at `c01ef9e`, and the `real-guest` job on each of them:

```
Real emulator guest integration  completed success   (PR job 141678787710, push job 141678762046)
UEFI boot under genuine OVMF     completed success   (both twins)
build and verify                 completed success   (both twins)
publish release assets           completed skipped   (both, as on any non-tag)
```

Both `windows app` twins were green in all four jobs on the same head, so `c01ef9e` is the first commit here with no
red job in either workflow — a fact about the whole repository, and not a claim this record's `level` adopts.

Inside each real-guest job, `Build and boot the guest, twice, and judge it from the artifacts` — the step whose
final statement is `tools/real_guest_evidence.py`'s exit code — reported `success`, `Report what the boot
concluded` reported `skipped` because it runs `if: failure()`, and `Keep the images, serial logs and the verdict`
reported `success`. That is the whole of what this entry claims, and it is a great deal: exit 0 from the decider
means the eleven criteria were each found `met`, on hardware, twice per twin, with the artifacts the criteria read
written by the same run.

**What each half of §75's pair fixed, named by the half that went green.** The harness passed
`ARealGenericGuestBootsThroughTheProductionBackendAndEarnsTheGenericGuestLevel`, including
`Assert.Contains("emulator honoured its monitor and exited", stopped.Detail)`, which seven contacts could not
satisfy because the backend asked a distribution kernel for an ACPI power-down it had no in-tree driver to
service; the `quit` line in the same write is what a QEMU always answers, and `Failed: 0, Passed: 2` is the
record of it. The decider passed `emulator_ran_this_guest`, which had refused by comparing the guest's real banner
against this repository's own placeholder: the staged kernel now keeps `vmlinuz-<version>` as its name, with
`module-directory-digest` behind it.

**E2, stated exactly.** A generic guest booted under the production backend, on a named emulator, from an image
this repository built, and a program decided that is what happened: `EvidenceLevel.GenericGuest` earned against a
`MaximumEvidenceLevel` of `GenericGuest` declared. E3 is not nearer: no PS5 firmware, no PS5-related workload, no
guest the application started, no window. This record's own `level` stays `application-builds (E1)` — the launch
evidence it files booted nothing, and `tools/completion.py` prints that ceiling into the README's
Windows-application row, where it belongs — and the four `not_proven` clauses that spoke about a guest that had not
booted are prefixed `read and closed 2026-11-30` with the job ids that closed them, in the idiom the `blockers`
list uses, so what was believed when each was written stays readable.

**What could not be read here, filed as a limitation rather than smoothed over.** The `pc5-real-guest-<sha>`
artifact (70 MB, holding `e2-record.json`, both `serial-<nonce>.log` files, `qemu-version.txt`, `host-facts.txt`)
and the raw job logs are served from a blob host outside this sandbox's network allowlist: `gh api`
`…/actions/jobs/<id>/logs` and `gh run download` both failed against it, so this entry names the artifacts and
does not quote them. A reader who can open them can check all eleven lines of the verdict against the record and
the serial text; that is the point of filing them, and it is why a paragraph here is not the evidence.

**Next.** On the guest track, `E3` needs lawful firmware this project does not have — no run here reaches it, and
nothing in this entry pretends the rung below E2 was reached by the application rather than by its test harness.

## Where a real-guest run's bytes are filed — `docs/evidence/real-guest/`

**The gap, stated as the size of the hole and not as a complaint.** Entry 50 filed E2 from a step table and said in
the same breath that the archive behind it could not be opened from this workspace: artifact downloads redirect to
`productionresultssa*.blob.core.windows.net`, which is outside this sandbox's network allowlist, so `gh run download`
and `gh api …/logs` both answer `EOF`. What a reader could reach was the API's *verdict* — eleven criteria, each
`met` — and not the *bytes* those criteria were computed from. A verdict that is only readable through the same API
that reports it is a verdict a reader has to take on trust, and "the result is reported; the record behind it was not
independently inspected" is the sentence this section exists to make false.

**What exists now.** `tools/evidence_bundle.py` packs the text a boot produces — the decider's `e2-record.json` and
its printed twin `verdict.log`, the per-boot serial transcript, the backend's own `exec.012`/`exec.014`/`exec.015`
log, the image records with their digests, the host facts, the `qemu-version.txt`, both `pgrep` witnesses, the
per-boot `run.log`, `build.err` and `build.exit`, and the gate log the job mirrors into — into
`docs/evidence/real-guest/<short sha>/`, with a manifest that binds every member to a sha256 and the whole
directory to a run id, a job id, a commit and an event. The `real-guest` job builds that bundle and uploads it as
`pc5-guest-evidence-<sha>`; the `file-guest-evidence` job (`needs: real-guest`, `contents: write`, and
`if: github.event_name == 'push'` because a pull-request token from a fork is read-only by GitHub's own rule)
downloads it and commits it to the branch that ran, through `tools/progress_record.py commit --apply` so the
evidence-marker guard still runs. Nothing about the 70 MB artifact changed: this is an addition, and the binaries
stay out — a kernel image belongs to a run, its digest belongs to the repository.

**`docs/evidence/real-guest/` did not exist when this section was written, and nothing in this section created
it.** The directory can only be produced by a hosted run of the job that files it, and writing one by hand — a
manifest assembled from an earlier run's numbers — would be the exact substitution the tool is built to refuse.
*Closed by Entry 52:* run `46380934160` at `704f3defc` ran `file-guest-evidence` to `completed success` and
committed `docs/evidence/real-guest/704f3defc/` as `0ea6b68` — 19 members, and `verify --bundle` in this sandbox
answers `verdict e2_earned=True (11/11 criteria met)`. `tests/test_evidence_bundle.py` is thirteen cases as of that
entry, the thirteenth being a rule its own manifest taught.

**Three rules, each with a case in `tests/test_evidence_bundle.py`.**

1. **Nothing is invented.** A file the run did not write is recorded as *absent*, with the path it looked for; a run
   directory with no verdict yields exit 3 and no bundle, which is the same refusal `tools/guest_image.py` and
   `tools/real_guest_evidence.py` use — "not tested" is never filed as a pass.
2. **Everything is bound.** `verify` recomputes every digest and refuses a file in the bundle the manifest does not
   list, because a bundle that cannot notice an addition cannot notice a substitution.
3. **Size and kind are capped.** A member over 512 KiB, or over 4 MiB in total, or holding a NUL byte, is excluded
   and *named* in the manifest — the directory has to stay reviewable as text in a pull request, and that is kept by
   a rule with an exit code rather than by a convention.

Exits: 0 filed or verified, 2 a usage or integrity refusal, 3 nothing to file. To check a filed bundle, once one
exists: `python3 tools/evidence_bundle.py verify --bundle docs/evidence/real-guest/<short sha>`, or `make check`,
which covers the same behaviour from the test suite. (The `--bundle` flag is real and this line used to omit it:
the first command ever run against a filed bundle was run by the author of the sentence, in the tree the job had
just filed, and it answered `verify [-h] --bundle BUNDLE [--json] … required argument missing` — a documented
command that does not parse is a documented command nobody can use, so the omission is fixed here rather than in
a footnote.) The tool never re-decides anything — the criteria belong to
`tools/real_guest_evidence.py`, and re-judging them here would put a second opinion where the record needs a copy.

## Entry 51 — the lifecycle moved out of the window so that a host with an emulator could drive it: no run, and nothing here compiled

**What changed.** Three files moved, two were added, and the composition root got one line.

- `GuestSession`, `GuestLaunchPlan` and `GuestSessionOutcome` now live in `app/src/PC5.Core/Execution/GuestSession.cs`,
  `GuestEngineFactory` in `app/src/PC5.Core/Execution/GuestEngineFactory.cs`, and `GuestSessionRecord` in
  `app/src/PC5.Core/Diagnostics/GuestSessionRecord.cs`. They had been written into `PC5.App`, and that was the
  mistake this entry records: a session whose constructor takes a `HostComposition` can only be built by a Windows
  GUI process, so the most honest sentence the application could make about a guest — "a lifecycle ran, here is
  what the engine said while it was up and after it was let go" — was unreachable from the one environment that has
  an emulator and a real image. The session now depends on four Core contracts (`IExecutionEngine`, the plan,
  `Pc5Settings`, `ExecutionStateMachine`) plus an optional log and the builder's record read, and nothing else.
  `HostComposition` builds it in a single expression, and a case asserts that there is exactly one such expression,
  because two sessions would be two gates.
- The headless run (`app/src/PC5.App/Diagnostics/GuestBootRun.cs`, `--guest-boot`) and the window drive the same
  session object, so the semaphore that keeps a start and a stop from overlapping is one semaphore.
- `tools/evidence_bundle.py` and the `file-guest-evidence` job are the section above.

**What did not happen, in the same detail.** No `dotnet` in this sandbox: none of the moved or added C# had been
compiled, and the two new `EmulatedGuestBackendTests` cancellation cases plus the eight `GuestImageRecordTests`
cases had never executed — `test_pc5_app_structure.py` enumerates 26 cases for that file, and 26 was a count of
what was written, not of what had run. No hosted run: `docs/evidence/real-guest/` was empty of everything,
including existence. *All three clauses are annotated by Entry 52, which is the same cycle two hours later:* the
moved Core and the rewired `--guest-boot` built on Linux and on Windows, one line of mine in
`EmulatedGuestBackendTests.cs` did not (`CS1503`, quoted there, and fixed there), and the directory now exists —
`0ea6b68` filed it from run `46380934160`. The 26 and the eight are still counts of what is *written*: no hosted job
runs `PC5.Core.Tests` on a host with an emulator, and the cases that need one stay where §76 left them. No ceiling moved: `E2` remains granted to the *harness* at `c01ef9e`, `E3` is unreached, and this
repository's application record stays `application-builds (E1)` — moving a type between projects cannot promote a
claim, and a session that has never started a process is not evidence about a guest.

**What the local gates say, which is the only measurement this cycle has.** `python3 -m unittest discover -s tests
-p 'test_*.py'` ended `Ran 1618 tests in 124.434 s` / `OK (skipped=142)`, and `make check` ended
`make check: suite and all gates passed` over `DOCS OK: 103 Markdown files, 48 make targets`, `CITATIONS OK: 263
commit reference(s) resolve across 11 documents`, `PRESENTATION OK: 7 figures and 9 blocks current, 13 status rows`
and `BRAND OK: 11 assets current`. `tools/evidence_bundle.py self-test` passes on its own, and
`tests/test_evidence_bundle.py` is `Ran 12 tests in 0.621 s` / `OK (skipped=1)`. Every one of those is a *Python*
measurement: they say the gates agree with the tree, and they say nothing at all about whether the moved C# compiles.
One sentence of this file's own prose was also corrected while adding to it: the closing paragraph had
"No window, no guest, no package; `application-builds (E1)`." twice, an accident rather than an emphasis, and it
now appears once.

## Entry 52 — the bundler filed itself, the tree compiled on both platforms, and one line of mine did not: `46380934160` / `46380942560` at `704f3defc`

**What ran.** The `build` twins at `704f3defc` (the commit that moved the session into `PC5.Core` and added the
bundler), plus both `windows app` runs on the same head:

```
build  push 46380934160   Real emulator guest integration        completed success
                          File the guest evidence bundle         completed success
                          build and verify                       completed success
                          UEFI boot under genuine OVMF           completed success
                          publish release assets                 completed skipped
build  PR   46380942560   the same four success; filing job      completed SKIPPED
windows PR   46380942342  Unit tests failure — `CS1503`, mine    completed failure
windows push 46380934169  the same single error                  completed failure
```

The skipped `file-guest-evidence` on the pull-request twin is the permission model rather than a gap: the job runs
`if: github.event_name == 'push'` because a fork's pull-request token is read-only by GitHub's own rule, so a PR
run produces and uploads a bundle and does not commit one. A `skipped` here is a decision visible in the step table,
and it is recorded as that.

**The bundle exists, and it reads.** `file-guest-evidence` authored `0ea6b68`
(`evidence: file the real-guest bundle at 704f3defc from run 46380934160`, through
`tools/progress_record.py commit --apply`, no `--force`), adding `docs/evidence/real-guest/704f3defc/`: the
manifest plus 19 files — both boots' serial logs (383 lines for the positive case, 386 for the control), both
`backend.log`s, both image records, both `qemu-during.txt` captures, the gate log, the host facts, and
`e2-record.json`. From this sandbox, where the 70 MB artifact is still unreachable, the tool's own verifier answers:

```
evidence-bundle: verified docs/evidence/real-guest/704f3defc: 19 member(s), verdict e2_earned=True (11/11 criteria met), run 46380934160 at 704f3defc on push
```

That line is the whole purpose of the tool, restated as a fact: eleven criteria, re-checked here by recomputing
digests over the bytes rather than by reading a step's colour.

**And the skip that was designed as the signal has gone.** `tests/test_evidence_bundle.py` carries
`test_every_filed_bundle_in_the_repository_verifies`, which globs `docs/evidence/real-guest/*/bundle.json` and runs
the verifier over whatever it finds; it was written to `skipTest` while the directory did not exist, with its own
reason reading "the day it disappears the evidence is in the tree". `make check` at this head reports
`Ran 1619 tests in 121.409 s` / `OK (skipped=141)` against §77's `Ran 1618 tests … OK (skipped=142)` — one case
added (the empty-witness rule) and one skip removed. The removed skip is the milestone inside the milestone: from
here, every host that runs the checks re-hashes a real guest run's bytes, and no reader needs the blob host that
this workspace cannot reach.

And the bytes themselves, quoted rather than
paraphrased — boot 1's `exec.012 emulator started pid=4551 marker=PC5-GUEST-BOOT-COMPLETE`, then
`exec.014 completion observed: PC5-GUEST-BOOT-COMPLETE nonce=d5ca1b278a6b8dec bootid=af759c49-6095-4ae0-ae80-5c5e75e7fded`,
then `exec.015 guest process 4551 ended=True graceful=True stillAlive=False`, with
`[harness.claim] a generic guest ran under qemu-ovmf; this is not PS5 execution` between the last two. The record's
`shutdown_classified_and_clean` reads `emulator honoured its monitor and exited; leftover processes: 0`, which is
§75's `quit` line doing its work on a second head. The guest's boot ids (`af759c49-…`, `041a69e3-…`) differ from the
runner's `e6924c15-…` in the same document — `marker_originated_in_the_guest` in one line — and both notice offsets
precede their completion offsets (`26760 < 26784`, `26759 < 26783`), which is §74's whole-word lesson still
enforced. The control is the part worth opening: its serial contains the *true* line
`PC5-GUEST-BOOT-COMPLETE nonce=2c3740d11d485370 bootid=41067a07-2b4c-4517-9d3f-ecc9b750da1d`, the backend had been
told to await `PC5-GUEST-BOOT-COMPLETE-NEVER-PRINTED`, and it refused anyway —
`TheSameRealGuestWithAMarkerItNeverPrintsStaysBelowTheGuestLevel` passing, so on a real guest the marker string is
load-bearing and not decorative.

**What a compiler found that this workspace could not.** `PC5.Core` built on Linux with warnings and no errors, and
the same sources built into `PC5.exe` on Windows: the moved `GuestSession`, `GuestEngineFactory`, `GuestImageRecord`,
`UnsupportedBackend` and `GuestSessionRecord` compile, and the headless runner's rewiring compiles with them. One
file did not build, and it is mine — `app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs` ended
`CS1503: Argument 3: cannot convert from 'string' to 'System.Func<int, int, bool>'`, because I wrote
`Assert.Equal(1, count, "the failure is recorded once, …")` and this xunit's three-argument `Equal` takes a
*comparer*. It reddened both `windows app` twins at `Unit tests` while every job that does not compile that project —
including `real-guest`, whose own `dotnet test` printed `Passed! - Failed: 0, Passed: 2 … Duration: 20 s` — stayed
green. A red that is real, a green that is narrower than it looks: the same split §71 had to be read carefully. The
explanation moved to a comment above the assertion and the assertion is unchanged. Three analyzer findings on the
new files are fixed in this same commit — `CA1068` (`RunAsyncCoreAsync` takes its `CancellationToken` last),
`CA1869` (one cached `JsonSerializerOptions` for the process rather than one per record), `CA1861` (the constant
refusal array is a `static readonly` field) — and the pre-existing ones are left alone, because
`TreatWarningsAsErrors` is `false` in `app/Directory.Build.props`: nothing here went green by ignoring a warning,
and nothing went red for raising one.

**One rule the filed manifest taught its own author.** `excluded` in `0ea6b68` names
`emulator_after (qemu-after.txt) — empty (qemu-after.txt)`, and the criterion that file corroborates is
`shutdown_classified_and_clean`, whose evidence line is `leftover processes: 0`. For that member, emptiness *is*
the measurement: an empty process list after the stops is the orphan check answering, and excluding it makes a clean
run indistinguishable from a missing witness. `tools/evidence_bundle.py` now has
`KEEP_IF_EMPTY = frozenset({"emulator_after"})`; `self-test` writes an empty `qemu-after.txt` beside an empty
`build.err` and asserts the two are treated differently; the thirteenth case in
`tests/test_evidence_bundle.py` does the same against the public `build`/`verify` interface.
`docs/evidence/real-guest/704f3defc/` is left exactly as filed — amending a filed manifest so it agrees with a later
version of the tool that wrote it is the substitution the tool exists to refuse — and the sentence in §77 that
described the exclusion as correct is annotated rather than deleted.

**What did not move.** No ceiling, and no new boot: Entry 52 buys *readability* of evidence for a run that had
already happened, plus a compiler's verdict on code this sandbox cannot compile. `E2` stays granted to the harness
at `c01ef9e`, re-confirmable here from bytes; `E3` is unreached, needing lawful firmware this project does not have.
`PC5.exe` has still never started a guest — the session that would let it now compiles on both platforms, and it has
never been run, because no hosted job opens a window and `--guest-boot` was not a step in either twin. `M23` and
`M24` stay `in_progress`, and this record's `level` stays `application-builds (E1)`.

## Entry 53 — the suite compiled, ran, and refused two of my own assertions: `46386286019` / `46386297341` at `937d48b3d`

**What ran.** The same two workflows at the head that fixed the `CS1503` and added the empty-witness rule:

```
build  push 46386286019   Real emulator guest integration  success   build and verify  success
                           File the guest evidence bundle  success   UEFI boot         success
build  PR   46386297341   the three work jobs success; filing        SKIPPED (push-only)
windows push 46386286046  both jobs that run PC5.Core.Tests: `Failed: 2, Passed: 85, Total: 87`
windows PR   46386297331  the same tally, the same two names, on both of its jobs
```

`PC5.Core.Tests`'s 80 pre-existing cases have been running on hosted CI for cycles (Entry 54 corrects this file's
first draft, which said 79 by subtracting 8 from a total that contained 7); what no local check could do is compile
or run the eight this cycle added, and all four jobs that touch the project said the same thing on both
twins: `Failed! Failed: 2, Passed: 85, Skipped: 0, Total: 87`. Both failures were `GuestImageRecordTests`, and
both were mine, in the assertions rather than the reader:

- `ABuilderRecordLoadsIntoAnImageAMarkerAndACommandLine` asserted `Assert.Contains("guest-evidence.json",
  read.Image.Origin)` — a filename the fixture never writes (it writes `record-<guid>.json`) and, more importantly,
  the wrong *kind* of answer. `GuestImageEvidence.Origin` is the string that reaches the window's claim line and
  `GuestSessionRecord`'s `origin` field, and the reader was synthesising `declared by the record at <path>` over
  the top of the builder's own `kernel.origin` sentence — the one that says, for the real image, *"the host
  distribution's Linux kernel, copied into build/guest by tools/guest_image.py; not committed, not built by PC5,
  and not PS5 material"*. A provenance the application invented is worth less than a path, so the builder's words
  now win and the path is only the fallback, behind one `OriginOf` helper so the record and the image can never
  answer that question differently. The test asserts the builder's sentence survives, and the case added beside it,
  `AnOriginThatIsNotRecordedNamesTheRecordAndNotAProvenance`, pins the fallback with an equality rather than a
  prefix, so a second clause cannot arrive unnoticed. (This sentence first called that case a ninth; the file has
  eight `[Fact]`s, the number Entry 54's correction is about, and an ordinal written from a list rather than from
  the list's file is the same mistake in a smaller hat.)
- `ASizeOrDigestThatCannotBeCheckedIsRefusedRatherThanRepaired` handed the fixture `sha256: "abc123"` **unquoted**,
  which is not a malformed digest but a malformed file: the reader answered with its JSON-parse refusal, and the
  case's `Filter not matched in collection` was the sound of a test passing its intent by missing it. The fixture
  now writes `"\"abc123\""`. Fixing only that would have left the real weakness in place, which the failure
  exposed by accident: one sentence covered a bad size, a bad digest *and* a missing path, so a person editing a
  record by hand was told "the kernel path, size and digest do not describe one file" and given nothing to point
  at. The reader now refuses each half by name — `` `kernel.bytes` is `not-a-number` `` and
  `` `kernel.sha256` is `abc123` ``, each value clamped and quoted back — and the general sentence stays as a floor
  so a refusal can never arrive with nothing to say.

**That the failures were in the new cases and nowhere else is the useful detail: the reader's six other cases and
the guest backend's 26 ran clean on Linux and Windows alike, so what broke was two sentences this cycle wrote about
itself, not the rules under test. The gate that makes this the last time a case can vanish quietly.** `test_pc5_app_structure.py` now carries
`test_the_image_record_reader_has_its_own_cases_enumerated`, naming all eight reader cases and asserting the
project's `[Fact]` count is 8, and `record.json`'s `gates_added` entry for `GuestEvidenceTests` moved 11 → 12 in
the same commit — that record counts the repository's own gates in both directions, by number *and* by name, which
is why adding a gate costs a bookkeeping edit and deleting one costs a red `make check`.

**The bundle rule proved itself on the next run, one member wider.** `file-guest-evidence` committed `5c6451a`
with `docs/evidence/real-guest/937d48b3d/`, and `verify --bundle` here reports:

```
evidence-bundle: verified docs/evidence/real-guest/937d48b3d: 20 member(s), verdict e2_earned=True (11/11 criteria met), run 46386286019 at 937d48b3d on push
```

20 members where `704f3defc` had 19, and the one file added is `qemu-after.txt` — zero bytes, the post-stop process
list, filed because `KEEP_IF_EMPTY` now names it. Its exclusion in the earlier bundle was the defect; this bundle
is the fix, and the manifest's `excluded` list now holds only the two empty `build.err` files, which are still
correctly excluded because an empty builder stderr means nothing while an empty process list means everything.
`absent` still carries `build_exit:boot-1` and `build_exit:boot-2`, and that too is right: `build.exit` is written
only when the builder refuses. Two filed bundles now sit in the tree, one per head, and neither has been rewritten.

**What the pair `real-guest` green / `windows app` red means here.** Nothing about the guest changed: the two
failing cases are in `PC5.Core.Tests`, which neither `real-guest` nor `build and verify` compiles, and the guest
evidence for this head is as complete as the previous head's. The failures are identical on both platforms, which is the reassuring part
— a defect that reproduces on Linux and Windows alike is a bug in the code and not a question about the host. And
the run is why this cycle stopped describing the C# from reading: a compiler was reachable the whole time, one
`git push` away, and it was right about two things I was not.

**What did not move.** No ceiling, and still no guest started by `PC5.exe`: the session compiles on both platforms
and has executed on neither. `E2` remains the harness's, at `c01ef9e`, now re-derivable from two separate filed
bundles; `E3` is unreached; `M23` and `M24` stay `in_progress`; this record's `level` stays
`application-builds (E1)`.

## Entry 54 — the fix came back red twice, once from a compiler and once from a directory I forgot to stage: `46391793332` / `46391801644` at `b6d959b3c`, green at `3e71258ab`

**What ran.** Two heads, four `windows app` runs and three `build` runs, eleven minutes apart:

```
windows push 46391793332  3 failures: `CS1501`, and `12 != 11` from the gate Entry 53 added
windows PR   46391801644  the same two causes on both hosts (42 s, 10 s, 205 s)
build  push 46391793376   real-guest success 130 s, filing success 11 s → 8db62e2; build + UEFI cancelled at 337 s
windows push 46392638598  all four jobs success at 3e71258ab: `88 of 88 tests passed (0 skipped)`
windows PR   46392650082  the same, four jobs, 8 s / 38 s / 215 s / 7 s
build  push 46392639067   all four jobs success: real-guest 123 s, UEFI 14 m, build and verify 24 m 22 s,
                           filing 8 s → 9da7f6e
build  PR   46392650085   real-guest and UEFI success, filing skipped, and `build and verify` CANCELLED
                           at 10:06:10 by a later push — 118 s after its twin's identical job finished
build  PR   46392650085   real-guest success 120 s, filing SKIPPED (push-only)
```

**The first red was a compiler, and it was about an overload I invented.** `CS1501: No overload for method 'Null'
takes 2 arguments` — I had written `Assert.Null(truncated.Record, "a refusal hands back no image, so there is
nothing to start by accident")`, because the case above it had just taught me that a failure with no sentence under
it is unreadable, and I reached for a message form the way the previous cycle reached for `StringComparison`.
xunit's `Assert.Null` has none — and this is the *second* head running that this exact mistake has been made here:
Entry 52 was red because `Assert.Equal(1, count, "the failure is recorded once…")` bound to xunit's three-argument
`Equal`, whose third parameter is a comparer, and its remedy was the same one (the sentence moved to a comment
above the assertion). Two heads, one habit: a message slot is the most natural thing in the world to reach for, so
natural that I reached for it in the commit whose purpose was auditing a message slot. `Assert.Null` has none.
This is the same rule broken the same way one commit later: `Assert.Contains(…,
StringComparison.Ordinal)`, `Assert.DoesNotContain(…, StringComparison.Ordinal)` and `Assert.True(bool, string)` were
each taken from calls that had already compiled green on a runner, and `Null` was assumed. It is now
`Assert.Null(truncated.Record);` with the reason moved to a comment above it, and every `Assert.` call this cycle
added was audited by arity against overloads this project has already executed — six calls, `Null/1`, `Equal/2`,
`True/2`, `Contains/3`, `Contains/2` with a predicate, `DoesNotContain/3`. The shape is worth keeping: a message
argument is the most tempting thing to invent, precisely because the failure without one is worse to read, and the
sentence belongs in code that runs before the assertion rather than in a slot that does not exist.

**The second red was this cycle's own gate, and it fired at me.** `12 != 11 :
tests/test_pc5_app_structure.py::GuestEvidenceTests is recorded as 12 cases and the file holds 11`, printed by
`Application structure gates` (`141755779240`, 14 s) and again inside the cross-platform job (`141755779101`,
36 s), which runs the Python suite beside `dotnet test` and so carried both causes in one annotation set. The cause
was neither the gate nor the record: my previous commit staged `git add -A -- app docs`, so `record.json`'s
`cases: 12`, the enumeration gate's case list and the gate that reconciles them were all filed — except that the
file being counted was the old one, because the new case lived in `tests/`, which was not staged. `make check` was
green here the entire time, because a local run reads the working tree and CI reads the commit; the gate compares a
recorded number against a **committed** file, which is the one asymmetry a local green cannot see. The fix was to
commit the file. Setting `cases` back to 11 would have made the gate green and lost the enumeration, which is the
failure it exists to catch. This is the fourth instance of one mechanism in this cycle — a test method that does
not run, a tool that files nothing, an empty witness excluded, a directory not staged — and the only one where the
writer was me.

**Green needed arithmetic, because a green job files no tally.** On both Windows twins at `3e71258ab` the step's
own `evidence record` annotation reads `subsystem app-windows, status passed (88 of 88 tests passed (0 skipped))`,
while the job that actually ran `dotnet test` succeeded quietly and printed nothing but analyzer warnings. `88` is
the proof that the added case exists where it is counted: `GuestImageRecordTests.cs` went from 7 `[Fact]`s at
`937d48b3d` to 8 here, it is the only C# test file that differs between those heads, and the red run's total moved
`87 → 88` with zero failures — so the new case ran rather than two old ones having vanished. That arithmetic also
corrects this file: Entry 53 said the project's "pre-existing 79 cases" had been running for cycles, and the true
number is 80, because `87` was `80 + 7` and not `79 + 8`. I subtracted the case count of the *next* commit from the
previous commit's total, which is arithmetic with no instrument in it — the same error class this cycle keeps
finding, in a sentence about how well the cycle measured.

**The launch record came back, and its absence is the finding.** Both Windows twins at `3e71258ab` carry
`launch record: verified: … control frame-lines=12` on the push and `=3` on the PR, `process created=True
pid=10052 exit=0 timedOut=False`, `corehost trace: exists=True bytes=223313`, `[selfcheck] pc5.selfcheck.result
ok`, `PC5.exe: 280576 bytes, sha256 69FAC33312B415E8` — the headless shape the *Next* section already calls closed
at `00fecdf`, so nothing new is claimed about what the application does. What is new is the dependency: the step
runs only on a green job, which is why `937d48b3d` and `b6d959b3c` have no Windows launch evidence at all. A failing
unit test in this repository costs a head its launch witness as well as its tally, and that is a better argument
for a green suite than tidiness is.

**Four bundles, and the two newest were filed by runs that were not wholly green.** `8db62e2` filed
`docs/evidence/real-guest/b6d959b3c/` and `9da7f6e` filed `3e71258ab/`; `verify --bundle` here answers
`20 member(s), verdict e2_earned=True (11/11 criteria met)` for each, exit 0. `46391793376`, the earlier of the
two, had `build and verify` and `UEFI boot` **cancelled** at 337 s by my next push and its `windows app` red, and
still filed: `file-guest-evidence` needs only `real-guest`. A cancelled or red neighbour costs the guest track
nothing, now demonstrated rather than asserted. Meanwhile `46392650085`, the PR twin of the green head, passed
`real-guest` in 120 s and had its filing **skipped** by the `event == push` guard — the second head running where
that guard was observed refusing rather than assumed to, which is the pair that shows it is a rule; a guard that
never fires is indistinguishable from a job nobody wanted. In all four bundles `qemu-after.txt` is present at zero
bytes, `excluded` holds only the two empty `build.err` files, and `absent` holds the two `build.exit` files.

**What did not move.** No ceiling, and no guest started by `PC5.exe`: it ran headlessly on both twins, exited 0,
opened no window. `E2` remains the harness's at `c01ef9e`, re-derivable from four filed bundles; `E3` is
unreached; `M23` and `M24` stay `in_progress`; this record's `level` stays `application-builds (E1)`; and
`build and verify` at `build and verify` at `3e71258ab` was still running when this entry was drafted, and it concluded green 24 m 22 s later — the first head in three with the whole `build` workflow green, and the PR twin's copy of the same job was cancelled 118 s after that, which is a race with a push and not a verdict. Both reds this entry describes are about the record — a message argument and a `git add`
path list — and neither touches what the product does, which is the difference between a cycle that failed and a
cycle that was wrong.

## Next — a person, a clean host, a green `build`, then firmware

1. **Read the paired `build` job at the host-capability fix, and only then say the suite is green on CI.** The
   launch step's own question is closed at `00fecdf` — the state line `started=True exit=0 timedOut=False
   initialized=True marker-chars=75 record=True` arrived inside `launch record:` beside a green step, on both
   twins — and that closes §11's acceptance criterion and nothing else. The open CI fact is that `build and verify`
   was red on one twin of the same commit for a reason inside `tests/test_tss64.py`: a module-level `mmap` demand.
   The fix must be seen green before this file says anything about the hosted suite.
2. **Do not read the verified launch as the milestone.** M23's first acceptance line is *"starts to a navigable
   window with no dialog and no crash"*. `no crash` is measured on hosted runners now — `exit=0` on two of them.
   `no dialog` is *inferred*: the sweep that reads a box belongs to the deadline, and a child that exits in
   milliseconds leaves no deadline, so no run ever witnessed an empty desktop. `navigable window` has never been
   observed by anything in this repository, because no CI runner has a desktop to look at.
3. **The physical validation has a new thing to check, and it is the cheapest claim in this file.**
   `docs/engineering/WINDOWS_VALIDATION.md` section 1 lists installing the Windows App Runtime as a prerequisite; a
   host that never installed one should now launch `PC5.exe`. That is a person's ten-minute experiment, and it is
   the only way the self-contained build stops being an inference about deployment.
4. **Everything above `E1` needs a guest, and the guest needs firmware this project does not have.** No property,
   instrument or channel can move that line, and the ceiling vocabulary exists to make the attempt visible when
   someone tries. `docs/research/PS5_FIRMWARE_AND_PUP.md` now carries the direct proof for the firmware half: the
   LFS batch API answers `Object does not exist on the server` for the pointer in the tree, with and without a
   credential, so the analysis resumes where the payload lives and not here.

## Entry 55 — the builder learned to run where the kernel is not its own, and the Windows job that would use it was written: `fbe77c7`, and `app-guest-boot` before its first run

**Why this entry is in a launch-evidence file at all.** `fbe77c7` corrected what the Windows job says it did not
prove, and the correction named the real limit: no job in this repository passes `--guest-boot`, and the emulator
backend is built and unit-tested on Windows but never executed there. That sentence is only survivable if some job
can go and execute it, which needs two things this repository did not have — a builder that runs on a Windows host,
and a job that provisions an emulator.

**The builder half is measured here, because it can be.** `tools/guest_image.py` had four Linux-only assumptions:
`$env:CC` on Windows is `zig cc -target x86_64-linux-musl` and `subprocess` would treat the whole string as a
program name; `uname(1)` does not exist; the unreadable-kernel refusal called `os.getuid`, which is not a Windows
call at all; and `kernel.origin` asserted "the host distribution's Linux kernel" about a kernel the job had just
downloaded. The four fixes are `compiler_command()` (one splitter, used by the compile, the `--version` probe and
`init.compiler`; `shlex` with `posix=False`, because POSIX mode eats the backslashes of a Windows path),
`host_identity()`, a `getattr(os, "getuid", …)` guard, and `--kernel-origin`. The default origin sentence is
unchanged and pinned byte-for-byte by a new gate, because §6 of `docs/research/PS5_SYSTEM_SOFTWARE_MAP.md`, this
file and the window's own `OriginOf` all quote it. `tests/test_guest_image.py` went from 12 cases to 16 and reports
`Ran 16 tests OK`; `record.json`'s gate entry for it was recomputed by the same regex its own understatement gate
uses, and that gate passes.

**The job half is not measured, and says so in its own text.** `.github/workflows/windows-app.yml` gains
`app-guest-boot`: it depends on `app-windows` with `if: always()`, re-derives `SHA-256(PC5.exe)` from the
downloaded artifact and refuses unless that digest is in the packaging job's own `app-hashes.txt`, provisions QEMU,
an Alpine netboot kernel and a cross-compiler — each step ending the job with a named reason rather than skipping —
builds the image with `--kernel-origin`, re-checks it with the builder's own `--check`, and runs the shipped
launcher three times: `test-backend` (which must refuse `--guest-boot`), a builder record whose `kernel.kind` names
PS5 material (which `GuestImageRecordReader` must refuse before an emulator is named), and the real run. Every
judgement is read out of files — each run's own `pc5.log`, `logs/guest-serial.log`, `reports/guest-session-*.json`
— because `GuestBootRun` writes its verdict through `FileLog` and `PC5.exe` is a `WinExe`. `on.push.paths` and
`on.pull_request.paths` gained `tools/guest_image.py` and `tools/guest_init.c` so a builder change can redden it,
and `test_the_windows_job_cannot_be_erased_by_the_portable_one` was rewritten to *check* a consumer of the
measurement job (`always()` at job level, and a step that reads `needs.app-windows.result`) instead of forbidding
one.

**Two errors this step caught before a runner had to.** The first was this file's own note claiming `--guest-boot`
takes `--guest-serial`, `--guest-out`, `--guest-hold` and `--guest-timeout` and prints "after stop: no surviving
processes" to stdout: none of that exists — `GuestBootRun.Argument` is one flag and the hold is
`PC5_GUEST_HOLD_SECONDS` — and the draft was rewritten against the 169-line source. The second was a real PowerShell
parse error in the draft (`"$art: …"` inside double quotes reads as a scoped variable), caught by
`test_pc5_app_structure`'s existing colon-interpolation gate on its first use against code nobody had compiled.

**What did not move.** `app-guest-boot` has never run, so nothing it will print is claimed here; no `record.json`
run entry was added or edited, and this file's `windows_guest_boot` measurement is left as the measurement of the
run that filed it. `make check` reports `Ran 1625 tests … OK (skipped=141)` — 1621 plus the four builder gates —
and every hosted head at `fbe77c7` is still being read.
## Entry 56 — the fifth job's first run ended at its fifth step, and the reason was a number this file had already explained: `46416934222` / `46416947980` at `3507034e6`

**What ran.** The first execution of `app-guest-boot`, on both twins of the push that added it:

```
windows app  push 46416934222  structure-gates success  core-portable success  app-windows success
                                PC5.exe starts, holds and stops a real guest   ->  FAILURE at step 5
windows app  PR   46416947980  the same two failures on the same head
build        push 46416934247  real-guest + filing succeeded (bundle `3507034e6`, 20 members, 11/11 met);
                                the run as a whole is recorded `cancelled`, from the bundle push landing on it
build        PR   46416948069  success
```

`app-windows` said what it always says — `status passed (88 of 88 tests passed (0 skipped))`,
`ceiling: application-builds (E1); no guest of any kind ran here` — and the guest job died before it could
contradict that.

**The precise cause, which is a number and not an environment.** The job's fifth step re-hashes `PC5.exe` inside the
downloaded artifact and requires the digest to be one its producer filed. The first draft asked `app-hashes.txt` for
all 64 hex digits. That file is written by the packaging job as
`"{0,-12} {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.Substring(0,12), $_.Name` — **twelve** digits and
a name, because it is a directory listing; the same step prints the full digest into its own annotation and into
`build/app-sha256.txt`, whose contents reach the record as `--artifact "sha256:<64>"`. The annotation the run filed
is therefore a true sentence about a false expectation: the artifact's own copy of `PC5.exe`, found at
the path the packaging job built it under, was "not the file whose digest the packaging job recorded". The
binary it refused was `280576` bytes at
`37C6E6F9E5C6599AFB448A4219329AC256B0A05AA37C06E010455F38EC0D5236`, and the manifest line beside it reads
`37C6E6F9E5C6 PC5.exe` — the same file named in `hashed siblings: 5 file(s)`. Nothing about the runner, QEMU,
Alpine, zig or the guest was ever reached: provisioning, the image build and all three runs are `skipped`.

**Classification, stated in the vocabulary this repository uses.** *Workflow defect* — a consumer written against a
producer's file without reading the producer. The experiment is **inconclusive**, not failed: the question "does
`PC5.exe` own a real guest lifecycle on a Windows runner" was not asked, because the job stopped while identifying
the binary to ask it of. No ceiling moved, no evidence level was approached, and the run is preserved as filed. The
one product-shaped fact the run did produce is a confirmation of the packaging job's own claim, unchanged.

**What the fix is.** Three changes, all in the job, none in an acceptance criterion:

- the tie is now made where the full digest is actually filed — the artifact's own `app-windows-evidence.json`,
  through `launch.sha256` and any `sha256:<64 hex>` entry in `artifacts[]` — with `app-hashes.txt` cross-checked at
  *its* width, and the step says which of its two instruments tied the bytes;
- a digest file that lists no `PC5.exe` line, a record that files no digest, and a digest that disagrees are three
  separate refusals with three separate sentences, because "the artifact changed shape" and "someone built a
  different binary" need different fixes;
- the upload step is now conditioned on `steps.exe.conclusion != ''` instead of a bare `always()`, and every refusal
  from the digest step onward appends its reason to `build/guest-boot/refusals.txt`. That is why this run reported
  *two* failures: the second annotation was `No files were found with the provided path`, a red herring produced by
  asking an artifact to carry files for a run that had not provisioned anything.

**Two guards written because the run showed the job could lie about its own fixture.** Each run now reads its
`settings.json` back out of disk and files `backend_read_back` / `record_read_back`, and the verdict block requires
the emulator run to read back `qemu-generic-guest` and the default run `test-backend`, with each control aimed at
the record file its name claims. The store deserialises with a camelCase naming policy, so a settings file written
with PascalCase keys would have bound to *nothing*, and the "positive" run would have reported a refusal to run a
guest while this job narrated a backend selection. An absent-or-misbound fixture now says so in its own field.

**The gate, and the check that it is not decoration.** `tests/test_ci_annotations.py::WiringTests` (now 14 cases)
gained
`test_the_guest_job_ties_the_binary_to_a_digest_the_producer_actually_records`, which reads the producer's
`Substring(0, N)` out of the packaging step, requires the consumer to compare at exactly that width, forbids any
`$hash` comparison against the listing, and requires `app-windows-evidence.json` and `launch.sha256` to be named.
It was then run against `git show 3507034:.github/workflows/windows-app.yml` and **fails** there — three ways, not
one — which is the only reason a gate over YAML text is worth its maintenance cost. `record.json` gained a
`gates_added` entry for that class, its `case_names` recomputed by the same regex the understatement gate uses.
## Entry 57 — the fifth job's second run never started, and the only thing it filed was a red herring: `46456886621` / `46456903427` at `aacc214`

**What the run said, and what it meant.** `app-guest-boot` failed at `Provision QEMU` on both twins, and its whole
annotation set was three lines: a Node-20 warning, `No files were found with the provided path`, and
`Process completed with exit code 1`. From the outside that indicts the runner. The real cause was one character
in this job's own script: a refusal message written as `'… so PC5's own probe would refuse it …'`, where the
apostrophe closes the single-quoted string, the parser rejects the block, and *no statement in the step runs*. A
step that never starts files nothing — not its `::error::`, not its log, not the refusal line the previous entry's
`refusals.txt` was added to carry — so the only substantive annotation came from the artifact step complaining
about files that had never been created.

**The half of the fix that matters for evidence, and the half that matters for the product question.** The digest
step, which §82's entry left repaired, was observed working on a runner for the first time:
`PC5.exe under test: 68B6795E5DAAD3A30CAF651923EBD614DEDB1DEDAE2605B2727F41DDF50FC077, 280576 bytes, tied to the
packaging job by 1 digest(s) filed in app-windows-evidence.json`. That is the full 64-hex digest re-derived from
the artifact's bytes and matched against the record the packaging job filed into the same artifact — the tie this
job needs before any guest claim can be attributed to a binary it built. Nothing after it executed, so the question
this record exists to answer is untouched: `PC5.exe` started no guest on this run either, and the launch
sequence's ceiling line is unchanged.

**What was added, in the vocabulary this file uses.** Not a softer expectation — a louder instrument. The job now
begins with `Parse every PowerShell step of this job before letting any of them run`, which extracts each of
`app-guest-boot`'s `run: |` blocks out of the checked-out workflow and hands them to the runner's own
`Parser::ParseInput`, failing with line, column and the parser's message before provisioning, and failing *also*
if it extracted fewer than six blocks, so a gate cannot certify scripts it did not read. Alongside it, the
portable half: `LaunchEvidenceTests` (29 cases now) walks every `pwsh` block of both jobs and flags a closing
single quote followed by a letter, which is what a stray possessive leaves behind. It was checked against
`aacc214` — where it finds exactly the two lines that broke, both injected in the same edit — and against this
tree, where it finds none, and it also requires the parse step to precede the provisioning steps.
`record.json`'s entry for that class went 28 → 29 by recomputation, and the understatement gate reported the
discrepancy before the commit was made, which is the fourth time that metagate has been the reason a number in
this file is true.

**What did not move.** No boot, no hold, no shutdown, no orphan check: provisioning never began, so the
application's own execution path was not exercised and nothing about it is disconfirmed either. `E2` stays the
harness's at `c01ef9e` (now re-derivable from nine verify-clean bundles, newest `aacc21406` from run
`46456886561`), `PC5.exe` stays `application-builds (E1)`, and `M23`/`M24` stay `in_progress`.
## Entry 58 — the job's own parse gate caught the job's own next bug, which was a step reading its own output: `46459142100` / `46459155506` at `56f8556cb`

**One paragraph, because the launch path is untouched and the finding is about a channel.** The third attempt at
`app-guest-boot` failed in `Parse every PowerShell step of this job before letting any of them run`, and — unlike
Entries 56 and 57 — failed with a sentence: `parse failure in this job's own script: step 7 at 31:50 -- Use \`{\`
instead of \`${\` in variable names`. The offender was the image step's closing notice interpolating
`steps.image.outputs.record_sha256`, an output of the step doing the interpolating; GitHub resolves nothing and
passes the expression through as text, and PowerShell stops parsing on the leading dollar-brace. The gate that
§83's entry added, written the cycle before, is what turned that into four minutes instead of another invisible red,
and the refusal log the same cycle added is why the upload step succeeded for the first time.

**What changed because of it.** The interpolation is gone (one PowerShell variable, computed once, feeding both
`GITHUB_OUTPUT` and the notice), and the *class* is now gated: `WiringTests` (15 cases) refuses any step that reads
a `steps.<id>.(outputs|conclusion|outcome)` no earlier step of the same job wrote — including inside `if:`, where
the same mistake resolves to empty, which means `false`, which means a step that existed to collect evidence simply
does not run. Verified against `git show 56f8556:…` (one hit, the line above) and against this tree (none).
`record.json`'s entries for `WiringTests` and `LaunchEvidenceTests` were both recomputed by the gates' own regexes.

**What this record still has no answer to.** The application-owned guest lifecycle: provisioning never began, so no
emulator was named, no image was built, and neither the shipped-default control nor the PS5-material control ran.
`PC5.exe` remains `application-builds (E1)`; `E2` remains the harness's at `c01ef9e`, re-derivable from the ten
verify-clean bundles in `docs/evidence/real-guest/`; `M23`/`M24` stay `in_progress`; and the interactive-desktop
procedure in `docs/engineering/WINDOWS_VALIDATION.md` is still the only way a window is ever certified.
## Entry 59 — the parse gate died of a parse error, and the step named `Say what this job proved` was found proving nothing: `46461278388` / `46461298572` at `48b60d8`

**What the run said.** The fourth attempt failed at step 4 on both twins — push `46461278388` (job `142000905853`)
and PR `46461298572` (job `142000474284`) — in 2 s. Steps 5 to 12 were `skipped`, the upload step failed with the
missing-files complaint Entry 57 documented, the verdict step went green, and the other four jobs of both runs were
green. The annotations were the Node-20 warning and that red herring, and — the point — **no** `parse failure in
this job's own script` line. Entry 58's gate reports the line and column of anything the host's parser rejects, so
silence from it means the gate's own script was the thing that did not parse. It was: its final statement was
`Add-Content -Path $env:GITHUB_OUTPUT -Value 'parsed=' + $blocks.Count`, and in command-argument position a
PowerShell argument ends at the literal, which leaves `+` as an unexpected token and rejects the whole block. Not
one statement of the step ran, which is also why `refusals.txt` did not exist for the upload step to find: the
`Add-Content -Path $notes` beside it never executed either. A reporter of a class of defect has to be a member of
the class it forbids, and this file now says so twice, because Entry 57 and Entry 58 are the same lesson in
different costumes.

**The answer the brief asked for, in one line.** Genuine QEMU provisioning, or another workflow defect? Another
workflow defect — the third distinct one in four runs, all of them mine, all of them before step 7 — so the
experiment remains unrun and provisioning on a hosted Windows runner remains **unmeasured**: no presence check
executed, no `Get-Command` resolved an executable, no package manager was invoked, nothing was handed to
`PC5.exe`, no image was built, and neither negative control ran. The one environment fact readable without a run is
that the `windows-2022` image documents no QEMU at all (its only emulators are Cosmos DB, the Visual Studio compute
emulator and the Android one), lists Chocolatey 2.7.5 under Package Management, does not name `winget` anywhere,
and marks MSYS2 pre-installed but *off PATH* — so of the two installers step 7 tries, one is documented on the
image and the other is not. That is the image's contents, not the runner's permissions or egress, and step 7 is
still the only thing that can measure either.

**What this job got away with saying, which is the finding worth more than the bug.** Its last step printed a
`proved:` block of five sentences, unconditionally and in green, on a run where no binary had been chosen:
including that `PC5.exe`, chosen by SHA-256 from the packaged artifact, had started a real Linux guest through its
own `EmulatorGuestBackend`. Those were literals in a script, not claims derived from the job, and a reviewer
reading the step list would have found a green final step in a red job. A pass that colours itself inside a failure
is worse than a skip — a skip is honest about being empty — so the step is rewritten to print each affirmative
sentence only from inside a guard that reads back the stage's own output, to print `STOPPED AT` with the reason for
every stage that produced nothing, to print `NOTHING was proved about a guest on this run` when the boot id is
absent, and to echo the named refusals out of `refusals.txt` when that file exists. The parse gate gained
`id: parse` so the verdict can name the step that killed the job, which is what this entry has been reconstructing
by hand from the step list.

**The two gates, and the arithmetic that proves they are not captions.** `WiringTests` (16 cases) now carries
`test_an_affirmative_claim_in_the_verdict_sits_inside_the_guard_that_earned_it`, which requires the six stage
probes to be read back and refuses an affirmative claim printed at the top level of that script — the guard is the
only thing between "this ran" and "this is written down", so the indentation is the evidence. Non-vacuity was
proved by un-indenting one claim and watching it fail. `LaunchEvidenceTests` (30 cases) now carries
`test_pwsh_blocks_hold_the_three_things_a_parser_would_reject`: balanced brackets, even single quotes, and never a
quoted literal followed by an operator in argument position. Scanning the whole file for those was tried first and
flagged a bash `case 8.0.4*)` pattern, so it reads only blocks preceded by `shell: pwsh` (21 of them, with the
count asserted so a subset cannot consent on the whole), finds exactly the line that broke `48b60d8`, and finds
nothing here. Both counts went into `record.json` by recomputation, and the understatement gate reported
`29 != 30` before the commit was made — the fifth time that metagate, not memory, is why a number in this file is
true. One more thing, small and same-shape: the compiler step had a second refusal-log line written *after* its own
`exit 1`, unreachable by construction, and it is gone.

**What did not move, and what the next run must say.** No guest, no hold, no stop, no orphan answer;
`PC5.exe` stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`, re-derivable from the eleven
verify-clean bundles in `docs/evidence/real-guest/` (newest `48b60d836`, re-run here: `20 member(s), verdict
e2_earned=True (11/11 criteria met)`); `M23`/`M24` stay `in_progress`. Phase 2 — hashing the initramfs the emulator
is handed and comparing the marker's nonce exactly rather than by prefix — is deliberately still unstarted, per the
rule that the product's evidence may not be improved while the job that would test it cannot yet run.

## Entry 60 — provisioning ran for the first time, and what the runner refused to be was a filename: `46480709648` / `46480728559` at `d24dca6`

**The sentence this record has been paying five cycles for.** `Provision QEMU` executed. The parse gate above it
reported green — `10 PowerShell steps of app-guest-boot parse cleanly under the runner parser` — the digest step
named the binary, and step 7 ran for about two and a half minutes and then refused, on both twins (push
`46480709648`, job `142069288727`; PR `46480728559`, job `142069332067`), with the reason in an annotation:

> `C:\Program Files (x86)\Android\android-sdk\emulator\qemu\windows-x86_64\qemu-system-x86_64.exe` answered
> nothing to `--version`; PC5's own probe would refuse it for the same reason, and a banner this job invents would
> be a claim about a binary it cannot name

**Read it precisely, because two sentences are in play and only one is true.** The hosted `windows-2022` runner
*does* carry a QEMU-shaped executable — the Android emulator's fork, filed inside the SDK, which is what §85's
reading of the image documentation missed while correctly noticing that the image lists no QEMU of its own. What
this run establishes is that this executable cannot identify itself on the one question `ProbeAsync` asks it, and
that both the job and the application refuse it for that reason: the first time in this record that the
application's identity rule has been applied to a real binary on a real host, and the first time a guest-boot red
has been a fact about the environment rather than about my script.

**The defect the run exposed is subtler than a parse error, and it is the one that matters.** The step searched for
a file *named* `qemu-system-x86_64.exe`, recursed four roots, took `Select-Object -First 1`, and accepted what came
back on the strength of the name. A candidate had then been chosen, so `choco install qemu` never ran: the run
cannot say "an emulator cannot be installed here", only "the first file matching a name is unusable", and the
brief's question — can the emulator be *obtained* on this image, with what permissions and what feed result — is
still open. Accepting a provisioning candidate on a filename is the same family as the last five entries: a check
that passes for the wrong reason, in this case in the selection rather than in the message.

**What changed, in the vocabulary this file uses.** One acceptance test, applied to every candidate before and after
the install, asking only what PC5 asks: run it with `--version`, take the first non-empty line, require it to match
`QEMU emulator version`. No first-hit exit anywhere in the search; candidates from named install directories plus
the Chocolatey library to a bounded depth; `winget` measured with `Get-Command` rather than assumed, in either
direction; `choco_exit` filed to the step output *before* any refusal, so the next run reads as a statement about
the feed and the runner's permissions and not about my search; every rejected candidate appended to
`refusals.txt` with its reason and named in the error annotation; and the refusal still ends `exit 1`. The verdict
step's lines became `::notice::` annotations, because this run showed again that its log output — including the
derived ladder Entry 59 introduced — does not reach the API that reaches this file (EXP-T).
`LaunchEvidenceTests` gained
`test_an_emulator_is_accepted_on_its_banner_and_never_on_its_name` (30 to 31 cases), which fails six ways against
`d24dca6` and not at all here; the understatement gate reported `30 != 31` before the commit, the sixth time it is
the reason a number in this file is true.

**What this record still has no answer to.** No kernel fetch, no compiler, no image, no record re-check, no
handover of a verified binary to the application, no backend selection, no launch, no guest init, no marker
observation, no hold, no graceful stop, no orphan check, no report; neither negative control ran. `PC5.exe` remains
`application-builds (E1)` — chosen by digest on both twins, 280576 bytes each, `30CB5A95…` and `4E03095B…` for one
commit, the size agreeing and the digests not, which is the record's own argument for full digests restated on the
tie itself; `E2` remains the harness's at `c01ef9e`, re-derivable from eleven verify-clean bundles; `M23`/`M24` stay
`in_progress`; and Phase 2 — the initramfs digest and the exact nonce comparison — stays unstarted until the job
can reach a guest to verify.


## Entry 61 — the emulator came back green, and the next red was a header test this job had typed for itself: `46483729943` / `46483741171` at `5f27245`

**What arrived.** `Provision QEMU` succeeded on both twins (push job `142079879574`, PR job `142080685592`), the
first green provisioning step this job has ever had, and it arrived with the reason it was allowed to be green:
`QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4) at C:\Program Files\qemu\qemu-system-x86_64.exe …
1 candidate(s) were refused for failing it, and choco returned 0`. So the environment question Entries 56 to 60
kept deferring now has a measured answer, and it is the optimistic one that was never assumed: the hosted
`windows-2022` runner can be given an emulator by the package manager its image documents, that emulator
identifies itself in the words `EmulatorGuestBackend.ProbeAsync` requires, and the Android emulator's fork — the
candidate that fooled a filename search one cycle ago — is refused by the banner test. Nothing was traded away to
get it: no Linux host, no emulator run outside `PC5.exe`, no skipped step, no `continue-on-error`.

**What the ladder looked like from outside.** Because the verdict step now writes annotations instead of log
output, this entry is the first one in this file that copies the run's own stage list rather than reconstructing it
from step conclusions: the binary, chosen by digest (`FAE36EA6…` on the push, `7F86A617…` on the PR, 280576 bytes
on both, tied to the packaging job by one filed digest each time); the emulator; then `STOPPED AT: no third-party
kernel was fetched`, `STOPPED AT: no compiler able to emit a Linux ELF`, `STOPPED AT: no image was built by the PC5
builder and re-checked`; then the standing limits. `docs/TEST_RESULTS.md` §86's list of what had not been reached is
therefore still the list, with one item removed: the emulator.

**The red, and why it is a worse kind of mistake than the last five.**
`D:\a\PC5\PC5\build\guest\vmlinuz-provisioned is not a bzImage (no 'HDR' signature at 0x202)`. The step had
written its own identity check — three bytes at 0x202 against `H`, `D`, `R` — where the boot protocol says `HdrS`
(`0x48 0x64 0x52 0x53`), so it could not pass for any kernel from any mirror; and its comment claimed the builder
tests the same signature, which is not what `kernel_version` does (it searches a version string in the 0x200–0x280
window). The consequence for the record is the uncomfortable part: this run does **not** say the fetch produced a
bad file. The fetch worked; the step refused the file before the program that had to use it ever looked at it, and
filed a red that a reader could have taken as a fact about Alpine's mirror. Five previous defects passed things that
should have been refused; this one refused a thing that might have been passed. Both are the same error — a rule
kept somewhere other than where it is enforced — and only one of them shows up as a green.

**What changed, in the vocabulary this file uses.** A capability, not a patch: `tools/guest_image.py` gained
`--identify-kernel`, which answers with the builder's own `kernel_identity` and prints path, size, SHA-256, version
and identity source as one JSON line, exiting 3 where a build would have had to record `unread-from-bzImage-header`,
4 for a file present and unreadable, 2 for a file that is not there. The kernel step asks it and does nothing else
to decide: it files `version` and `identity_source`, refuses with the tool's exit code and last line quoted into the
annotation, and then re-reads the bytes with `Get-FileHash` and refuses if the digest or the size disagrees with
what it was just told. The image step's origin sentence quotes that version rather than the mirror's name. The
harness's own numbers moved because the tool did: `GuestImageTests` 16 → 18 (one case comparing the mode's fields
against a real `--build` of the same fixture, with the digest and size recomputed in the test rather than quoted;
one keeping the three refusal states distinct), and `LaunchEvidenceTests` 31 → 32 with the case that requires the
step to ask, to file what it was told, and to read no offset literal in its code — comments excepted, since the
sentence describing a mistake is what stops it being repeated. `record.json` was recomputed by the understatement
gate, which reported `31 != 32` first; that is the seventh time this file has been corrected from the tree.

**What this record still has no answer to.** Whether the netboot file this job downloads is a kernel the builder can
name is the next run's question, and this entry does not pre-empt it. No image, no verified record, no handover, no
backend selection, no launch, no guest init, no marker, no hold, no graceful stop, no orphan answer, no report; both
negative controls unrun. `PC5.exe` stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`,
re-derivable from twelve verify-clean bundles (newest `d24dca671`); `E3` unreached; `M23`/`M24` `in_progress`; and
Phase 2 — hashing the initramfs that the emulator is handed, and comparing the marker's nonce exactly rather than by
prefix — remains unstarted until the job can reach a guest whose evidence would be worth hardening.


## Entry 62 — the run said exactly where it stopped, and the reason it stopped was a parenthesis I trusted to continue: `46486413592` / `46486422837` at `981a273`

**The instrument worked; the script did not.** Attempt 7 failed in its own parse gate, on both twins (push job
`142089955901`, PR job `142094497621`), and the annotations carried everything: the gate named the step, the line
and the column and quoted the text (`step 5 at 27:63 -- Missing closing ')' in expression`, then `Unexpected token
')'` one line later), and the verdict step printed the stage ladder as notices — `STOPPED AT: the parse gate of this
job concluded 'failure'`, `STOPPED AT: no PC5.exe was named by digest`, `NOTHING was proved about a guest on this
run: no emulator was provisioned, so PC5.exe started none, and there is no marker observation, no hold, no graceful
stop and no orphan answer to report`, and the four standing limits. This is the first entry in this file that copies
a run's own account of where it stopped instead of rebuilding it from step conclusions, which is the whole point of
the last four cycles of plumbing.

**What the run does not say.** Nothing about the kernel. Step 7 never executed, so §87's open question — whether
the netboot file this job fetches is a kernel the builder can name — is untouched, and §87's measured answer about
the *emulator* (choco returning 0, QEMU 11.1.0 identifying itself, the Android fork refused) is neither confirmed
nor contradicted by this run. Seven attempts, seven distinct causes, and the provisioning depth reached is still
exactly one step past the binary.

**The cause, and the discovery underneath it.** `Set-Content -Path (Join-Path $env:GITHUB_WORKSPACE` with the path
on the following line: PowerShell ends a command *argument* at a line break even with a parenthesis still open, so
the block never parsed. The line is now two statements, and `$identityPath` carries the value. But the finding that
matters for this record's honesty is the one that surfaced while fixing it: the workflow's own case for this class,
`test_multiline_commands_are_continuations_not_new_statements`, had been reading **4 of the file's 40 steps** — its
job split ended at `\|$`, and in multiline mode that alternative matches the first empty line, so every job body was
cut to its opening lines while the case reported consent — and its bash marker test asked for two backslashes where
every continuation in the file uses one. Neither half had ever been wrong in a way a reader could see, because a
gate that reads a prefix and a gate that read the file both print `OK`.

**What was added.** The split now ends at `\Z`; the case asserts its coverage before it is allowed to be silent
(`assertEqual(seen, total steps)`, the same assertion added to the sibling step-walk, which was unaffected because it
was written line-by-line); and the rule that would have caught this line is added to the case — in a `pwsh` block, no
line may end with an unbalanced `(` in argument position. Both directions checked: 40/40 steps read, one hit at
`981a273`, zero here. `WiringTests` stays 16 cases, since the change deepened a case rather than adding one, and the
understatement gate — which is the only reason the counts in the entries above are true — had nothing to report for
the first time in seven cycles.

**What this record still has no answer to.** Everything downstream of the binary: no kernel verdict, no compiler, no
image, no record re-check, no verified handover, no backend selection, no launch, no guest init, no marker, no hold,
no graceful stop, no orphan answer, no report, and neither negative control run. `PC5.exe` stays
`application-builds (E1)`; `E2` stays the harness's at `c01ef9e`, re-derivable from all thirteen bundles in
`docs/evidence/real-guest/` (each re-verified while writing this entry: 13 of 13 at exit 0, 20 members,
`e2_earned=True (11/11 criteria met)`; newest `5f2724557`); `E3` unreached; `M23`/`M24` `in_progress`; and Phase 2 —
the initramfs digest and the exact nonce comparison — stays unstarted, because the job still cannot reach a guest
whose evidence would be hardened by it.


## Entry 63 — the emulator said the same thing twice, and the kernel answer became the application's own: `46489234210` / `46489242693` at `e8fac37`

**Repetition is what turns a result into a fact.** `Provision QEMU` is green on a second consecutive attempt (push
job `142099614136`): `QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4) at
C:\Program Files\qemu\qemu-system-x86_64.exe … 1 candidate(s) were refused for failing it, and choco returned 0`,
with the binary named first (`2DAF27CC3D84DA5C0705EC5992368C21A5A7DBD00F3E949CD61B876224453AEB`, 280576 bytes, tied
to the packaging job by one filed digest). So §87's answer is a property of the hosted `windows-2022` image and not
one lucky afternoon: an emulator PC5's own probe will accept can be installed by the package manager the image
documents, and the Android emulator's fork that fooled a filename search is refused by the banner test. Nothing was
traded to get this — no Linux host, no emulator outside `PC5.exe`, no skip, no `continue-on-error`.

**Step 8 refused, and refused with the application's rule rather than a shell's.** `the PC5 builder cannot name
D:\a\PC5\PC5\build\guest\vmlinuz-provisioned as a kernel (its own exit 3)`, quoting `guest_image.py`: no version
string in the 32-bit boot protocol header window, and no version in the saved name. The overreaching sentence from §87
("is not a bzImage") is gone; what remains is what the tool can see, and it is enough to stop here, because the same
reader is what `--build` uses to fill `kernel.version` — a build would have recorded `unread-from-bzImage-header`
with source `none`, and E2's attribution criterion compares the recorded version against the guest's own serial
banner. An unnameable kernel is a boot no one can attribute.

**What this record refuses to conclude, and why that is the entry.** Two explanations fit: the pinned URL served
something that is not a kernel, or it served a real kernel whose name and header this tool cannot reach. The
annotation cannot distinguish them, because the file's own description — how many bytes arrived, its digest, its
first sixteen bytes — went into `build/guest-boot/guest-kernel-identity.txt`, and the artifact blob host is
unreachable from where this file is written (EXP-T). A refusal that hides the size of what it refused is a refusal
that cannot be audited, so the step now puts those numbers where they can be read: `::notice::fetched <n> bytes from
the pinned URL, sha256 <digest>, before any identity test` on arrival, and the builder's JSON plus the leading bytes
inside the error annotation and `refusals.txt`. The gate case that owns this step was deepened to require all three
(`LaunchEvidenceTests` stays 32 cases, `WiringTests` 16, and the understatement gate had nothing to correct for the
second cycle running — silence it has earned, not silence by omission).

**The ladder, from the run itself.** binary by digest; emulator; `STOPPED AT: no third-party kernel was fetched, so
there was nothing to boot`; `STOPPED AT: no compiler able to emit a Linux ELF`; `STOPPED AT: no image was built by the
PC5 builder and re-checked`; then the four standing limits. Eight attempts, eight distinct causes, and the guest chain
below the kernel has never executed: no image, no record re-check, no verified handover, no backend selection, no
launch, no guest init, no marker, no hold, no graceful stop, no orphan check, no report, neither negative control.

**Ceiling.** `PC5.exe` stays `application-builds (E1)`. `E2` stays the harness's at `c01ef9e`, re-derivable from all
fourteen bundles in `docs/evidence/real-guest/` — re-verified while writing this entry, 14 of 14 at exit 0, 20
members each, `e2_earned=True (11/11 criteria met)`, newest `981a2733f`. `E3` unreached; `M23`/`M24` `in_progress`;
the interactive desktop still belongs to `docs/engineering/WINDOWS_VALIDATION.md` and a person. The next question is
about the *source* of a third-party kernel, not about the check: obtain one the builder can name — and if the answer
is the `filename` fallback rather than a header read, the record will say `identity_source: filename`, which is
weaker evidence labelled as weaker evidence rather than weaker evidence sold as strength. Phase 2 — hashing the
initramfs the emulator is handed and comparing the marker's nonce exactly — remains deliberately unstarted while the
job cannot reach a guest whose evidence would be hardened by it.


## Entry 64 — the kernel refusal became auditable, and the file that caused it was named by a mirror rather than by a reader: `46491203211` / `46491213063` at `3ac0977`

**What one more number bought.** Nine attempts in, `app-guest-boot` reached step 8 on the push twin (job
`142106345095`) and filed a refusal a reader can actually judge: `{"bytes": 10863616, "identity_source": "none",
"kind": "unknown", "sha256": "be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e", "version": null}`,
its first sixteen bytes `4d5a0000…`, and `fetched 10863616 bytes from the pinned URL … before any identity test`.
Steps 1 to 7 were green, including `Provision QEMU` for the third consecutive attempt — same
`QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4) at C:\Program Files\qemu\qemu-system-x86_64.exe`,
`choco returned 0`, one candidate refused for failing the banner test — and the binary named by digest
(`262DD7C5BAA6472F6137A5787C98CEAEDF1FCE39E74EF07AD3A8A337FDF325F1`, 280576 bytes, one filed digest tying it to the
packaging job).

**The comparison that settles the reading is already in this repository.** `docs/evidence/real-guest/981a2733f`,
`boot-1/guest-evidence.json`: the kernel that booted a guest to completion under the harness's E2 criteria was
`/boot/vmlinuz-7.0.0-1020-azure`, 17,217,928 bytes, `version: 7.0.0-1020-azure`, `version_source: filename`. A real
Ubuntu distribution kernel that the same `kernel_identity` could not name from its header either. So
`identity_source: none` here is not evidence that the mirror served junk — 10.8 MB of `MZ`-prefixed bytes arrived —
it is evidence that this job saved the file under a name carrying nothing (`vmlinuz-provisioned`) *and* that the
header field this reader prefers is unreliable on modern distro builds, which is why the fallbacks exist at all. The
blocker is a naming problem at the source, not a QEMU problem, not a permissions problem, and not a check to be
loosened.

**What was not done, deliberately.** No acceptance rule changed: `--identify-kernel` still refuses exactly where
`--build` would have recorded `unread-from-bzImage-header`, and E2's attribution criterion compares the recorded
version with the guest's own serial banner, so a boot from an unnamed kernel would have failed later and said less.
Renaming the download to satisfy a gate would have been the same error as §87's invented signature test, mirrored:
a name treated as a measurement. The next cycle's decision is the *source* — a kernel arriving under the name its
distributor gives it, recorded as `identity_source: filename`, which is precisely the labelled weaker evidence the
harness's own bundles already carry; or a version read from something that is not a name, which would be stronger
than anything filed so far.

**What was added, then.** The refusal quotes the boot-protocol window (the 95 bytes from 0x1f1, where `HdrS` and the
version field live) beside the leading bytes, the size and the digest, in the annotation and in `refusals.txt`: `48647253` (`HdrS`) with an empty version at 0x236 is "a Linux bzImage its packer left unlabelled", a window of PE tables is "not a
boot-protocol image", and the next run will say which. `test_the_kernel_step_asks_the_builder_instead_of_reading_bytes_itself`
was refined, not relaxed: an offset literal may describe and may not decide, so `.Seek(0x1f1…)` and the message
quoting it pass while `if ($bytes[0x202] -ne 0x48)` — the shape behind §87's false refusal — is still rejected.
`LaunchEvidenceTests` stays 32 cases and `WiringTests` 16; the understatement gate had nothing to correct, and the
counts in this entry are the file's, not memory's.

**Ceiling.** Nothing below the kernel has executed in nine attempts: no image, no record re-check, no verified
handover, no backend selection, no launch, no guest init, no marker, no hold, no graceful stop, no orphan answer, no
report, neither negative control. `PC5.exe` stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`,
re-derivable from every bundle in `docs/evidence/real-guest/` (all of them re-verified at exit 0 while filing this
entry, 20 members each, `e2_earned=True (11/11 criteria met)`); `E3` unreached; `M23`/`M24` `in_progress`; the
interactive desktop still belongs to a person and `docs/engineering/WINDOWS_VALIDATION.md`. Phase 2 — the initramfs
digest and the exact nonce comparison — stays unstarted while the job cannot reach a guest, and no roadmap or
`ProbeAsync` text was edited to suggest otherwise.

## Entry 65 — the kernel that attempt 9 refused was fully downloaded and unreadable only because the reader misread the format: `46491203211` / `46491213063` at `3ac0977`

**What the attempt was for, and what it returned.** `app-guest-boot` (push job `142106345095`, head `3ac0977`) ran
steps 1 to 7 green — including `Provision QEMU` for a third running, `QEMU emulator version
11.1.0 (v11.1.0-12130-ge470268ff4) at C:\Program Files\qemu\qemu-system-x86_64.exe`, `choco returned 0`, `1
candidate(s) were refused for failing it` — and step 8 finally answered the question §89 could only narrow:
`fetched 10863616 bytes from the pinned URL, sha256 be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e,
before any identity test`, then
`{"bytes": 10863616, "identity_source": "none", "kind": "unknown", "sha256": "be523954…", "version": null}` with
`first 16 bytes … 4d5a0000000000000000000000000000`. The binary the job started from was
`262DD7C5BAA6472F6137A5787C98CEAEDF1FCE39E74EF07AD3A8A337FDF325F1`, 280,576 bytes. Nothing here is a runner fault: 10,863,616
bytes is an exact multiple of 512 (bzImage setup padding), the file is not an error page, and `MZ` is what an x86
boot sector starts with.

**Why `identity_source: none` describes this repository and not the mirror.** `kernel_version()` searched
`data[0x200:0x280]` for version-shaped text and its own docstring called `0x236` the version field, but
`Documentation/x86/boot.txt` defines `0x236` as a 16-bit offset from `0x200` to the string, inside a setup section of
`setup_sects` (`0x1f1`) sectors, zero meaning four. A kernel with an extended setup section — signing key, IMA policy,
sorted extable — keeps its strings beyond any fixed window. The proof that this is not a theory about Alpine is filed
under E2: `981a2733f`'s `boot-1/guest-evidence.json` records the kernel that booted a guest to completion as
`/boot/vmlinuz-7.0.0-1020-azure` with `version_source: filename`. The header read had never worked on a modern
distribution kernel; the filename fallback had always been what made the record usable, and attempt 9 deleted the
fallback by naming the download `vmlinuz-provisioned`.

**The change, and the shape of the reasoning.** `tools/guest_image.py` gained `boot_protocol_header()`,
`version_from_setup_header()` and `version_from_header_window()`, behind `kernel_version_and_source()`: `HdrS` at
`0x202` locates the header and never judges it, the pointer is followed, and the string is accepted only inside the
section the header itself describes — a pointer aimed elsewhere names nothing, which is the difference between
reading a format and mining bytes for something that looks like an answer. The window scan is retained as
`bzImage-header-window-scan@0x200-0x280`, so a file named last week is still named and a reader can see which rule
spoke; a pointer read keeps `bzImage-header@0x236`. `--identify-kernel` now files `kind: bzImage` on the signature
even when no version follows it, while `exit 3` — the refusal — stays exactly where a build would record `none`. No
acceptance criterion moved, and `identity_source: none` is still fatal: the gate that could have made attempt 9 green
was the one that would have booted an unnamed kernel and lost the attribution criterion in the guest's own serial log.

**The fixture was wrong in the same direction, so it was rewritten rather than extended.** `kernel_bytes()` had
stored the version text at `0x236` with no signature and no pointer — a fixture that agrees with a mistaken reader
certifies nothing — so it now assembles a conformant header and hides the string at `0x200 + 0x210`, inside a
16-sector setup section and three sectors past the window the old scan could see. `GuestImageTests` is 19 cases:
extended-section named by the pointer, wild pointer refused with exit 3 and `kind` still truthful, legacy window file
still named under its own weaker label. The counting gate caught this entry mid-flight —
`tests/test_guest_image.py::GuestImageTests is recorded as 18 cases and the file holds 19` — and reconciling the
record is the only reason the number here can be trusted; `LaunchEvidenceTests` 32 and `WiringTests` 16 did not move.

**What is still true about the ceiling.** Nine attempts, nine distinct causes, and nothing below the kernel has ever
run: no compiler, no `/init`, no image, no record re-check, no verified handover, no backend selection, no launch, no
guest init, no marker, no hold, no graceful stop, no orphan answer, no report, neither negative control. `PC5.exe`
stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`, re-derivable from every bundle in
`docs/evidence/real-guest/` (sixteen of sixteen re-verified at exit 0 while filing this, 20 members each,
`e2_earned=True` over 11 recorded criteria). One of those sixteen is the point of the entry's caution: `3ac097713`,
run `46491203151`, is the harness's own guest bundle for the head this entry documents, and it is green while
`app-guest-boot` on that same head is red — a harness that boots a guest is not a `PC5.exe` that boots a guest, and
neither verdict is allowed to lend the other its colour; `E3` unreached; `M23`/`M24` `in_progress`; the interactive desktop still belongs
to a person and `docs/engineering/WINDOWS_VALIDATION.md`. This sandbox could not test the new reader against real
kernel bytes — no `/boot`, no `/usr/lib/modules`, and no path to the CDN (raw https closes on TLS) — so the next
hosted run is its first measurement, and either answer will be legible: a version read out of the image is stronger
than the `filename` source the E2 bundles had to accept, and a continued refusal will carry the header window that
says why. Phase 2 stays unstarted by decision, and no roadmap or `ProbeAsync` text was edited to suggest otherwise.

## Entry 66 — the kernel was on disk all along, readable at an offset the reader had wrong: `46491203211` and `46495407219`

**What the two runs measured.** Attempt 9 (`46491203211`, job `142106345095`, head `3ac0977`) answered the question the
diagnostics were added to ask: `fetched 10863616 bytes from the pinned URL, sha256
be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e, before any identity test`, then
`{"bytes": 10863616, "identity_source": "none", "kind": "unknown", "version": null}` with leading bytes
`4d5a0000000000000000000000000000` — a payload that is an exact multiple of 512 bytes, that begins the way an x86 boot
sector does, and that this repository's reader could not describe. Steps 1–7 were green for the third consecutive
attempt, `Provision QEMU` among them: `QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4) at
C:\Program Files\qemu\qemu-system-x86_64.exe`, `choco returned 0`, one candidate refused for failing the banner test.
Attempt 10 (`46495407219`, job `142121201006`; PR twin `46495395107`, job `142121235003`) carried my first fix —
follow the pointer at `0x236` — and reported the same size and digest, `kind: bzImage` this time, and the same exit 3:
the fix was wrong, and the job said so while quoting the 95 bytes that proved it.

**The header, decoded against the kernel's own table.** The window the step files covers `0x1f1..0x24e`, which is the
entire setup header: `setup_sects` = `0x1f` (31 sectors, an extended section of 15,872 bytes), `0x202` = `48647253`
(`HdrS`), `0x206` = `0f02` (protocol 2.15), **`0x20e` = `0038` — the `kernel_version` pointer, `0x3800`, so the string
lives at `0x3a00`** — `0x211` = `01` (`LOADED_HIGH`), and `0x236` = `3b00`, which is `xloadflags`, the field both the
original docstring and my fix had mistaken for the version. Per
[Documentation/arch/x86/boot.rst](https://github.com/torvalds/linux/blob/master/Documentation/arch/x86/boot.rst), the
field is `0x20e/2`, its value is "less 0x200", and it "should be less than (0x200 * setup_sects)". Alpine's kernel was
never unreadable; it was unreadable *by this reader*, at an offset sixty-eight times past the end of the window the
scan reached. The document was walked to through the git trees API (`master` → `Documentation` → `arch` → `x86` →
`boot.rst`, blob
[dca3875a24351e5bebc1622ce3aaf7576e1bec77](https://github.com/torvalds/linux/blob/dca3875a24351e5bebc1622ce3aaf7576e1bec77))
because the Contents API 404s on that repository and the raw host is unreachable from this sandbox — the reading had to
come from a source, not from recollection, and the sentence is now quoted in the reader's own docstring.

**The correction, and the third telling of the same mistake.** `tools/guest_image.py` now locates the header with
`HdrS` as a locator and never a verdict, follows `0x20e`, honours a zero pointer as "no pointer", bounds the read by
`0x200 × setup_sects`, cuts at the NUL and requires a version shape — labelled `bzImage-header@0x20e` — while the
window scan survives as the explicitly weaker `bzImage-header-window-scan@0x200-0x280`, so nothing named before is
unnamed now and every record says which rule spoke. `run 46483729943` had typed its own signature test (§87); the
builder's fixture had stored the version *text* at `0x236` with no signature and no pointer, so it certified a
mistaken reader (§89's diagnosis, right about the window and wrong about the field); and this cycle's fix read the wrong
offset and was caught by the hosted job rather than by me. The lesson is filed with the fix: `kernel_bytes()` is built
from the table above and fills `0x236` with `xloadflags` = `0x003b` on purpose, so a reader that goes back to that
offset reads 59 and fails `test_a_version_beyond_the_window_is_named_and_a_wild_pointer_is_not`, which also pins the two
refusals the documentation licenses. `--identify-kernel` keeps refusing: `identity_source: none` is still fatal, because
a boot from an unnamed kernel fails E2's attribution criterion in the guest's own serial log, and no acceptance rule,
criterion or evidence level moved anywhere in this entry.

**Counts, by the gate that computes them.** `GuestImageTests` 20 — nineteen at this entry's first filing, when the
counting gate caught it mid-flight with `tests/test_guest_image.py::GuestImageTests is recorded as 18 cases and the file
holds 19`, and twenty with the case that quotes a runner's own measured header instead of a reconstruction — while
`LaunchEvidenceTests` 32 and `WiringTests` 16 did not move. Reconciling the record through that gate is the only reason
a number in this entry can be trusted rather than remembered. The
bundles were re-counted rather than recalled too: sixteen in `docs/evidence/real-guest/`, sixteen at exit 0 under
`tools/evidence_bundle.py verify`, 20 members each, `e2_earned=True` over 11 recorded criteria, newest `3ac097713` from
run `46491203151` — the harness's own green filed at the head where this job is red, which is exactly the separation
this record keeps refusing to collapse.

**Ceiling, and what the next run can still show.** Ten attempts, ten distinct causes, nothing below the kernel ever
executed: no compiler, no `/init`, no image, no record re-check, no verified handover, no backend selection, no
launch, no guest init, no marker, no hold, no graceful stop, no orphan answer, no report, neither negative control.
`PC5.exe` stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`; `E3` unreached; `M23`/`M24`
`in_progress`; the interactive desktop still belongs to a person and `docs/engineering/WINDOWS_VALIDATION.md`. This
sandbox holds no real kernel bytes, so the next hosted run is the first test of the `0x20e` read against a
distributor's image: a version read out of the file would be stronger evidence than the `filename` source the E2 bundles
accept, and a continued refusal will carry the window that says why. Phase 2 stays unstarted by decision, and no
roadmap or `ProbeAsync` text was edited to suggest otherwise.

## Entry 67 — the fix was right and the resource was not: the same payload refused a third time, now with the measurement that says why: `46502020920` / `46502010414` at `60351f0`

**The answer, stated as the runs gave it.** Attempt 11 reached step 8 on both twins — push `46502020920` (job
`142144841562`) and PR `46502010414` (job `142144897118`) — after steps 1–7 green, `Provision QEMU` among them for a
fourth consecutive attempt. The binaries were `9920D2707B9B0AF78A7DED9126209A57A448DDBC00502DE09BA5C877E1ADA4DC` and
`4A2EA42ABC2119818586460AD37C80FEE2EE695FE70C0E73593651E2D0256F9C`, 280,576 bytes each, tied to their packaging jobs by
one filed digest apiece. The payload was the same as attempts 9 and 10 to the byte — `10863616` bytes, `sha256
be523954ad673a78c9cdfd3d473a8d39609f5901adfcc68402c67dc037a64c7e`, leading bytes `4d5a0000000000000000000000000000` —
and so was the 95-byte boot-protocol window. What changed is what the reader could do with it: `kind` is `bzImage`
because the signature really is there, and the refusal is still `identity_source: none`, because the
`kernel_version` pointer (`0x3800`, i.e. a string at `0x3a00`) points at bytes that are not a version.

**What that means, and the limit of it.** A header that decodes and a body that does not match it is what a
truncated or zero-filled download looks like; a body that is present and merely rejected is what a wrong reader looks
like; and those two fixes belong in different files, so the difference had to be measured instead of inferred — the
way §87 inferred a signature and §90 inferred an offset. `--identify-kernel` therefore now reports its own observation
in the JSON the step quotes: the target it went to, the 48 bytes it read there, and how many non-zero bytes exist in the
whole setup section, and the refusal sentence says which of the two states it found. Nothing about acceptance moved:
an unnamed kernel is still a fatal condition, because a boot that cannot be attributed to the guest's own banner is
not evidence of anything.

**Where the honest reading of the pinned resource stands.** Three consecutive runs pulled the identical digest from
the URL this workflow pins, so the CDN is stable and the mirror is not flaky; three consecutive runs also found a file
that is exactly 512-byte aligned, opens with the `MZ` a boot sector legitimately carries, and holds a coherent
extended setup header. That combination is not an HTML error page and not a permissions failure and not a runner
limitation — the runner questions are closed, four attempts of QEMU evidence each. It is a resource whose contents do
not match its own header, and the next run will say whether the body is empty or merely unread by us. Which file the
fix belongs in is decided by that, not by preference: re-pinning a verifiable resource if the section is hollow,
correcting the reader here if it is not.

**Counts, by the gate that computes them.** `GuestImageTests` 21 — the twenty-first case builds three files from the
window a runner actually measured, differing only in what the header's pointer aims at (text, nothing, not-a-version),
and requires the refusal to distinguish them; `LaunchEvidenceTests` 32 and `WiringTests` 16 did not move. The bundles
in `docs/evidence/real-guest/` were re-counted and re-verified rather than remembered: eighteen of eighteen at exit 0,
20 members each, `e2_earned=True` over 11 recorded criteria, newest `60351f025` (run `46502010415`, filed
2026-11-30T20:05:29Z) — the sixteen §90 recorded was correct for its tree and this is correct for this one, which is
why the number is measured here instead of carried forward.

**Ceiling.** Eleven attempts, eleven distinct causes, and nothing below the kernel has executed in any of them: no
compiler, no `/init`, no image, no record re-check, no verified handover, no backend selection, no launch, no guest
init, no marker, no hold, no graceful stop, no orphan answer, no report, neither negative control. `PC5.exe` stays
`application-builds (E1)`; `E2` stays the harness's at `c01ef9e`; `E3` unreached; `M23`/`M24` `in_progress`; the
interactive desktop still belongs to a person and `docs/engineering/WINDOWS_VALIDATION.md`. Phase 2 stays unstarted by
decision, and no roadmap or `ProbeAsync` text was edited to suggest otherwise.

## Entry 68 — the resource was fine on every one of these runs: the version string was there, and the reader would not accept a kernel that said who built it: `46505574395` / `46505562810` at `6ea51b4`

**What the last cycle's diagnostic bought.** Attempt 12 ran the step whose builder now reports what it looked at, and
the refusal — the twelfth in a row at step 8 — carries the answer instead of an accusation. Push twin `46505574395`
(job `142157658193`) and PR twin `46505562810` (job `142157149404`) agree byte for byte: `bytes_read` 32768,
`signature` present, `setup_sects` 31, `pointer_at_0x20e` 14336, `pointer_target` 14848,
`nonzero_in_setup_section` 13129 of a 15,872-byte section, and `target_bytes`
`362e362e3133342d302d766972742028…`, which is `6.6.134-0-virt (buildozer@build-3-20-x86_64) #1-`. That is a version
string, in the place the kernel's own documentation says the version string goes, inside a kernel this workflow has been
fetching correctly for twelve attempts. Binaries under test were `4730960DBDE6568F40AD19B3BFCA37DBC05799178D5CE30BBDC74764FE47F50C`
and `EE1DEAAC6739CD02E32D7629C3E97737A30E594DB2CF0143CBBB03F7774C60C3`, 280,576 bytes, one filed digest apiece;
`Provision QEMU` was green a fifth time.

**The defect, in one clause.** `version_from_setup_header` cut the field at its NUL and then required the *whole*
remaining string to match a version pattern, so a distribution build that appends its build host and `#1- SMP
PREEMPT_DYNAMIC` to the number was reported as naming nothing. The reader was correct about the offset, the section and
the pointer; it was wrong about what "human-readable kernel version number string" is allowed to contain. It now takes
the leading whitespace-delimited token.

**Why the token and not the banner, said in terms of the criterion that matters.** E2's attribution rule compares the
recorded version against the guest's own serial output. The token `6.6.134-0-virt` is a substring of
`Linux version 6.6.134-0-virt (buildozer@build-3-20-x86_64) #1- SMP PREEMPT_DYNAMIC …`, so the comparison can succeed;
the full field, truncated by a 48-byte read window to end in `#1-`, could never appear in any guest's log, and a boot
that happened would have been filed as unattributable. That is the same failure this repository met from the opposite
direction in §87, when a mistyped pattern in a workflow step refused a good kernel: recording too much is as fatal as
recording too little, and both are the reader's fault presented as the world's.

**Pinned where it belongs.** `test_a_distributions_full_banner_records_the_number_and_nothing_else` builds the header
and banner from those measured bytes and requires four things at once — the recorded version equals the token, the token
contains no space, the token appears inside the banner a guest prints, and a `--build` records the identical token the
step read. The case added for the runner's own window (`test_the_header_a_runner_actually_measured_is_named_without_inventing_its_bytes`)
now writes the real banner rather than a tidy one, so no fixture in this file believes anything the runs did not report.
`GuestImageTests` is 22 cases, `LaunchEvidenceTests` 32, `WiringTests` 16, all recomputed by the gate rather than typed.

**Ceiling, unmoved, deliberately.** This entry does not contain a green step 8, because there is no green step 8 to
report: the fix was measured against the bytes a runner quoted, not against a runner, and the job that will decide that
has not run. Nothing below the kernel has ever executed in twelve attempts — no compiler, no `/init`, no image, no
record re-check, no verified handover, no backend selection, no launch, no guest init, no marker, no hold, no graceful
stop, no orphan answer, no report, neither negative control — so `PC5.exe` stays `application-builds (E1)`, `E2` stays
the harness's at `c01ef9e` (re-derivable from nineteen verify-clean bundles in `docs/evidence/real-guest/` (all
re-verified at exit 0 while filing this entry, 20 members each, `e2_earned=True` over 11 criteria), newest
`6ea51b44f` (run `46505562769`, filed 2026-11-30T20:26:03Z), each 20 members with `e2_earned=True` over 11 criteria), `E3` is unreached, `M23`/`M24` stay `in_progress`,
and the interactive desktop stays with a person and `docs/engineering/WINDOWS_VALIDATION.md`. Phase 2 — the initramfs
digest recorded, checked and compared at handover, and the exact-nonce comparison in `EmulatorGuestBackend.CarriesMarker`
— is the next product commit and is unstarted by decision, not by omission; no roadmap row or `ProbeAsync` text was
edited to imply a guest exists.

## Entry 69 — the kernel step is green, the compiler step is green, the builder wrote and re-checked an image, and the step that reads the image was the one that broke: `46509046726` / `46509032621` at `4d513ab`

**The stage reached, enumerated rather than summarised.** Attempt 13 ran on both twins — push `46509046726` (guest job
`142169247608`) and PR `46509032621` (guest job `142169513783`) — and reported the same ladder, so what follows is not
one run's anecdote:

| stage | this run | evidence |
|---|---|---|
| emulator present and usable | reached | `QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4)` at `C:\Program Files\qemu\qemu-system-x86_64.exe`, fifth running; Android fork refused by the banner test |
| third-party kernel | **reached, first time** | `version 6.6.134-0-virt read by the builder out of bzImage-header@0x20e`, `10863616` bytes, digest re-read to match |
| compiler | **reached, first time** | `cross-compiler: … "C:\ProgramData\Chocolatey\bin\zig.exe" cc -target x86_64-linux-musl` |
| image build and verification | **reached, first time** | `the builder wrote the image and its record, and its own re-check agreed: record 627ae13d9e64fa8c2cd581907156ebecf368ed1cb382a4b8de07024c62ce3ea6` |
| handover of a verified image to the app | not reached | step 10 failed on its own read of the record |
| production backend selection, app-owned launch, guest init, marker, hold, graceful stop, orphan detection, report, both negative controls | not reached | steps 11 and 12 skipped |

**The failure was the step's, twice over.** It demanded `no 32-hex-digit nonce` where `tools/guest_image.py` derives
sixteen — the width every `docs/evidence/real-guest/` bundle carries, so the harness has always run on sixteen — and its
regex was written `"nonce":\s*"…"` inside a PowerShell single-quoted string in a literal YAML block, where a backslash is
not an escape and .NET therefore looked for a literal backslash before an `s` and matched nothing in any record. Two
independent defects, one message, and no way for a reader to tell them apart from a log: an empty string is what a parser
that matches nothing returns as well as one that matches too little.

**What replaced them is a rule removed and a property gained.** The nonce is now *asked for*, from `--print-env` — the same
emission the harness hands to `dotnet test`, so one definition serves both jobs instead of two that can disagree — and
the check is the one the launch depends on: the record's own `expected_line` must contain `nonce=<the value read>
bootid=`, with a floor of sixteen hex digits whose source is named where it is used. An image whose evidence would ask
the guest to say something the image does not carry is still refused; an image with a self-consistent record is not
refused for wanting a different width.

**The regression test polices both sides.** `test_the_image_step_parses_what_the_builder_actually_prints` extracts the
step's regexes from the YAML, runs the real builder and the real `--print-env`, and requires the patterns to match what
the tool emits — no skipped branches, since the case fails rather than skips without a compiler, and no restated
constants, since the patterns come from the file under review. Its bite was checked by mutating the step back toward its
old shape: the width assertion and the doubled-backslash assertion each trip. `LaunchEvidenceTests` is 33 cases,
`GuestImageTests` 22, `WiringTests` 16 — all three from the gate that recomputes them, which caught this filing at
`recorded as 32 cases and the file holds 33`.

**Ceiling, stated at full length because the ladder moved.** No guest booted, no marker was printed, no session record
exists, and `PC5.exe` started nothing in this run; the image that was built has never been handed to an emulator by
anything in this job. `PC5.exe` stays `application-builds (E1)`; `E2` stays the harness's at `c01ef9e`, re-derivable from
twenty verify-clean bundles in `docs/evidence/real-guest/`, all re-verified at exit 0 while filing this entry
(20 members each, `e2_earned=True` over 11 recorded criteria, newest `4d513abee` from run `46509032545`, filed
2026-11-30T20:44:47Z); `E3` unreached; `M23`/`M24` `in_progress`; the interactive desktop stays with a person and
`docs/engineering/WINDOWS_VALIDATION.md`. A named kernel is *better* identification than the harness's E2 used
(`bzImage-header@0x20e` against `filename`), and it grants nothing on its own: E2 for the application requires the whole
table above to be reached, which is one row away and not yet true. Phase 2 — recording and re-checking the initramfs
digest at handover, and comparing the marker's nonce exactly rather than by prefix in
`app/src/PC5.Core/Execution/EmulatorGuestBackend.cs` — is now reachable work with a real record to verify against, and
it stays its own commit, unstarted here by decision. The next hosted run is expected to reach the launch step; expected
means the defect that stopped it is now a test, not that a guest is believed.

## Entry 70 — the launch step ran: three homes honoured by `PC5.exe`, three legs executed, no guest booted, and two of the ten reds belonged to this job's own path spelling: `46512416530` / `46512428130` at `4a3cec8`

Fourteen attempts stopped before an emulator was started by `PC5.exe`. This one did not. Steps 1–11 are green on both
twins — binary by digest, QEMU named, kernel typed, compiler resolved, image built and re-checked, nonce read from
`--print-env` (`ef0f488d02676bdd`) and found inside the record's completion line, three homes written — and step 12
executed the default leg, the emulator leg and the refusal control. **The handover works**: each leg's backend, read
back from that leg's own `settings.json`, is the one the step wrote for it (`test-backend`, `qemu-generic-guest`,
`qemu-generic-guest`). No `--backend` flag, no clicking, no window.

| rung | this run | what the run itself said |
| --- | --- | --- |
| binary identified | **green** | `PC5.exe under test, chosen from the packaged artifact by SHA-256: 4F05F17D…` |
| emulator, kernel, compiler | **green** | `QEMU emulator version 11.1.0 …`, kernel `be523954ad…`, `zig.exe cc -target x86_64-linux-musl` |
| image built, re-checked, nonce known | **green** | `record 92339d3e1eeffe66ea1911969adb4e8562bad84933160152b1602ec6b22d4737`, nonce read from the builder |
| home written and honoured | **green, first time** | backend as read back from its own settings file, per leg |
| launch, guest init, marker, hold, stop, report | **reached, and failed** | `pid=2208 exit=4 timed_out=False serial-frames=0 … pc5.guestboot.result failed: guest-lifecycle-completed` |
| the two negative controls | **executed, uninformative** | the control exited `4` too, so it refused for some reason and the run cannot say which |

**Two of the ten refusals were the step refusing a correct run — and the first diagnosis of why was itself wrong.**
`$runs[2].record_read_back -notmatch 'build/guest/guest-evidence\.json'` looked like a forward-slash pattern meeting
.NET's backslashes, and both matchers were widened. Run `46518917219` shipped that fix and refused both legs again.
The value was never a path: it is the raw text of `settings.json` between two quotes, and JSON escapes every
backslash in a Windows path, so the check received `D:\\a\\PC5\\PC5\\build\\guest\\…` and no pattern of any width could
have answered it. `backend`, scraped by the identical line above, came back clean because `qemu-generic-guest` has
nothing to escape — a hand-written parser that is right on one field and wrong on its neighbour is how a whole run
gets blamed on the matcher. The step now decodes with `ConvertFrom-Json` and matches afterwards, a settings file that
will not parse is reported as that rather than as a blank, and the separator class is kept because `Join-Path` leaves
`build/guest/…` mixed in a real path. `test_a_path_read_back_from_the_settings_file_is_decoded_before_it_is_matched`
requires all of it, including the counter-example, and the case that polices the diagnostic tail is renamed in the
record beside it.
**§93's open question, closed by the bytes rather than by the annotation.** The pre-fix nonce pattern did **not** carry
a doubled backslash: `git show 4d513ab:.github/workflows/windows-app.yml` line 2052 reads one backslash and a working
`\s`, so the invented `{32}` was the entire defect. The assertion forbidding a doubled backslash stays as a rule for
the next editor; the sentence claiming this one fell into it is retracted from the test docstring, §93, Entry 67, the
changelog and the record's verdict — five places, one commit. The mutation experiment that had "checked" it rebuilt the
suspected shape and watched the gate trip, which is evidence about the assertion and none about history. Related
looseness, also closed: the two `action_required` runs at head `9b9a89ff9` were the evidence bot's own commit
(`9b9a89f`, *file the real-guest bundle at `4d513abee`*), an ancestor of this branch, not a stray head.

**What is still not true, in plain words.** No guest booted. `serial-frames=0` says nothing came out of the emulated
serial port on either guest leg, and the default leg answered `--diagnostics --guest-boot` with silence until it was
killed at the limit — four facts, one question, and this entry refuses to name the cause, because the artifact that
would answer it (`pc5-app-guest-boot`, 18 KB, uploaded and intact) lives on a blob host outside this sandbox's egress
allowlist and the annotations do not carry the application's own preceding lines. Reading a launch through annotations
is the same handicap §92 named from the other side, and it is why the next change is chosen for what can be checked
locally first. `PC5.exe` stays `application-builds (E1)`; a green `app-guest-boot` would not grant the app `E2` by
itself, and this run did not grant it anything. Phase 2 stays its own commit, unstarted by decision.

**Ladder, honestly marked.** QEMU **passed**; kernel identity **passed**; compiler **passed**; image build and
self-re-check **passed**; record handover and backend selection **passed**; **the launch itself is now the frontier** —
and graceful stop, orphan answer, report, and both negative controls remain unexecuted *as controls*, having been
entered as runs. `docs/engineering/WINDOWS_VALIDATION.md` still belongs to a person with a screen.

**One commit later in this cycle, so the next red can be read from here.** After both false matchers were fixed, eight
refusals and a silent default leg would remain (ten were printed, two were false — the entry above first said nine and
seven, and §96 corrects both figures from the annotation set rather than from memory), and none of them could say why `PC5.exe` stopped at
`guest-lifecycle-completed` — the application's own named refusals are in the leg's `pc5.log`, an artifact on a blob
host outside this sandbox's egress. The launch step therefore files each failed leg's last eight log lines as one
bounded annotation, per leg and never as a failure of its own, with an empty log called out as a different fact from a
refusal nobody read; the case that guards it also insists the block live inside the per-leg loop, since a tail computed
once and stamped on three legs would be one look pretending to be three. `LaunchEvidenceTests` is 35 cases, and the
verify-clean bundles in `docs/evidence/real-guest/` are counted at the commit this paragraph was written — 21 there,
23 by the time Entry 69 filed the next one — and never carried forward as a promise.

## Entry 71 — the fix that falsified its own diagnosis, and the diagnostic that had to be taken back out because it silenced the step: `46520524799` / `46523628193` / `46523684208`

**§94's explanation was wrong, and the run that shipped it proved so.** The two false refusals were not a
forward-slash matcher meeting a backslash path: `46518917219` at `d726887` carried both-separator matchers and refused
both legs again, identically. `record_read_back` had been scraped out of `settings.json` as *text*, and a Windows path
inside JSON escapes every backslash, so the check was handed `D:\\a\\PC5\\…` — two of every separator, matching
nothing at any width. The `backend` field, scraped by the line directly above with the identical method, read back
cleanly, because `qemu-generic-guest` has nothing to escape.

**The change is a JSON parser.** `$written | ConvertFrom-Json` is now the source of both read-backs; the `[/\]` class
stays only because `Join-Path` passes its second argument through verbatim, so a mixed path is real; and a
`settings.json` that will not parse is named as itself instead of surfacing as an empty path, since *could not read*
and *read nothing* say different things about the application.
`test_a_path_read_back_from_the_settings_file_is_decoded_before_it_is_matched` holds all four, and the parser and
scrape-away assertions were checked by mutating the step and watching the case go red.

**Then step 12 stopped saying anything at all.** Three runs — `0bd503e`, `ee8a8f1`, `36d4714` — came back with
steps 1–11 and 13–14 green and one annotation: `Process completed with exit code 1.` No per-leg notices, no `FAILED:`
lines. The only change to the step was a block meant to *add* evidence: each failed leg's last eight `pc5.log` lines in
one bounded annotation, never counted as a failure. It runs after the notices it suppressed, which is why no
explanation of that is offered here; the step's own parse gate stayed green the whole time, so "it did not parse" is
not something this repository can claim either. One hypothesis was tested: the block's single non-ASCII character was
replaced with ` || `, and `36d4714` reproduced the silence, exonerating it. **So the block is reverted, not repaired** —
without a mechanism, a fix is a guess bought with an attempt, and a diagnostic that silences the evidence it exists to
expose is worse than none. Its rule survives in prose: a diagnostic must never be able to colour a run.

**What the next run answers, stated narrowly.** The two path checks have never been seen passing, because every run
carrying the decode fix died before reporting. Expect the per-leg notices to return; then either the
`record path`/`refusal control` refusals are gone — which confirms escaped JSON was their entire cause — or they
persist with a decoded path quoted in the message, which moves the defect from the value to the check. The eight that
follow (`exit '4'`, no pass line, the session's own record line absent, no guest-session record read, no nonce in the
serial file, no boot id, no cleanup line, the default leg's silence — `46526989618` and `46526980480` print the same
eight, **no guest has booted under `PC5.exe` in
nineteen attempts** (this sentence read *eighteen* when entry 69 was filed, with the run it cites still pending; attempt 19 is the nineteenth, and the figure is stated from the ledger above rather than remembered), the ceiling is `application-builds (E1)`, and Phase 2 remains its own unstarted commit.

## Entry 72 — the run that could see itself, the count that was wrong in this file and right in the stream, and the six notices whose tails PowerShell ate: `46526989618` / `46526980480` at `9152094`

**What the twins printed.** Both reporting channels came back. Step 12 was red *with* annotations for the first time
since `d726887`, which settles the three silent runs (`46520524799` / `46523628193` / `46523684208`) as the work of
the diagnostic block since reverted — exonerated by observation, the only kind of exoneration this campaign accepts.
The `ConvertFrom-Json` decode fix is confirmed by an absence in the good direction: the `record path` and
`refusal control` refusals that fired at `4a3cec8` and again at `d726887` did not fire, so escaped JSON was their
entire cause and the read-back value was never wrong. What remains red is the launch, eight ways: `exit '4'`; no pass
line; the session's own record line absent; no guest-session record read; the nonce absent from the serial file; no
boot id; no cleanup line; and the default leg's silence — `pid=3276 exit=killed at the limit timed_out=True
serial-frames=0 verdict-line=`, no `pc5.guestboot.result` line in its own log, empty stdout/stderr tail. The other
two legs report `pid=4576 exit=4` and `pid=9300 exit=4`, each ending
`ERROR [guestboot] pc5.guestboot.result failed: guest-lifecycle-completed`. Both twins print the same eight, on
annotation lines 251–265 of job `142233059142` and the matching set of job `142232809488`.

**What this file had wrong, and how it knows.** Entry 68 recorded nine `FAILED:` annotations at attempt 15 and entry
69 carried seven remaining at attempt 19. Both were undercounts. The annotation sets hold **ten** at `4a3cec8` (job
`142181417962`, lines 216–234 — two of them this job's own false path refusals) and **eight** at `9152094`. The
correction was made by counting what the API lists, not by re-reading this file, and the eight are now enumerated
wherever they are named, because a bare count is only a smaller version of the mistake it is meant to replace. Every
prose site that carried the old figures — `docs/TEST_RESULTS.md` §94 and §95, entries 68 and 69 here, the
`CHANGELOG`, and the two `record.json` outcomes — was rewritten to the counted number with its range attached.

**The defect the run exposed in the reporter, not in the launch.** Six per-leg notices stopped at a comma, reading
`::notice::leg 'default': the settings file is 'test-backend', ` with nothing after it. The workflow wrote each as
`Say "first half " +` with `"second half"` on the next line. PowerShell ends a *command's* arguments at the line
break even though the operator is still waiting for its right operand, so the annotation goes out truncated, the
tail is evaluated as a bare string, and the step reports success. `Say` is how this job emits annotations, which
makes a truncated `Say` the worst reporting failure available: evidence lost without a red mark. The same steps'
twelve `$failures += "…" + "…"` messages arrived whole in the same run, because an assignment is an expression and an
expression continues.

**The fix, and the gate that keeps it.** Both `Say` sites now assign first — `$aim = "…" +` / `"…"` / `Say $aim`,
and `$reached = …` / `Say $reached` — which is the idiom this workflow already used elsewhere in the same step. Two
cases were added to `WiringTests`: one rejects any pwsh line that opens a command and ends on `+`, naming the step
and the file line, and certifies that it read every step in the file; the other feeds the detector both shapes on
fixtures the case owns, so the exemptions are proven rather than assumed and the gate cannot pass by matching
nothing. The gate then found **six more sites of the identical shape** — `Refuse "… " +` in the digest and
provisioning steps — which are folded the same way; those branches have never fired, so their truncation is inferred
from the shape and each site says so, rather than claiming an observation it does not have. The 40 `"::error::…" +`
lines were left exactly as they are: expression statements, printing their tails correctly in every run that executed
them. A gate that rejected those would have been a tax with a green light on the far side.

**What is not claimed here.** No hosted attempt was spent on this fix, on instruction: the shape was corrected and
validated inside the repository, where it can be. Nothing moved a level — `startup`, `window`, `generic-guest`,
`genuine PS5 OS` and `usable state` remain five separate statements, the application's ceiling remains
`application-builds (E1)`, and a completed guest *lifecycle* is not a guest *boot*. The next attempt belongs to
`serial-frames=0`: the answer will come from the argv the production launcher composes and the destination the host
attaches to the UART, read here in the repository, before a runner is asked again.

## Entry 73 — the attempt that named the cause: PC5 started an emulator that exited 1 with nothing in the serial log, and the negative control refused PS5 material in PC5's own words: `46550496570` / `46550485010` at `1a05ba2`

**The question this attempt was aimed at, and its answer.** Twenty attempts reported `serial-frames=0` and nothing
beside it. Entry 70 established from the result line's shape (one failed check name, where a completed-but-unbooted
session must list three) that PC5's session had thrown *before* completing, and that the sentence naming the throw was
already in `pc5.log` and being filed only into `verdict-<leg>.txt`, which no reader here has ever opened. So the only
change before the next attempt was a notice carrying PC5's own reason lines. It answered on the first try:

- `emulator: … failed: Pc5Exception: the guest process exited with code 1 before writing `PC5-GUEST-BOOT-COMPLETE`;
  last guest line: the serial log is empty`
- `refused: … failed: Pc5Exception: no guest can be started: `kernel.kind` is `Ps5SystemSoftware`: PC5 cannot run PS5
  material and will not try; see docs/research/PS5_SYSTEM_SOFTWARE_MAP.md §6`

**What follows from those two lines.** For the launch: the emulator child PC5 started exited 1 before any guest
output existed, so `serial-frames=0` is the *consequence* of a failed emulator start and not a property of the serial
path, the reader, the parser, or the annotation stream. Every "the marker is being lost on the way" class is closed by
the absence itself, and the campaign stops optimising a channel that was never the problem. For the guard: the
refused leg is the negative control doing its job through the production route — `PC5.exe`, `settings.json`,
`GuestEngineFactory`, `GuestSession` — refusing a record by `kernel.kind` and citing the map that draws the boundary.
That is a behaviour of the shipped application, observed on a hosted Windows runner, and it is filed as such: it is
not a guest, not a boot, and not evidence about PS5 material beyond the fact that PC5 will not touch it.

**The prediction this run falsified, in §97.** The default leg was expected to print `nothing: the log holds no
[guestboot] failure line`. It printed a real one — `engine-is-not-the-test-workload failed: backend `test-backend`
(PC5 test backend (not PS5))` — and then sat in the hold until the step's limit killed it, so `pc5.log` has an ERROR
line and no result line. The shipped default does not refuse `--guest-boot` in a shape this job can finish; it names
the mismatch and hangs in the hold. That belongs to the application's own behaviour and is recorded here rather than
folded into the emulator's story.

**What is held but not yet printed, and now is.** `ProcessGuestLauncher.Start` does not redirect the child's stderr
(a pipe nobody drains wedges a long boot), so QEMU's own sentence about *why* it exited 1 has been arriving in
`$r.stdout + $r.stderr` for every leg of every run, printed only for the leg whose verdict line was missing. The tail
is hoisted out of that branch and emitted per leg as `leg: emulator stdout/stderr -- …`, the `FAILED:` text beside it
left byte-for-byte identical so the eight-line shape stays comparable, and the gate pins the notice, the hoisting,
and the unchanged message. The next read is that notice.

**Confirmation carried from the previous commit.** `46548785276` / `46548780185` at `cbf3bb0` — the run the `Say` fix
triggered — printed all three per-leg notices complete, `image record 'D:\a\PC5\PC5\build\guest\guest-evidence.json'`
included, on both twins, with the `FAILED:` count unchanged at eight. Six amputated tails across two runs became three
whole sentences across two runs: the assignment-before-speaking shape is confirmed by observation, and the fix cost
the verdict nothing.

## Entry 74 — QEMU said the sentence that ended twenty-one attempts: the emulator was handed a path relative to a directory it was not started in: `46552859422` / `46552852155` at `7c27999`

**What was asked of this attempt, and what came back.** Entry 71 left one instrument in front of the next run: the
emulator's own stdout/stderr, held by the job for every leg and printed for none of them. Both twins printed it, and
the emulator leg said, byte-identically on both:

> `QEMU 11.1.0 monitor - type 'help' for more information / qemu: could not open kernel file 'build\guest\guest-kernel': No such file or directory /`

Read the two halves together. The monitor banner means the emulator was started, was reachable on stdin, and was
talked to — the hand-off this campaign spent attempts 16–19 proving exists. The second half means it then declined to
load the kernel it was pointed at. `build\guest\guest-kernel` is the record's own string: relative to the workspace,
because `tools/guest_image.py` records the `--out` it is handed and CI hands it a relative one. QEMU resolves such a
path against *its* working directory, which `ProcessGuestLauncher.Start` sets to the serial log's directory — the
leg's `logs` folder, not the workspace. The reader had hashed the same file against the record's digest seconds
earlier and accepted it.

**Why no test could have seen it, which is the part worth keeping.** The xunit cases over this reader have always
written absolute paths into the fixture record — `Path.Combine(directory, "vmlinuz-7.0.0-generic")`. The builder in
CI writes relative ones. The argv passed the record's value straight through, as it should for a file the reader
just verified. All three are individually defensible and the defect lives in the gap between them, which is why
reading the child's stderr was worth more than another look at the code.

**The change.** `GuestImageRecord.BuildArguments` resolves `-kernel` and `-initrd` with `Path.GetFullPath` in the
process that verified the bytes, so the argument carries the tie instead of inheriting a directory. `-serial file:`
is left exactly as the caller named it: `Pc5Paths.Root()` already returns `Path.GetFullPath(PC5_HOME)`, so the
destination cannot drift the same way, and widening a fix past what the evidence names is how this campaign has
burned attempts before.

**Tests, both sides of a toolchain this sandbox cannot cross.** `ARecordWithRelativePathsStillHandsTheEmulatorAbsoluteOnes`
(`GuestImageRecordTests.cs`) is the behaviour case: a record with relative image paths, both arguments asserted
rooted and equal to the full path, the serial argument asserted unchanged. It runs where a compiler exists —
`Test the core on Windows` and the cross-platform core job. `test_the_emulator_is_never_handed_a_path_it_has_to_resolve_itself`
(`GuestEvidenceTests`, now 14 cases) is the shape gate that runs here: the two `GetFullPath` calls inside
`BuildArguments`, the resolved values in the list, the raw record value gone from it, and the xunit case present as
a `[Fact]`. The mutation was checked: pointing `-kernel` back at `Image.Path` turns the gate red. The reader's
enumeration gate moved to nine cases with it, because its rule is that a new case is written down to be kept.

**What is still not claimed.** No boot. The fix removes the reason QEMU gave for refusing; whether the guest then
reaches `/init`, prints the nonce, and lets PC5 read it back is the next attempt's answer, and until it prints, the
application's ceiling is `application-builds (E1)` and the eight `FAILED:` lines stay on the record as the state of
the launch, not of the emulator's willingness. The refused leg still reaches `GuestSession` and is refused there by
`kernel.kind`, untouched by this change — deliberately, because that leg's purpose is to prove the session-level
guard bites, and a shorter path to the same red would have quietly removed the control.

**And the default leg, kept separate.** `default: … killed at the limit timed_out=True` with
`[guestboot] engine-is-not-the-test-workload failed: backend 'test-backend'` in its log and no result line is a
fixture collision, not a second defect: `PC5_GUEST_HOLD_SECONDS=120` inside a step whose `-Limit` is also 120. It is
filed as its own question, in its own section with its own proposal, because folding it in here would have made one run answer
two things and one commit fix two things.

## Entry 75 — the guest ran, the emulator left on 0, and the job was red on a word the application has never written: `46559496930` / `46559490383` at `bc2dae9`

**The leg that had never happened.** `emulator: pid=9064 exit=0 timed_out=False serial-frames=308 verdict-line=`
`2026-12-01T02:23:20.1175302+00:00 INFO  [guestboot] pc5.guestboot.result ok`. The exit code is the first thing to
notice, because every previous attempt of this leg ended 4 (`guest-lifecycle-completed`, refused) or 1 (QEMU
declining to load a kernel it could not find). The second is `serial-frames=308`: the step counts non-empty lines in
the leg's own `logs/guest-serial.log`, and that file had held zero lines in twenty-two attempts. The third is QEMU's
stdout, which the notice introduced in §98 kept: `QEMU 11.1.0 monitor - type 'help' for more information` followed by
`(qemu) s^[[K^[[Dsy^[[K^[[D...system_powerdown` — the monitor echoing, one character at a time, the shutdown command
PC5 sent it. That is the emulator accepting a quit path, and it is the difference between an emulator that was
started and an emulator that was *used*.

**Both twins, because a pair is what makes it a measurement.** The push twin `46559490383` reports
`pid=6536 … serial-frames=308 … pc5.guestboot.result ok` on a different runner instance, and the annotation sets are
identical: two `FAILED:` lines, 28 notices, 1 warning, on each. The frame count agreeing to the line is the reason
this entry can say the guest produced its output rather than the host having arranged for some.

**What the two reds are.** Both belong to the step, and both are one word:

```
if ($e.log -notmatch 'pc5\.guestsession\.result booted-held-and-stopped') { … }
if ($e.record -notmatch 'booted-held-and-stopped') { … }
```

`GuestSession` declares exactly four endings — `OutcomeBooted = "booted-observed-and-stopped"`, `OutcomeCancelled =
"cancelled-by-request"`, `OutcomeRefused = "refused-before-start"`, `OutcomeFailed = "started-and-failed"` — and the
booted one has never been spelled `booted-held-and-stopped` anywhere under `app/`. So no run of this job could have
been green: not the run where the guest never started, not the run where QEMU exited 1, and not this run, where the
application booted the guest, held the session, stopped it, and wrote its own record. That is a worse shape than a
weak assertion. A weak assertion under-reports; an unanswerable one reports falsely and then spends twenty-two
attempts of attention, and teaches the reader to treat a red as noise.

**The fix, and the gate that keeps it a fix.** Both matchers now name the application's token, and
`test_the_guest_job_greps_only_for_outcomes_the_application_can_write` makes the rule general instead of a pin: it
reads the four constants out of `GuestSession.cs`, asserts the set has not silently grown, and requires every
session-outcome word the step mentions to be one the producer can write. The record message also stops claiming a
missing artifact when it read a file: `$e.record` is empty exactly when no `guest-session-*.json` was read from the
leg's own `reports` directory, and the two facts now print differently, because run `46512428130` is the last time
this job sent a reader to the wrong place with a confident sentence.

**What is claimed here, and what is not.** Claimed, from the leg's own words: PC5.exe built and packaged in CI, ran
under the production backend selection, composed `EmulatorGuestBackend` through `IGuestLauncher`, started QEMU 11.1.0
with a kernel the builder verified by digest (`be523954…`, Alpine `vmlinuz-virt`, and the record's `sha256 77976cf2…`
re-checked before use), read 308 frames of guest-originated serial output, observed the completion line carrying the
nonce `af5744be0edd098c` that the builder generated and only the record could supply, held the session, stopped the
guest, and exited 0 with `pc5.guestboot.result ok`. Not claimed: that the job accepted it — it did not, on the token
above — and not claimed: that a PS5 guest ran, which no leg has ever done and which the `refused` leg exists to keep
impossible. `application-builds (E1)` stands as this record's level for the launch dimension, and the question of
whether the substance filed here answers `E2` for the guest track is recorded as the owner's to decide, with the
fields the ladder asks for quoted above rather than summarised into a level.

## Entry 76 — the guest job went green on a boot, and the only thing that had to change was a word the step had invented: `46564476489` / `46564469685` at `8fd7e8e`

**The lines, from both twins.**

```
emulator: pid=1540  exit=0 timed_out=False serial-frames=308  … INFO  [guestboot] pc5.guestboot.result ok   (PR)
emulator: pid=10220 exit=0 timed_out=False serial-frames=309  … INFO  [guestboot] pc5.guestboot.result ok   (push)
```

Both `windows app` runs are `success`. The guest job's own `FAILED:` count, which was eight for the attempts that
could not start a guest, two for the attempt that started one and was argued with by a matcher, is now zero.

**What the green is resting on.** The leg's exit code, the serial frames counted by the step from the leg's own
`logs/guest-serial.log`, the session record read out of the leg's own `reports` directory naming
`booted-observed-and-stopped`, and QEMU's stdout carrying the monitor echo of the `system_powerdown` PC5 typed at it.
The three legs differ only in the backend and the record they were handed: the default leg refuses in its own name at
`exit=4, timed_out=False`, and the leg aimed at PS5 material is still refused by `GuestSession`'s `kernel.kind`
guard — the control that keeps this job from meaning "anything boots".

**Why the two runs are not the same measurement, which is the point of running both.** Each run regenerated its own
builder record and its own nonce: `54427e4d44868950` with `sha256 e73b57e743594eb2…` on the pull request,
`6a8e69e13158db3e` with `sha256 9e529528189670e2…` on the push, and the serial streams differ by a frame (308
against 309). A host-side string planted in the log could not have produced two different random markers arriving at
two different line counts on two runner instances, so the pair is what separates "PC5 read the guest's own words"
from "the job said so".

**What is deliberately not claimed here.** No PS5 guest, no window, no package, no usable state; the genuine-PS5-OS
objective is untouched by this and remains the point of the whole campaign. And no promoted level: `E2` is
`docs/PRODUCT_VISION.md` §5's "a generic guest boots", the substance above is a generic guest booting under the
production path with its identity, digests, argv, state transitions and shutdown on the record, and the promotion is
filed as the owner's decision in `docs/TEST_RESULTS.md` §103 rather than taken by the run that earned it. This entry
changes no level line: `application-builds (E1)` stands until the owner moves it.
## Entry 77 — attempt 25: the third green, both workflow families on one SHA, and the runs that did not happen: `46566603778` / `46566597583` / `46566603721` / `46567636995` at `902584db1`–`267353907`

**The boot, third time, on a head that changed no code.** `46566603778` (pull request, job `142368452474`) at
`902584db1` — a commit that touched documentation and one Python gate and nothing under `app/` — reports
`emulator: pid=5484 exit=0 timed_out=False serial-frames=307` with `pc5.guestboot.result ok`. Its marker is new
again (nonce `625f4f31ea73e81f`, record `sha256 df8d3484c37f9bfa…`) and its frame count differs from both earlier
greens (307 against 308 and 309), while the kernel it booted is byte-identical to theirs
(`be523954ad673a78…`, 10863616 bytes, re-read after fetch on each run). A green that repeats on a no-op commit,
with a fresh guest-side marker each time and a fixed input digest, is the shape this campaign asked for: it says the
mechanism holds rather than that a diff happened to be present.

**Both families, one commit — and how the pairing had to be made.** `46566597583` (push, `build`) at the same
`902584db1` finished `success` with `build and verify` (job `142367086553`), `Real emulator guest integration` and
`UEFI boot under genuine OVMF` all `success`, and it filed `docs/evidence/real-guest/902584db1/`, which verifies in
this workspace at 22 members with `e2_earned=True (11/11 criteria met)`. So both workflow families are green on one
SHA — on **different triggers**, which is stated rather than smoothed, because the asymmetry is part of the result:
the PR-triggered build at the same commit is `46566603721`, and it was cancelled.

**The runs that did not happen, filed as such.** `46566603721` (pull request, `build`, job `142367092892`) is
`completed/cancelled` — `build and verify=cancelled`, `File the guest evidence bundle=skipped` — because `build.yml`
gates on `concurrency: build-${{ github.ref }}` with `cancel-in-progress: true`, and the evidence bot pushed to the
same ref while it was mid-flight. No conclusion is drawn from it in either direction. At the head that replaced it,
`267353907`, the `windows app` family had **no push run at all**: that workflow's `on:push` is gated on `paths:`
(`app/**`, `tools/app_evidence.py`, `tools/ci_annotations.py`, `tools/guest_image.py`, `tools/guest_init.c`, the
workflow itself) and an evidence-only commit matches none of them, while its PR runs sit
`completed/action_required`, waiting for a maintainer to approve them — which this workspace can neither do nor
assume. A `workflow_dispatch` (`46570752266`) was therefore requested so the head could carry its own windows-app result —
a re-run of the affected workflow, not a new experiment. It came back **success** on all five jobs; the
measurement is Entry 78 and record entry 87, and this entry's earlier draft of that sentence said the run was
`in_progress` and promised not to anticipate it, which is why the outcome lives beside it rather than being
quietly folded into the wording.

**One limit on the identity claim, from this run's own numbers.** The step reports `PC5.exe under test … SHA-256:
BBCE9611CA7A65C2…` at `902584db1` and `526EE308D890D455…` two heads earlier — same 280576 bytes, no `app/**` change
between them. A packaged-binary digest therefore binds the *artifact of a run*, not the commit; the claim the job
actually makes — "tied to the packaging job by 1 digest(s) filed in `app-windows-evidence.json`" — is the accurate
form, and it is quoted here so a looser phrase cannot be reconstructed out of this entry.

**What was added here, and what deliberately was not.** `tests/test_real_guest_evidence.py` grew
`test_a_run_that_never_recorded_its_emulator_is_not_earned` (26 cases → 27, with the record's entry for that suite
moved with it), because mapping the grantor's eleven criteria to their tests showed one — `emulator_executed` —
whose refusal path had never been scored: every fixture supplies a `qemu-version.txt`, so the criterion was met in
all 26 and its absence untested. The mutation was run against the tool (making the criterion unconditional turns the
case red: "a run that cannot name its emulator does not earn the level") and the tool is byte-identical afterwards.
No workflow restructure is filed in this entry. The readable channel truncates each step near ten annotations, which
is why the boot claim's tail and that step's whole `did not prove, whatever the lines above say:` list are absent
from every run, red and green alike; the raw log is unreachable from here (`gh run view --log` returns zero bytes,
as `gh run download` does), so the cause is not established and shrinking the block to fit a cap that has not been
demonstrated would be a guess with a hosted run spent on it. §104 records the observation, the two candidate causes,
and the fix as the next cycle's first item. Meanwhile the caveats live where they can be read: §99 through §104,
`record.json`'s `not_proven` array, and the PR body (the measurement that this entry's own next paragraph files is entry 78).


## Entry 78 — the head's own green, from a dispatched re-run: `46570752266` at `267353907`, and two steps that both stop at ten

**Why a dispatch, and what it is not.** `windows app` fires on pushes that touch `app/**` or its `tools/` producers, so
the head `267353907` — a commit whose only content is the evidence bundle for `902584db1` — would have no push run for
that workflow at all, and its pull-request runs (`46566862494`, and `46566862506` on the build side) sit
`completed/action_required` awaiting a maintainer's approval. Rather than let the head go without a windows-app result
and reason from `902584db1` two commits back, the workflow was dispatched: one `gh workflow run`, no fixture touched,
no re-run dressed as a trigger — and it is filed with `kind: "workflow_dispatch"` and given its own tally in the
closing line, because the record's rule is that a supplement never enters either trigger's count.

**What it measured.** All five jobs `success`: `PC5.exe builds and packages on Windows` `142381018380`, `Application
structure gates` `142381018660`, `which app milestones this touches` `142381018682`, `PC5.Core builds and tests
cross-platform` `142381018804`, `PC5.exe starts, holds and stops a real guest` `142382721432`. The guest leg reads
`emulator: pid=5940 exit=0 timed_out=False serial-frames=307 verdict-line=2026-12-01T03:55:23.1943406+00:00 INFO
[guestboot] pc5.guestboot.result ok`, and the two controls still refuse in their own names — `default: pid=5132
exit=4 … engine-is-not-the-test-workload; guest-lifecycle-completed` and `refused: pid=2492 exit=4 …
guest-lifecycle-completed`. Identity facts moved the way they should: nonce `a63943b4ac6307d0` and image record
`sha256 4da63acbefeccfcd…` are new to this run, while the pinned kernel is again `be523954ad673a78…` at 10863616
bytes, fetched and typed by digest before any identity test. So the head that the owner reviews is green on both
families on its own SHA: `build` push `46567636995` and this dispatched `windows app`, at `267353907`.

**One open question closes, and it closes on a number.** §104 recorded that the milestone claim block appears as ten
annotation lines (L92–L101) with three of thirteen items missing, and said the cause could not be chosen between a
per-step cap and the step simply running out of things to say. This run carries **29** annotations — not the 15 of
the two earlier heads — and among them a *second, unrelated* step's block also occupies exactly ten lines: the
per-leg reads at L306–L324 (`default:`, `refused:`, `emulator:` with their backend-settings, stdout and verdict lines).
Two independent steps, the same ceiling, no content difference that would explain it: a per-step annotation cap at ten
is now the better account, which is what the recommended fix rests on — emit the boot claim as one self-contained
annotation and move the caveats into a step of their own, since a new step carries a new budget. It remains an
inference from the surviving channel, because the raw log is unreachable here (`gh run view --log` returns zero bytes),
and no restructure is filed in this cycle.

**The identity limit, re-measured.** The packaged binary's digest is `51F5ED6EF459E761…` here, for the same 280576
bytes reported as `BBCE9611CA7A65C2…` at `902584db1` and `526EE308D890D455…` at `8fd7e8e52` — three digests across
three runs whose `app/**` content is identical. That is the strongest form of the finding §104 states: a binary digest
binds the artifact of a run, not the commit, and the only accurate claim is the step's own wording — "tied to the
packaging job by 1 digest(s) filed in `app-windows-evidence.json`". Anyone reading "the binary at this commit" into
these entries is reading something the evidence does not support, on any of the three heads ("these entries" means
this entry, entry 79, which is where the sentence was written).

## Entry 79 — attempt 26: the two families green on one trigger at last, the head's approval wall explained, and the claim block given a carrier that cannot truncate

**The pairing the record wanted, obtained on one trigger.** Four runs at `7d23e3fce`, all four read with their trigger
named: `windows app` pull request `46574569450` **success** with all five jobs green, its guest job `142395095473`
reporting `emulator: pid=9208 exit=0 timed_out=False serial-frames=308` and `pc5.guestboot.result ok`, `refused:
pid=9032 exit=4` and `default: pid=7740 exit=4` both refusing in their own names; and `build` pull request
`46574569444` **success** — `build and verify` `142393832150`, `Real emulator guest integration` `142393832488`,
`UEFI boot under genuine OVMF` `142393832572` — with `File the guest evidence bundle` `142394720148` and
`publish release assets` `142404891654` **skipped**. That is both families green on one SHA **on the same trigger**,
which 25 attempts had never produced; the two skips are the workflow's own design — filing is push-only so a PR
cannot write to the branch, publishing waits for a tag — and are named rather than folded into the word "success".
The push twin `46574562653` ended **cancelled** after its filing job had already committed
`docs/evidence/real-guest/7d23e3fce/`, which verifies here at 22 members with `e2_earned=True (11/11 criteria met)`,
`run_id 46574562653`, and whose own `absent` list names `build_exit:boot-1` and `build_exit:boot-2`. Both halves of
that sentence are the finding: a cancelled run is not a green, and a bundle filed before the cancellation is not
false because the job was interrupted afterwards.

**Why the head has no build run of its own, and what the recovery ref did.** PR #55's head is now `c2053ae25`, which
is a commit written by `github-actions[bot]` with the workflow's own token. Consequences, measured rather than
guessed: GitHub started **no push workflow at all** for it (`build.yml` fires on `push: branches: ["**"]` with no path
filter, and a bot-token push does not enqueue one), and its two pull-request runs — `46574874202` (`windows app`)
and `46574874134` (`build`) — sit `action_required` with `github-actions[bot]` as actor, awaiting a maintainer. Every
push this workspace made ran immediately. So the head's coverage came from `workflow_dispatch`
(`46575105397`, **success**, five jobs) exactly as at `267353907`, and the pending approvals are reported as the
owner's action, named in §106, not bypassed. One side effect is filed so it cannot be mistaken for coverage:
**creating the preservation ref `recovery/pr55-head-c2053ae25` is itself a push**, so `build` started a run
(`46577984206`) at the same `head_sha` on a *different* ref. Two runs, one SHA, two refs — which is why `headBranch`
is in the entry's text and not inferred from the commit.

**The truncation, settled: it is the channel, not this repository, and the fix is a carrier.** §104 left two
hypotheses open and §105 narrowed them to a per-step ceiling of ten. This cycle checked the emitter first, because
the first place to look for a cap is your own code: the guest job's `Say` writes one `::notice::` per call with no
counter (`if ($Bad) { "::error::…" } else { "::notice::…" }`), and the tool that *does* cap —
`tools/ci_annotations.py`, `--limit` defaulting to 20 and passed 25 by these jobs — is not the thing that produced
those lines. The `actions/runner` issue corpus shows no runner-side annotation-count limit, and the API returned 29
annotations for the job at both `267353907` and `7d23e3fce`, so it is not a per-job ceiling either; two unrelated
steps stop at exactly ten each. The raw log keeps the whole block, and the log is unreachable from the environment
that writes this evidence (`gh run view --log` returns zero bytes). Conclusion: a service-side per-step cap, real,
and not something to compress the claim to fit.

So the claim block now has a carrier that cannot truncate. The launch step already had the pattern — its `Say`
accumulates into `$script:diags`, which is folded into `build/app-launch.json` — and the guest step's `Say` printed
without keeping. It now keeps: every line goes to `$script:claim`, the step ends by writing
`build/guest-boot/claim.txt`, a new step (`Say how many lines the annotation channel could not carry`) prints the
block's **line count and SHA-256 as its first annotations, in a step with fresh budget**, and exports
`claim_lines`/`claim_sha256`; a second new step uploads `pc5-app-guest-claim`. Both new steps carry the existing
upload's guard, `always() && steps.exe.conclusion != ''`, so a job that never named a binary is not answered with a
second red about a missing file. The count is measured (`$($lines.Count)`), never literal, because a hardcoded number
is how a count survives the change that made it false. `LaunchEvidenceTests` grew
`test_the_guest_claim_block_is_filed_whole_because_the_annotation_channel_caps_at_ten` (37 → 38) pinning all four
parts, mutation-checked twice — deleting the accumulator and replacing `$($lines.Count)` with `14` each turn it red —
and this head touches `.github/workflows/windows-app.yml`, which is inside the path filter, so the fix is validated by
the ordinary trigger rather than by inspection.

**The E2 audit, done against the source rather than the claim.** Four bundles now verify in this workspace, each at
22 members and `e2_earned=True (11/11 criteria met)`: `902584db1`, `8fd7e8e52`, `42af2ceb3`, `7d23e3fce`. Two
findings the summary did not carry. First, offline verification proves *integrity*, not *recomputation*: `make check`
re-hashes the members, while `image_identity_holds` re-hashes the kernel and initramfs on the runner's disk, which no
clone has — so a reader here confirms the record was not altered, and takes the digests from the run. Second, the
criterion that just received its missing boundary test, `emulator_executed`, is the weakest of the eleven *by
construction*: it requires the recorded version file to contain `QEMU emulator version`, and nothing binds that file
to the emulator's own execution — the bundles' positive evidence is `QEMU emulator version 8.2.2
(Debian 1:8.2.2+ds-0ubuntu1.18)` on the Linux `build` family, against `QEMU 11.1.0` provisioned by choco on the
Windows `windows app` family, two different emulators in two different dimensions. What makes the level hold anyway is
`production_backend_observed_it`, which asks for four things at once — the shipped backend logging a pid, the
completion line quoting this image's nonce, the E2 claim line, and the runner's own process list agreeing on that pid
— and `marker_originated_in_the_guest`, which refuses a boot id equal to the host's or already present in the
provisioning log. The distinction between the three claims stays three ways: the criteria are satisfied; promotion is
the owner's to authorise; and no bundle in this repository says anything whatsoever about a PS5 system software
running.

**The numbering repair, and how it was proved not to eat anything.** The launch README carried three headings
numbered `## Entry 64` (two written in `f9f33cf`, one in `60351f0`) after a renumber went wrong in the same way this
file's own history warns about. It is fixed here: 36 headings, contiguous `43..78`, all unique and ascending, every
word of the three entries preserved. 36 prose references in this file, `docs/TEST_RESULTS.md`, `docs/CHANGELOG.md`
and `record.json` were shifted with their entries, and one ambiguous site — `CHANGELOG`'s "entries 79–80" — which
means `record.json` runs and never did mean README entries — now says "`record.json` runs 79–80". The proof of
containment is mechanical: the diff's changed lines are only lines bearing an entry number, plus that one
clarification; `make docs-check` still resolves every link, anchor and cited path (no document linked into these
headings by slug, which is why a renumber was possible at all); and a scan for references pointing at a heading that
does not exist returns nothing.

**The milestone this cycle built toward, and the one thing it had to retract first.** `M24`'s "storage state" half
and `M27`'s first step share a precondition the repository had never implemented: before anything can be recorded
about an installation, the application has to be able to say what a candidate image file *is*, from a measurement.
So `app/src/PC5.Core/Storage/SystemImageIntake.cs` adds the `pc5-system-image/1` descriptor and a classifier whose
ten statuses are all of the kind a file can answer — `NotConfigured`, `DescriptorAbsent`, `MalformedDescriptor`,
`PayloadAbsent`, `PointerOnly`, `PayloadUnreadable`, `IdentityMismatch`, `SizeMismatch`, `Verified`, `RefusedSource`
— where `PointerOnly` is the exact shape of this repository's own `PS5UPDATE.PUP` (135 bytes naming 1.4 GB), and
`RefusedSource` fires on the words in the descriptor **before any byte of the payload is opened**, so a correct hash
cannot be traded for permission. `DigestOf` is public on purpose: M21 asks for "the storage image hash recorded
before and after", and taking both halves from one function is what stops them drifting into two sentences that
disagree. The settings key `systemImageIntake` lives in `Pc5Settings` beside `guestImageRecord` and carries the same
absolute-path rule, because declaring a key and not reading it is the defect entry 74 had to file for that sibling.
`app/tests/PC5.Core.Tests/SystemImageIntakeTests.cs` holds 10 xUnit cases over the whole matrix from both sides;
`tests/test_pc5_app_structure.py::SystemImageIntakeGateTests` holds 4 host-side cases pinning what a fixture cannot
— that no status is untested, that the refusal precedes the read, that the key is validated, and that no verb
stronger than *measuring* reaches the surface; both of that class's sharper rules were mutation-checked before
committing — hashing the payload before the refusal is reached turns the ordering case red, and adding an eleventh
status no test names turns the coverage case red. Nothing here mounts, copies, decrypts or runs anything, and nothing
here is a step toward genuine PS5 execution: `M21` stays blocked, and `BlockedOnInput` is the category this class
throws precisely because that is what it is.

**A retraction, filed in the same entry as the work that forced it.** Trying to wire the intake into the application
surface is what exposed this, and it has to be stated plainly: **at the head, the committed `app/src/PC5.App/` is
nine files** — `App.xaml`, `App.xaml.cs`, `MainWindow.xaml`, `MainWindow.xaml.cs`, `PC5.App.csproj`,
`Diagnostics/GuestBootRun.cs`, `Diagnostics/StartupSelfCheck.cs`, `Platform/WindowsHostProbe.cs`,
`ViewModels/LifecycleViewModel.cs`. There is no `Controls/`, `Views/`, `Services/`, `Models/`, `Errors/` or
`Converters/` directory, no `app.manifest`, no `appsettings.json`, and no `MainViewModel.cs` — verified against the
platform and not the sandbox (`GET /repos/SpicyBadran/PC5/git/trees/<head>?recursive=1` lists 45 blobs under
`app/`; `git log --all -- app/src/PC5.App/Services/SettingsStore.cs` names no commit that ever carried that path). So
the `StatusBarControl`/`VmConfigPanel`/`SettingsStore`/`appsettings.json` wiring described in entries 77–79, and the
`FirmwarePathStore` plus `docs/DRIVE_MAPPING_TEMPLATE.md` plus `tests/test_firmware_path_store.py` work of §104, are
**drafts that lived in a sandbox worktree and were never committed**: the branch has never built them, and no hosted
run has ever compiled them. Two consequences, both kept. The prose in those entries is a record of an attempt, not
of shipped behaviour, and must be read that way; and the committed home for settings is
`app/src/PC5.Core/Configuration/{Pc5Settings,SettingsStore}.cs`, which is where this cycle's key went instead — a
file that exists, is compiled by both hosted families, and already carries `guestImageRecord`'s validation rule.
The lesson generalises: a claim in this record is backed only to the depth of `git ls-files`, which is why the
ceiling has to be read from the tree and not from the narrative.

## Entry 80 — attempt 27: the trigger asymmetry resolved to the runner, the boot structures given a read-only reader, and a design checked by a twin before the compiler was asked

**The PR-vs-push question, answered with step tables rather than inference.** Campaign 26 left one gap that mattered:
`windows app` was green on push and red on `pull_request` at the same SHA. The workflow was read for a trigger
condition and has none — no `github.event_name`, no `secrets.` reference, no per-trigger permission difference in the
guest job. The mechanism is instead in the step graph, which the API reports per job: at `bb8de6aa3` the
`pull_request` guest job `142421673437` has step 7 `Provision QEMU (fail, never skip, when it cannot)` = **failure**,
steps 8–12 (`Provision a third-party Linux kernel`, `Provision a compiler that can build a Linux payload`, `Build
the guest image with PC5's own builder…`, `The three PC5 homes…`, `Start, hold, stop and report`) = **skipped**
because a step before them died, and steps 13–16 = success on their own `always()`. The `push` guest job
`142421546385` has the identical 16 steps **all success**, including `emulator: pid=4936 exit=0 timed_out=False
serial-frames=308` with `pc5.guestboot.result ok`. So the two triggers ran the same text against different runner
state: on the PR run `choco` reported exit code 0 and produced no binary that passes the step's own banner test,
while on the push run it produced one. Nothing was changed to equalise them, no permission was widened, no secret
was referenced, and the refusal is the correct boundary — a job that invented an emulator banner would be making a
claim about a binary nobody can name.

**What was fixed is the explanation, because the explanation was the thing that was false.** That refusal said
`What was tried and why it was rejected: C:\Program Files (x86)\Android\android-sdk\emulator\qemu\windows-x86_64\
qemu-system-x86_64.exe exists and answered nothing at all to --version || ` — *the same path twice*, and nothing at
all about the locations that were absent. Twice because the search runs twice (before and after the install) and
each pass appended its own rejection; nothing about the absences because the step only recorded files it found. A
reader therefore could not distinguish "Chocolatey put a binary somewhere this step does not look" (a finding about
this repository) from "Chocolatey reported success and placed nothing" (a finding about the runner) — the exact
class of ambiguity this record exists to remove. The step now deduplicates the rejection list before quoting it,
names the searched-and-absent locations in both the annotation and `refusals.txt`, and asks the package manager in
its own words what it has (`choco list --limit-output --exact qemu`), exporting that as `choco_list` and putting it
in the refusal sentence. `LaunchEvidenceTests.test_the_emulator_refusal_names_the_absent_locations_as_well_as_the_rejected_ones`
(38 → 39) pins all of it *and* that the step still `exit 1`s. Its four properties were then probed by mutation,
and the answer is not uniform: deleting the `choco_list` export, deleting the `exit 1`, and dropping the
`searched and absent:` clause each turn it red, but the **deduplication is redundant at the assertion's level** —
the step contains five `Select-Object -Unique` sites, and removing one leaves the others satisfying the same
`assertIn`, so red requires removing all five. That is recorded instead of being smoothed into "mutation-checked":
the property is real but soft, and a future edit that drops the deduplication from one pipeline would keep a green
gate. `make check` is what proves the other three are load-bearing. No concurrency setting,
trigger, permission or path filter was touched, and the two runs that need a maintainer at the current head are
named with their IDs rather than worked around.

**The carrier, measured on both a green and a red run.** The artifact `pc5-app-guest-claim` exists on the green push
run (1540 bytes, `expired=false`) and its claim block measured **24 lines, 2735 bytes, sha256 42294F5BCE0B14C1…**
against a channel that displays ten per step; on the red PR run the same steps measured **22 lines, 2234 bytes,
sha256 FD6928123C12C62A…**. Campaign 26 had inferred a thirteen-line block losing three items from a job carrying
29 annotations; the direct measurement is now on both families of outcome, and the record says the count rather
than the count plus a wish.

**The milestone: structure, read and refused, without touching it.** `M24`'s "storage state" half and `M27`'s first
step both need the application to answer "what is this image, and does it have boot structures at all" from bytes
rather than from a filename. `app/src/PC5.Core/Storage/Iso9660ElTorito.cs` adds a read-only walk over the volume
descriptor set and the El Torito boot catalog: 16 statuses (`NotConfigured`, `ImageAbsent`, `NotIso9660Image`,
`InvalidVolumeDescriptor`, `BootRecordAbsent`, `InvalidBootRecord`, `CatalogAbsent`, `InvalidCatalog`,
`InvalidValidationEntry`, `InvalidBootEntry`, `UnsupportedMediaType`, `BootImageOutOfBounds`, `TruncatedImage`,
`IntakeNotVerified`, `ImageChangedDuringRead`, `VerifiedStructure`), each a measurement against the length actually
supplied. It validates the `CD001` identifier and descriptor version at LBA 16 and requires the primary descriptor
first; cross-checks the volume space size's little- and big-endian halves against each other; recognises the
`EL TORITO SPECIFICATION` boot record and its catalog LBA at offset 71; enforces the validation entry's `0x01`
identifier, its zero extension and the checksum rule that the entry's 16-bit words sum to zero; then reads the
initial entry's bootable flag, media type, load segment, system type, sector count and load LBA, expanding the two
"zero means" cases the format defines instead of multiplying them out to an empty image. Every offset goes through
`TryByteOffset`, which refuses rather than wraps, so an entry claiming the maximum 32-bit LBA is reported as out of
bounds and never as a negative read. It reads one fixed 2048-byte sector at a time, caps the structures it trusts,
opens with `FileAccess.Read`, and has no write or create mode anywhere in the file.

**The integration, kept narrow and refusal-first.** `FromVerifiedIntake` accepts structure work only from a
`SystemImageReport` whose status is `Verified`; everything else — `RefusedSource`, `PointerOnly`, a mismatch, an
absent payload — returns `IntakeNotVerified` **without opening the candidate**, and the report carries no digests
and no entry in that case, which is how the fixture proves the ordering rather than asserting it. The before/after
digest pair `M21` asks for is taken with the intake's own `DigestOf` on both sides, and the comparison lives in a
public `AttachIntakeDigests` so that the stability rule is testable directly: a fixture would otherwise have to win
a race against the filesystem to reach `ImageChangedDuringRead`, and a test that depends on winning a race passes by
accident. A verified candidate whose digests differ reports the change, not the structure.

**Why the design was checked twice, and what the second check caught.** No .NET SDK exists in this environment, and
a Python gate over C# text cannot tell whether a parser computes the right answer. So the parser's control flow was
ported to a Python twin and run over the same synthetic images the xUnit file builds, before anything was pushed.
It ran 29 designed cases and the first pass refused 24. One over-strict rule caused 21 of those: the reserved bytes
after `EL TORITO SPECIFICATION` were required to be spaces, and images — including this one — zero-fill them, so a
valid image would have been refused for a formatting habit. Two more were design defects the twin caught in the
other two directions: the post-terminator probe ran after a *zero block* as well as after an explicit `255`, which
turns a hole in a sparse image into a false `InvalidVolumeDescriptor`; and the entry loop read the catalog's
trailing zero padding as a malformed boot entry, which would have refused every well-formed image holding fewer
than 63 entries. One failure was the fixture's fault and not the parser's, which is the same check useful in
reverse: a terminator *is* a descriptor and carries `CD001`, and a builder that wrote only the type byte made a
correct rule look broken. After the three parser fixes and the one fixture fix the twin reports 29 of 29, the field
values it prints match what the xUnit cases assert (3 descriptors, 1 entry, catalog at LBA 19, 40 declared sectors,
2048 bytes at offset 40960, load segment 0x07C0), and a 32-byte mutation sweep over the validation entry finds no
byte whose corruption a verified verdict can survive. That does not make the C# correct — the hosted
`PC5.Core builds and tests cross-platform` and `PC5.exe builds and packages on Windows` jobs remain the authority
for compilation and execution, and are read after the push rather than before it.

**A defect in this file that the previous entry had declared fixed, and the gate that now forbids it.** Entry 79's
renumbering paragraph states that the launch README now carries "36 headings, contiguous `43..78`, all unique and
ascending", and that the proof was mechanical. It is not. Measured at `2ce74fc` the file held 37 headings in which
`77` appeared twice and `78` three times while `65` and `66` named nothing: the script that raised old blocks 65 and
66 to 67 and 68 left the blocks that already carried 67 and 68 where they were, so the repair bought the three
duplicated `64`s at the cost of two new collisions — and the two sites `025b8c3` itself added (the attempt-25 and
head-green entries, filed as `77`/`78`) collided with the entries above them. Nothing caught it because nothing
checks it: `make docs-check` resolves links, anchors and cited paths, and the only numbering gate in the suite
recomputes the closing count line. So the rule is now a test —
`GuestEvidenceTests.test_the_launch_read_entry_headings_are_unique_and_contiguous_by_position` (14 → 15) derives the
numbers from file position and requires them strictly ascending, unduplicated and gapless, and it was red on the
committed file before this paragraph was written. The repair itself is mechanical and lossless: 38 headings
`43..80` in file order, every entry's body byte-identical apart from the reference numbers that legitimately moved
(asserted by diffing all 37 old block bodies against their new counterparts with the `entry NN` pattern normalised),
and 60 references rewritten inside the README plus 8 in `docs/TEST_RESULTS.md`, 12 in `docs/CHANGELOG.md` and 7 in
`record.json`. References whose old number was ambiguous — `77` and `78` each named two or three headings — cannot
be remapped mechanically, and are fixed by reading what they were written to point at: three of them had been raised
by `025b8c3` from old `75`/`76` into the then-unique numbers and are now `77`/`78`, and two forward pointers and one
self-reference are now written with their target named ("the measurement that this entry's own next paragraph files is
entry 78"). `docs/TEST_RESULTS.md` §107's own numbering claim, and this entry's, are stated as measured, because a
prose assertion of having fixed a numbering scheme is worth the mechanism that checks it.

**Gates and bookkeeping.** `tests/test_pc5_app_structure.py::Iso9660ElToritoGateTests` adds 5 host-side cases for
the four properties a same-assembly fixture cannot hold: no status ships untested, no unbounded read or allocation
(`new byte[…]` may not be sized from a length field; `ReadToEnd`, `File.ReadAllBytes` and any create/truncate mode
are absent), the intake refusal is ordered before the walk, the sentence keeps its denials and gains no affirmative
verb, and the two arithmetic rules (endianness agreement, PVD-first) survive in source with a fixture refusing each.
Two of its own assertions were wrong on the first attempt and are recorded as such: one looked for the refusal's
status *before* the guard that produces it, and one grepped the fixture's lowercase field name instead of the C#
property's spelling — the third banned a phrase ("is bootable") that legitimately appears inside the denial, which
is the reminder that a vocabulary gate must forbid claims, not honesty. `record.json` gains 10 runs (97 → 107; 64
`pull_request`, 41 `push`, 2 dispatched), one `gates_added` row in the array's own five-key shape — the C# xUnit
classes are named in this entry and in §107 rather than in `gates_added`, because that array's rows are checked
against Python method counts — and `LaunchEvidenceTests` at 39 cases with its new name appended inside its own
`case_names` array. The 10 rows went into `deliverable_identification.same_commit_twice.pairs_filed_here` on the
first attempt, because an indentation-matched `}` search hits that nested array before the top-level one; the
repair lifts them out and re-aims at `runs`, and the record is asserted to hold 107 unique ids, the same
`pairs_filed_here` count it had, and `level` still `application-builds (E1)`.

**The gates were mutation-probed too, and three of them were not gates.** Ten probes were run against
`Iso9660ElToritoGateTests`, each mutating the C# and re-running one test method, with the sources restored
byte-identically afterwards (`sha256 -c` on both files). Nine turned red with the expected clause. One — reading the
candidate with write access — **stayed green**, because `assertIn("FileAccess.Read")` is satisfied by
`FileAccess.ReadWrite`: a prefix assertion that cannot see the mutation it claims to forbid. Two more were weak for
the same family of reason: the cap assertion was satisfied by any one surviving mention of `MaxStructures`, and the
refusal-ordering assertion compared the position of the guard rather than anything inside it, so disabling the guard
(`if (false && …)`) left the early return intact and the file genuinely still refusing. All three were rewritten —
token sets instead of substrings, a count of bounded loop headers instead of an identifier, and a clause check
inside the guard — and the probe re-run: red, red, red, with the tenth documented as a property the ordering
assertion cannot see rather than one it "caught". The lesson is the same one the twin taught: a gate earns its
keep only by being broken on purpose, and a green baseline proves nothing about what it would notice.

**The tree, re-measured rather than remembered.** `git ls-files app/` returns **47** tracked blobs at this head,
which is the 45 the previous entry measured plus exactly the two files this entry adds — the parser and its xUnit
file — and `GET /repos/SpicyBadran/PC5/git/trees/<sha>?recursive=1` returns the same 47 at `bb8de6aa3`, so the
sandbox and the platform agree for once and no third count is needed. `app/PC5.sln` is one of those 47 and is
**tracked**: an earlier working note in this cycle claimed a root-level solution file existed untracked and needed
`git add`, and both halves were false — there is no `PC5.sln` at the repository root, and the real one never needed
rescuing. That claim was checked against `git status --porcelain` and `git ls-files "*.sln"` before anything was
committed, which is the only reason it did not become a second `FirmwarePathStore`.

**What this entry does not claim.** No ISO in this repository is a PS5 image, and none was read: every fixture is
bytes the test wrote. A verified El Torito entry proves structure only — not that anything boots, not that the
payload is a kernel, not that `M21` moved. The four dimensions stay separate, `M27` stays `in_progress`, and the
ceiling is untouched because the owner decides promotion, not a parser that works.
**The hosted compile falsified the local verification, and the record says so.** `make check` was green here and the
C# did not build: both `build` jobs (Linux `PC5.Core builds and tests cross-platform`, Windows `PC5.exe builds and
packages on Windows`) at push run `46591292611` and PR run `46591297224` failed on **one** error —
`app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs:297 CS1503: Argument 1: cannot convert from 'long' to 'int'` — a
`[Theory]` that hands the walk an LBA of 9999 through an `Options` field declared `int`. The balance check, the API
audit and the Python twin all inspected the parser's control flow and none of them typed the fixture's parameter
list, so the defect was invisible to every tool available in this sandbox and visible the moment a compiler saw it.
Fixed by widening `CatalogLbaField` to `long` and narrowing once, inside the guard that bounds it, to an `int` index;
the annotation sweep also surfaced two `CS8604`-class warnings in the parser (a possibly-null `detail` argument in
`Fail`) which are recorded as warnings, not errors, and left: `TreatWarningsAsErrors` is `false` in this repository
by decision. The 29/29 twin result therefore describes the **design**, and the compiler is the authority for the
**code** — the two are not interchangeable, which is exactly why `make check` here cannot close a C# milestone.
**The state at the moment of filing, with nothing inferred forward.** `record.json` carries four rows at `8b6cb62`:
`46591292611`/`46591297224` (`windows app`, push and pull request) as `completed failure` with the compile error
quoted from each job's annotations, and `46591292512`/`46591297275` (`build`, same two triggers) as `in_progress`
with the explicit words that an unfinished row is not a conclusion — the rule that filing them forced, recorded in
§107 and pinned by `LaunchEvidenceTests.test_an_unfinished_run_may_be_filed_only_saying_that_it_is_unfinished`
(39 → 40, red on an older row when its qualifier is deleted, which is the mutation that proves it). Whether the
`CS1503` fix compiles is a fact the next push produces and a later row records; the two `build` rows above are not
evidence about it, and no run id for a head that has not been pushed appears anywhere in this file.

## Entry 81 — attempt 27 read the platform's answer, and the answer was a typed number: `46593027381` / `46593033778` at `56e6f38`

Entry 80 closed with a sentence that refused to forecast: *whether the `CS1503` fix compiles is a fact the next
push produces and a later row records*. The push happened, and this entry is that record.

**The compile error is gone, and that is a result, not a step back.** Both `windows app` twins at `56e6f38` are
still `completed failure`, but the test job now reads `Failed! Failed: 1, Passed: 163, Skipped: 0, Total: 164` —
403 ms on the push, 497 ms on the pull request. The assembly compiled and 164 cases ran where previously none did,
which is the evidence the widening of `CatalogLbaField` was needed rather than cosmetic. `Application structure
gates (no .NET required)` stayed green on both, as it must: it reads the C# as text and could not see either
failure.

**The red could not be named from here, and that was the interesting part.** Four channels were tried for the one
failing case's name and three are dead ends worth recording so the next person does not walk them: the annotation
API returns the summary line plus 17 build warnings and no test name; `actions/jobs/<id>/logs` returns `EOF`
through `gh api` and `302` for zero bytes through `curl`; `gh run view --log` decodes to nothing; the artifact
`pc5-app-core-diagnostics`, which does carry the `.trx`, was not reachable either. Only the annotations endpoint
works from this sandbox, and it is capped and summarised. The warnings pointed somewhere plausible — `CA1305` at
`app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs:386`, a culture-sensitive `ToString` — and the honest move was
to refuse that hypothesis rather than fix it: a locale reading predicts failures at the *other* 40-odd
`ToString` sites and at neither of the two jobs' identical `dotnet test` lines, so it explains nothing about why
exactly one case is red.

**What ruled the culture reading out was the count, not the warning.** The Windows packaging job ran the same
assembly on the same commit and printed the identical `Failed: 1, Passed: 163, Skipped: 0, Total: 164`, and its
`dotnet test` also carries a `--logger trx` whose console tail the reporter matched the same way. Two runners, two
cultures, one red row out of 164 in ~450 ms — that is the shape of a deterministic arithmetic disagreement, not of
a locale. `CA1305` is a warning about a `ToString` and this repository sets `TreatWarningsAsErrors` to `false`, so
it could not have failed anything; recording it as the suspect for a cycle is the cost of a channel that reports a
tally without a name, which is why the instrument below was built.

**The cause was found by doing the arithmetic.** The same file, twelve lines below the suspected one, pins
`LbaToOffsetIsSectorSizeMultiplicationAndNothingElse` with a hand-typed expectation: `4294967295 × 2048` was
written as `8796092874752`, and the product is `8796093020160` — 145 408 bytes apart, one digit transposed in a
13-character literal. Exactly one assertion in that assembly could fail on a runner that agrees with every other
one, and this is it. `Iso9660ElToritoGateTests.test_the_lba_products_in_the_fixture_are_multiplications_and_not_typing`
now recomputes all four `[InlineData]` pairs against the sector size the parser publishes, so this class of
mistake is caught on a host with no .NET SDK at all; the gate is red on the shipped literal and on a second
mis-typed pair, green on the corrected file.

**And the instrument that would have named it is now in the workflow.** `tools/app_evidence.py --name-failures
<path.trx>` reads `UnitTestResult` elements, prints each `Failed` case's `testName` and first message line as a
`::notice::`, says plainly when the file is absent or unparseable, and exits 0 in every branch. Both build jobs
call it in an `if: always()` step after their annotation pass. It exists because the console is not a record: the
reporter in `tools/ci_annotations.py` already tries to read that name out of `dotnet test`'s prose, and the
runner is free to change the prose — which is exactly what happened here, since the tally matched and the
per-case line did not. `LaunchEvidenceTests.test_the_hosted_test_run_names_its_failed_cases_from_the_result_file`
holds the two steps, their `always()`, their own result-file paths and the exit-0 rule in force (39 → 41 cases
across this cycle, with `Iso9660ElToritoGateTests` at 6).

**Two `8b6cb62` rows were restated rather than left to rot.** `46591292512` and `46591297275` were filed at entry
80 as unfinished, and they finished as `cancelled`: `UEFI boot under genuine OVMF`, `build and verify` and
`publish release assets` all carry the platform's cancellation, while the two guest jobs on the push are
`success`. The rows stay, with the cancellation spelled out, because a run that did not conclude is evidence about
nothing and the file has to keep saying so instead of quietly becoming vague. The four `56e6f38` rows are filed the
same careful way — the two `windows app` twins with the numbers above, and the two `build` twins with
`build and verify` **in progress when this row was filed**, which is the sentence
`test_an_unfinished_run_may_be_filed_only_saying_that_it_is_unfinished` requires and the reason it exists.

**Three more boots landed in the repository while this entry was open.** `941f33c` filed the bundle at `8b6cb623b`,
`209eb35` the one at `56e6f382d`, and `49f8098` the one at `5701c42d1` — each from a green `Real emulator guest
integration` run, the first two at heads where `windows app` was red. `docs/evidence/real-guest/` held 37 bundles
when this entry was drafted and 38 when it was filed; all 38 verify under `tools/evidence_bundle.py verify`, counted
on 2026-12-01 at `49f8098`. The head is named with the number because a bundle inventory is a reading of a tree and
not a property of a document, and the 35 that entry 80 counted is kept in view only to show how fast that reading
moves. The juxtaposition is the point: a red unit-test assembly and a green real-guest boot are statements about
different things, and the evidence ladder moved only on the half that had its own measurement.

**What this says and does not say.** A green `make check` here cannot see a C# type error and, as of this entry,
cannot see a mistyped constant either; the only authority for the code is a compiler, and the only authority for
behaviour is a run in its own environment. What is unchanged by all of it: the level stays `application-builds
(E1)`, `not_proven` stays ten entries, PR #55 stays open, and no promotion is claimed by an entry that describes
a green guest job on somebody else's firmware.

## Entry 82 — the head where the compiler agreed: `164 of 164`, the guest job green on the pull request for the first time, and the naming step printing a green: `46598314079` / `46598325085` at `841b7d4`

Entry 81 closed with a prediction it did not dare file as a result — one typed constant, one red case, and the
question of greenness left to the next run. The next run happened while this file was being edited.

**`windows app` is green on both triggers at `841b7d4`, every job of both runs.** `PC5.Core builds and tests
cross-platform` reports `status passed (164 of 164 tests passed (0 skipped)), milestones M23, tests 164/164 passed,
0 failed, ceiling: application-builds (E1); no guest of any kind ran here`. That is the arithmetic close of the
previous entry: the fixture's four LBA pairs, one of them 145 408 bytes wrong, was the only thing failing, and
correcting it left nothing else red on either platform. `PC5.exe builds and packages on Windows` reports the launch
in its own words — `started=True exit=0 timedOut=False initialized=True marker-chars=75 record=True`,
`process created=True pid=9464 exit=0`, `corehost trace: exists=True bytes=223313`, the version line
`1.0.0+841b7d423e506d6abc1a4a0477af12d03672512f` — and `Application structure gates (no .NET required)` and
`which app milestones this touches` are green beside it.

**The pull-request guest job is green, and nothing in the workflow was changed to make it so.** `PC5.exe starts,
holds and stops a real guest` succeeded on `pull_request` as well as on push, printing `an emulator was provisioned
by this job and answered on its own: QEMU emulator version 11.1.0 (v11.1.0-12130-ge470268ff4)`. Entry 79's
conclusion was that the refusal lived in the runner's provisioning and not in any `github.event_name` condition;
`windows-app.yml` has had no such condition added, and the step that refuses when QEMU is absent is byte-for-byte
the step that has been refusing. A runner that stopped being the problem is the confirmation; it is not a fix this
repository can claim, and the refusal step stays exactly as load-bearing as it was. The negative-control leg still
printed its own refusal inside the green job (`engine-is-not-the-test-workload`, `pc5.guestboot.result failed`),
which is what a check that can fail looks like when it is working.

**The new instrument printed on green, which is the half no local test could prove.** `the result file holds no
Failed case, so the red is not a test assertion (a build or a runner failure is)` is the notice
`tools/app_evidence.py --name-failures` emits when the `.trx` is clean, and seeing it in a hosted annotation set is
what distinguishes "the step ran and found nothing" from "the step did not run at all" — the same distinction this
record draws between `not_run` and a zero. The claim carrier, meanwhile, reported its own truncation on a green
run: `claim block filed whole: 24 lines, 2735 bytes, sha256 A46770C113C073A2058A58FFA7AD0A2FCE8A12C5BA6E45E29E023718F9BC496B`
with `the annotations printed by that step are its first ten lines: the count above is the difference`.

**Two `56e6f38` rows were restated, and one `8b6cb62` pair with them.** The `build` twins at `56e6f38` finished
apart: the pull request's `46593033781` is `success` with `build and verify`, `UEFI boot under genuine OVMF` and
the guest job all green **at the head whose `windows app` was red on one xUnit case**, and the push's
`46593027342` was cancelled by the following push. The pair is the cleanest statement in this file of what the two
families measure: `build` cannot see a C# assertion, and a green `build` under a red `windows app` neither
exonerates the head nor contradicts it. `46591292512`/`46591297275` at `8b6cb62` are likewise recorded as
`cancelled` where entry 80 had filed them as unfinished. Three `5701c42` rows are filed as unfinished, with the
words the rule requires, and a docs-only head gets no `windows app|push` run because its `on.push` is path-gated —
that is the `runs_expected` rule operating, not a gap to fill with a dispatch.

**What this does not buy.** `level` stays `application-builds (E1)`, in this record and in the job's own sentence,
which says the ceiling in the same line it reports 164/164; `not_proven` stays ten entries, none of which the green
runs answer — the window still needs a person with a screen, self-contained delivery is still unexercised by any
installer or signature, and the bootstrapper-frame item is a consistency reading rather than a sampling. The 37
bundles under `docs/evidence/real-guest/` verify and 27 tests cover their decider, which is the strongest thing the
guest track can say without the §11 audit's `emulator_executed` criterion being bound to a version line. M27 is not
moved by this entry: a compiler agreeing with a parser is what M27's xUnit half needed, and the milestone's own
acceptance text is a decision for the owner, not an inference from a green check mark.

## Entry 83 — the docs head went green on the pull request, a job budget cancelled a twin, and the difference is measured in seconds: `46598537045` / `46598536828` / `46598529982` at `5701c42`

Entry 82 left three rows unfinished on purpose. They finished, and one of them finished in a way that is worth more
than the other two.

**`windows app` is green at a docs-only head, on the pull request, with no push twin.** `46598537045` reports all
five jobs success at `5701c42d1`, a head that edits nothing but this file and `record.json`. There is no push twin
because `windows app`'s `on.push` is path-gated on `app/**` and the `tools/` producers — the `runs_expected` rule
operating in the open, not a gap needing a dispatched run to fill it. The row was first filed as unfinished, with
the admitting words the rule requires, and restated here once the fifth job concluded: the same discipline entry 80
turned into a gate, exercised on the file that invented it.

**`build` disagreed with itself at that head, and the disagreement is a runner measurement rather than a verdict.**
The pull-request twin `46598536828` ran `build and verify` to green in 24m46s. The push twin `46598529982` ran the
identical steps on the identical commit and was cancelled at 30m16s — which is not a sibling push and not a
refusal, it is the job's own `timeout-minutes: 30`. Both readings are in the rows, because the difference between
"cancelled by a later push" and "cancelled by its own budget" is only visible in the timestamps, and this file has
already been fooled once by a cancellation it did not investigate: at `841b7d423` both `build` runs were cancelled
110 seconds in, in the same minute `5701c42d1` landed, which is concurrency; here the elapsed time is 30m16s
against a 30-minute ceiling, which is the ceiling.

**The fix is a budget and a gate, not a retry.** `build and verify` now carries `timeout-minutes: 40`, and the
comment above it quotes the pair that justified the change — `observed job time: 30m16s, cancelled at the budget …
24m46s, green, at that head's own pull-request twin` — so the number and the reason travel in the same file.
`WorkflowStructureTests.test_a_job_that_was_cancelled_at_its_budget_records_the_observation_and_leaves_headroom`
holds both halves: the job that has been seen to time out must carry an observation, and the budget must leave at
least five minutes over the slower duration quoted there. Mutation-checked: restoring `30` is red
(`30 < 30.27 + 5`), deleting the comment is red, and the gate is green on `40`. What it does not catch is an
understated observation — a `3m16s` in the comment leaves the arithmetic satisfied — because a gate cannot re-measure
a hosted job; that is why the same pair is filed in `record.json` with its run ids, where a reader can check the
prose against the platform.

**Three cancellations, three mechanisms, one day.** `8b6cb623b` (auto-cancel, entry 81), `841b7d423` (concurrency,
110 s), `5701c42d1` (job budget, 30m16s). The reason this entry enumerates them is that `cancelled` is the one word
in this record that can mean any of the three, and the difference decides whether a later reader should retry,
resequence, or raise a ceiling. The rule of thumb that came out of it is in the rows: read the elapsed time before
you read the mechanism, and if the elapsed time is not decisive, say the mechanism is unestablished.

**Unchanged, stated so that green runs do not silently move it:** `level` stays `application-builds (E1)`,
`not_proven` stays ten entries, the 38 real-guest bundles are a count read at a named head, PR #55 stays open, and
M27's acceptance remains the owner's decision. `make check` at this head is `Ran 1668 tests in 164.524s`, `OK (skipped=141)`, with
DOCS, CITATIONS, PRESENTATION and BRAND green.

## Entry 84 — the reader held against the writer: three field offsets, a second budget measurement, and a head the platform declined to run: `46604036256` / `46604028778` / `46604036150` at `768ec8895`, blocked at `ace9b2952`

**What was read this time.** The two `build` runs §109 left `in_progress` both concluded, and the readings are the
entry's first fact: `build|pull_request` `46604036256` is `completed success` with `build and verify` green in
**24m48s** (08:07:02 → 08:31:50), `UEFI boot under genuine OVMF` green in 14m11s, the guest integration job green in
1m59s and the filing job `skipped` on that trigger; `build|push` `46604028778` is `completed success` with the same
job taking **31m51s** (08:06:59 → 08:38:50) — 7m05s slower on identical steps and an identical commit, and 8m09s
inside the 40-minute budget that §109 raised. `windows app|pull_request` `46604036150` is green on all five jobs,
its test job printing `subsystem app-windows, status passed (164 of 164 tests passed (0 skipped)), milestones M23,
tests 164/164 passed, 0 failed, ceiling: application-builds (E1); no guest of any kind ran here`, and the packaging
job printing `launch record: verified` with `process created=True pid=1708 exit=0 timedOut=False`. This head changed
no code the C# build sees, so 164 is the correct number to still be printing. What that run's own version line
teaches is not nothing: the package stamped `1.0.0+03f28ed3ad8f1b64504e0a0f79816274f160bc13`, and
`git cat-file -t 03f28ed3a…` fails in this clone — a `pull_request` run checks out GitHub's synthesized merge ref,
so a `+<sha>` suffix on a PR-built package names the merge commit, and only a push run stamps the head. Reconciling
a build against a commit by reading its informational version therefore works on one trigger and misleads on the
other; the run id and the head sha recorded beside it are the citation, not the version string.

**The finding the campaign was actually for.** Asked what the *image* says rather than what the reader says,
`build/pc5.iso` — 1601536 bytes, 782 sectors, catalog at LBA 23 — puts the validation entry's checksum at 28-29 and
its `55 AA` key at 30-31, with `01 00 00 00 "PC5 Boot Catalog" … 23 83 55 aa` and 16 little-endian words summing to
zero; its initial entry sits at +32 with the load LBA at +8 (24) and the boot device address at +12 left zero, and
the UEFI section is announced by `91 ef 01 00`. `Iso9660ElToritoProbe` agreed with none of that: it required bytes
1-29 to be zero (the range that contains the checksum), demanded an `AA 55 55 AA` signature in the boot entry's
selection-criteria field, read the load address from the device address — reporting a boot image at byte 0 while
still returning `VerifiedStructure` — numbered the media types one row off, and refused `0x91` as a malformed entry.
Three of those were verified against `tools/mkiso.py`'s writer and against `tools/iso_manifest.py`, the repository's
other El Torito reader, which never imports the writer and already had all of it right.

**Why the 39 green hosted cases were not evidence.** The xUnit fixture had been written from the parser: it put its
checksum at `ci+30..31`, its LBA at `e+12`, and left the manufacturer range empty. A fixture derived from the code it
tests cannot disagree with that code, so the reader's bug and the fixture's bug cancelled and both hosts printed
164/164. The fix therefore moves the fixture to the format's layout *and* adds four gates that read the writer
instead: they build an ISO with `mkiso.IsoBuilder` inside the test, execute the reader's published offsets against
those real bytes, pin the retired refusals as properties of the bytes, and hold the media table to `iso_manifest`.
The hosted assembly is 43 methods / 65 cases in that file now, and the prediction filed here is **`170 of 170 (0
skipped)`** on the next head — restated, not re-typed, if the platform prints anything else.

**The budget rule, tightened by the same argument.** `WorkflowStructureTests` read the observation from the single
line carrying `observed job time:`; it now reads the whole comment block, so a duration quoted on a later line
constrains the budget too, and it refuses an observation reduced to one reading. Mutation-proven: 36 red, 37 green,
40 green, `45m9s` added on a later line red at 40, one lone duration red. `tools/mkiso.py --help` and
`Makefile:444` were read to reproduce the artifact exactly as CI writes it; nothing in `tools/` was modified.

**Reconciliation, against the tree.** `docs/evidence/real-guest/` is 39 bundle directories and all 39 verify (40 and 40 at the head this entry is filed on: the bot's own commit landed mid-campaign)
(`§109`'s 38 stands for the head it names); `git ls-files app/` is 49 with `app/src/PC5.App/` at 9 files; the suite
is `Ran 1672 tests in 159.380s` → `OK (skipped=141)` with DOCS, CITATIONS, PRESENTATION and BRAND green (the +4
being the audit's gates, quoted from the `==> suite` leg). The PR head moved mid-campaign to the bot's own
`ace9b2952`, whose two runs are `completed action_required` with **zero jobs** — the platform declined to run them,
as it did for `49f809831` — and `statusCheckRollup` at that head is `[]`. `git diff --name-only 768ec889 ace9b2952`
is 23 files, all under `docs/evidence/real-guest/768ec8895/`, so the head adds an evidence bundle and no source; the
local branch was fast-forwarded onto it, `recovery/pr55-head-ace9b29` was created before the merge, and the last
*hosted-verified* source head remains `768ec8895`.

**What this entry does not claim.** No promotion: `level` stays `application-builds (E1)`, `not_proven` stays at
ten, M27 is not moved, PR #55 is not merged, and no gate ran a guest. The parser changes are unverified by any
compiler until the hosted run reads them — this host has no .NET SDK, and the four gates are arithmetic over bytes,
not compilation. Recorded deliberately for next cycle: `tools/iso_manifest.py` reports `"final": head == 0x90`, the
inverse of the format's rule and the same byte this audit just fixed elsewhere; it is left alone here because that
field is part of a shipped tool's output and its filed manifests.
**Restated once the run existed.** The hosted answer at `7c22e0d7e` was `Failed: 1, Passed: 169, Total: 170` on both
hosts — the count predicted, the verdict not — and the single red was
`AMaximumLoadAddressIsOutOfBoundsAndNotWrappedAround`, which had been writing its maximum load address into entry
byte 12, the boot device address, because that is where the reader used to look. The case was therefore testing an
overflow in a field nobody read, green for a campaign, and the audit's fix is what surfaced it: the fixture was not
the only thing written from the parser. It aims at `BootEntryLbaOffset` now. Both `windows app` jobs that could
pass did pass (`Application structure gates`, `which app milestones this touches`), the assembly compiled on Linux
and Windows, and the guest job failed only because there was no `PC5.exe` to start — its own annotation says the
question is unanswered rather than passed. Runs `46612264772` (push) and `46612275209` (pull request) are filed
above as `failure`; the head that carries the retargeted case is recorded when it concludes.

## Entry 85 — the head that shipped unrunnable C# fixed it without a compiler, and the record names the risk it cannot see

**What was read this time.** All four runs at `d91ab2dee` concluded, which is the first time in this file that a head's
`build` and `windows app` rows are all green on both triggers — measured before this cycle's own push, since this cycle
is the thing that cancels its predecessor. `46614405144` and `46614416756` print `170 of 170 tests passed (0 skipped)`,
the retarget §110 filed arriving as a green case rather than a red one, and the two `7c22e0d7e` build twins that those
rows left as `in_progress` came back `completed cancelled` — caused here, by the push of `d91ab2d`, and restated as a
cancelled run with an actor rather than kept as an open question.

**The failure this cycle was about, and it is a self-portrait.** `d33fff4` added `app/src/PC5.Core/Firmware/PupContainer.cs`
and `app/tests/PC5.Core.Tests/PupContainerTests.cs`. No C# compiler exists in this sandbox — `dotnet`, `mono`, `csc` all
absent, checked before writing a line — so those two files were written blind and shipped blind, and the honest state of
them is *unverified*, which the new docs say in as many words instead of leaving it to be inferred. The first thing done
afterwards was to ask the one tool in this repository built for exactly that, and it had nothing to say:
`tools/app_evidence.py --name-failures <run>` reads the run's **annotations**, and its own help text says so
("re-query the run's annotations"); a green run writes none, and the only shape it parses is the one its test
asserts. The tool was correct and the input was empty. What was *not* available is a compiler, so the claim that
the new C# is sound cannot be made from this host at all, and nothing below makes it.

**The ceiling, now filed on the instrument.** `app_evidence.py`'s header described what the file derives — a TRX,
never a wish — and said nothing about what `--name-failures` cannot see, so that sentence is now in the header,
alongside the sibling tool's standing note beside its own format claim (`tools/real_guest_evidence.py:152`:
the parse depends on the workflow still emitting the shape, whose assertion lives elsewhere in the tree).
A finding that belongs to an instrument is filed on the instrument, not only in an entry about it.

**What was done instead of waiting for a red run.** Three static checks were built that a hosted run cannot fake, and
each was broken on purpose to watch it fail: a brace/paren/bracket balance over both new files, computed *excluding*
string and verbatim literals because the fixture's XML doc comments contain unbalanced delimiters and the first version
of the check counted those (it reported `{` = 7 against `}` = 6 on a file that compiles); a generated-file agreement test
that re-runs `tools/pup_fixture.py` and byte-compares its output with both committed fixtures, so a hand-edit to the
C# expectations turns the **Python** suite red on any host — which is the only compiler-free defence available, and is
what `make pup-fixture-check` is for; and a verdict-map bijection, since the generator refuses to emit a verdict it has
no enum name for and a test refuses an enum member no generated case reaches. The C# reader is additionally pinned to
the Python reader on the two numbers that make them the same instrument: a shared read window `1 << 16`
(`ProbeWindowBytes`, compared numerically across the two source files) and the rule that the window is never sized from
the file being inspected.

**The gates this cycle added, with their case counts read from the file.** The table is the record's own rule: a
`gates_added` entry in `record.json` that the prose does not name is a gate nobody can find, and a prose count that
the file does not hold is a number from memory.

| Gate | Cases | Host | Verdict |
|---|---|---|---|
| `tests/test_pc5_app_structure.py::PupContainerGateTests` | 17 | `python3`, no .NET | the earlier mutation proof still covers the probe wiring; the current patch adds a source-only UInt32-count/UInt64-size guard tied to synthetic fixtures. This does not compile C# or establish exact-SHA Windows CI |
| `tests/test_pc5_app_structure.py::CompatibilityReadinessGateTests` | 7 | `python3`, no .NET | passed; four went red against a doctored matrix (a raised ceiling, an invented evidence path, a `derived` boot flag, a dropped next-dependency) and all seven returned from the pre-mutation copy |
| `tests/test_pup_format.py::CrossLanguageAgreement` | 6 | `python3`, no .NET |
| `tests/test_pup_format.py::CeilingTests` | 6 | `python3`, no .NET | passed; four mutations (the wrapper, a map row, the `try`, the C# branch) each turned at least one of the five red, against a control leg that mutated nothing and stayed green passed; re-renders both committed fixtures and byte-compares them, and it is the gate that failed for real at 136 KiB against the app tree's per-file size limit |

**What this cycle refuses to state.** `tests/fixtures/` and the generated C# fixture record no version and no size for
any retail package — the 1,423,697,408 figure lives in `docs/evidence/2026-12-01-pup-identity/record.json` as the
*pointer's declaration*, and a test asserts the fixture never grows a blob anywhere near it. No firmware version appears
in `pup_format.py`, `pup_identity.py`, `PupContainer.cs` or any of their tests, and `firmware_version_verified` is
`null` with a stated reason, because the only version string in this corpus is attached to a package publicly measured
at 1,418,890,240 bytes, which is not our declared size. The `level` of this record is unchanged at
`application-builds (E1)`; 170/170 on Windows means the C# compiles and passes its own tests, and `PupContainerTests`
cases passing there is the *first* evidence that the container reader works at runtime, not evidence that any firmware
was read. PR #55 stays open and unmerged.

## Entry 86 — the platform read the C# and found a warning, not a layout: `46621491647` / `46621499854` at `d33fff428`

**What the run said.** `windows app` on both triggers: `Build PC5.exe` **success**,
`PC5.Core builds and tests cross-platform` and `Test the core on Windows` **failure**, tally
`Failed! Failed: 1, Passed: 199, Skipped: 0, Total: 200`, and one named red on both hosts —
`Pc5.Core.Tests.PupContainerTests.EveryVerdictCarriesACeilingInItsOwnText: Assert.Contains() Failure: Sub-string
not found`. The guest job's failure is the refusal step working as designed: `the packaging job reported 'failure',
so there is no PC5.exe to start: the guest question this job exists to answer is unanswered, and an unanswered
question is not a pass`. Meanwhile `build` was **green** on both triggers at the same head (24m36s push,
27m46s pull request, OVMF 14m01s / 13m53s) and the push leg filed `docs/evidence/real-guest/d33fff428/`, taking the
sibling `docs/evidence/real-guest/` to 42 bundles. A split pair, both halves filed, neither one edited to agree with the other.

**Why the red was the most on-topic bug available.** `Absent` happens two ways in the app — nothing at the path,
and something at the path that would not open — and only the second overrode the report's default `NotProven`.
A user pointing PC5 at a directory, or at nothing, which is CI's ordinary configuration before a package is
configured, was told that a *container* had been examined and was merely untrustworthy about versions.
The default sentence is not neutral about a file nobody opened: it asserts an examination. This record's whole
subject is a claim that outgrew its instrument, and the outgrowth happened in the caution line rather than in the
parser.

**What changed, and where the guarantee now lives.** The three sentences are data in both languages
(`CEILING` in `tools/pup_format.py`, `Ceiling…` constants in `PupContainer.cs`), applied by a wrapper that raises
on an unmapped verdict, and printed by the CLI. The analyst stopped raising `IsADirectoryError` where its C# twin
answered `absent`. Two gates hold it: `CeilingTests` (5 cases, in the suite every host runs) and
`test_the_ceiling_sentences_are_one_string_in_two_grammars`, which parses both grammars and compares the values —
`ast.literal_eval` on the Python side, one regex on the C# side. Four mutations, four catches; and the gate's
companion assertion had to be strengthened once, because its first draft counted `NotProven = Ceiling` and stayed
green through the exact regression it named — the pointer branch's ceiling is also a `Ceiling…` constant.

**The harness's own error, recorded because it was not caught by anything.** The mutation script cleared bytecode
tree-wide and deleted a `.pyc` this repository deliberately tracks as evidence
(`evidence/usb-descriptor-remediation-v2/__pycache__/`). Restored from the index in the same session; harnesses in
this project now clear named directories. No gate reads `git status`, so the sweep was invisible to the suite that
was, at that moment, reporting OK.

## Entry 87 — the fix that did not compile, and the evidence leg it took with it: `46672254609` / `46672273783` / `46672302152` / `46672912775`

**What was read.** Six runs at three heads, all mine, all inside seven minutes: `windows app` **failure** at
`68517aaf4` on both triggers, `windows app` **failure** at `ddfb01efd` on the pull request, `build` **cancelled** at
`68517aaf4` on both triggers and at `cfd229f67` on the pull request (each superseded by the next push — one more
pair in a record that now holds 28 rows ending `cancelled` across 20 distinct heads), `build` at `cfd229f67` **failure** in the guest leg with the
rest cancelled, and three runs still `in_progress` or `action_required` when this was read — including the bot's own
`46284ed9a` and `56053f7ab`, which the platform declined to run, as it has declined evidence-only heads since
`ace9b2952`.

**The error, in one line.** `CS0103: The name 'CeilingContainer' does not exist in the current context`. Entry 86's
fix declared the three sentences as `public const string` fields on `PupContainer` and pointed `PupContainerReport`'s
default initializer at one of them **unqualified** — and `PupContainerReport` is a separate, earlier class in the same
file, so the name is simply not in scope. Local consequence: none whatsoever; the Python suite was green and the
brace-balance gate was green and the fixture agreement was green. Hosted consequence: nothing built.

**The part that makes this a launch-record entry rather than a C# anecdote.** The `build` workflow's
`Real emulator guest integration` job installs the .NET SDK because the *guest* is driven by a .NET backend built
from this same tree. That job therefore failed too, with `the backend wrote no serial file at all` on both boots, and
the decider printed `E2 not earned; 6 of 11 criteria unmet`. `docs/evidence/real-guest/` grew two bundles with
`e2_earned: false` — the first such pair in 44 — and the ceiling sentence the pipeline prints on that path fired
exactly as designed: `the ceiling stays application-builds (E1) until every line says met`. The lesson generalises
past this bug: `PC5.Core` is not only the app, it is on the boot path, so a compile error there is an evidence event,
and any future cycle that "only touches the C#" should expect to explain a guest job it did not mean to touch.

**What is asserted now, and how.** The declaration is qualified, the reason for the qualification is a `<remarks>`
block on the line itself, and `PupContainerGateTests` (9 cases) parses that line and asserts the prefix is present —
mutation-proved here in milliseconds, which is the whole argument for moving this check local. The gate was
strengthened once during this entry: its first draft was an `assertIn` that printed the entire 627-line source on
failure, and it is now a regex plus an equality on the captured group.


## Entry 88 — the head that answered, and the two things an answer does not buy

**Read at `6224b5569` and `f2113ad39`, on 2026-12-01, from runs nobody had read yet.** The previous entry
ended with a one-line qualification pushed and a promise: *this is the head that should answer*. It did, and
the answer is filed above as six rows rather than as a sentence, because the only version of this that is
worth anything is the version where each number names the run it came from.

**The pipeline, in the tree's own words.** `docs/evidence/real-guest/6224b5569/bundle.json` reads
`criteria_met: 11`, `criteria_total: 11`, `e2_earned: true`, `unmet: []`. That file was read from the working
tree at `f2113ad`, not from this session's memory of the run that wrote it. The five legs of the `windows
app` workflow are `success`, and the compile leg that had been red — the one that printed `CS0103: The name
'CeilingContainer' does not exist in the current context` four times — is green, with the hosted xUnit line
reading `200 of 200 tests passed (0 skipped)` where the broken head had reported `Failed: 1, Passed: 199`.

**Why a typo is an evidence event, again.** The qualification fixed the build; the build is what produces
the serial file; the serial file is what the eleven criteria are read out of. That chain is why
`cfd229f67` and `ddfb01efd` are filed as `5 of 11` rather than as skipped, and why those two bundles are
still in the directory untouched: an infrastructure failure is a finding about the infrastructure, and the
honest record of a broken measurement is the measurement plus the reason. `docs/evidence/real-guest/` now
holds 45 bundles, 43 with `e2_earned: true`. The level still reads `application-builds (E1)`, and it will
keep reading that way until the owner promotes it, in the same sentence as that count, because 43 green
bundles say the pipeline is alive and say nothing at all about PlayStation 5 system software.

**What Campaign 30 added to the readers.** The ten states the campaign asked to be distinguished were two
short: `unreadable` had been folded into `absent`, and the integrity questions had no vocabulary at all. So
`tools/pup_format.py` now reports `unreadable` for a path that exists and will not open — with its own
ceiling sentence, `anything: the path exists and PC5 was refused when it tried to open it, so no byte was
examined` — and `PupContainer.Probe` does the same, via a `Directory.Exists` check that exists precisely
because `File.Exists` says *no* to a folder while `os.path.exists` says *yes*: two readers, one path, two
different findings was the drift, and the split is now in both grammars with a shared sentence. Integrity is
its own record on both sides, with five states — `not_requested`, `not_computed`, `not_a_payload`, `match`,
`mismatch` — and the pointer case is the one that had to be built: a Git LFS pointer's bytes hash to
something nobody asked about, its declared object id names bytes that are not here, and when the two strings
agree the report says so as an agreement between strings, with its own ceiling, because `integrity:
verified` is three words away from the sentence this whole subsystem exists to prevent.

**The ceiling is a parameter, so that the refusal can be tested.** `MAX_HASH_BYTES` in Python and
`MaxHashBytes` in C# are both `1 << 26`, and both readers take the bound as an argument, which is what lets
`tools/pup_fixture.py` drive a case *through* the refusal: the generated table now has 22 cases carrying
`expected_oid_sha256`, `computed_sha256`, `hash_ceiling_bytes` and `integrity_state`, one of them
`digest_mismatch_2013` (a valid container whose expectation is deliberately another file's digest) and one
of them `ok_2026` inspected with a 1 KiB ceiling so `not_computed` is cross-checked rather than asserted by
one reader about itself. Coverage moved the same way: a `header-readable` verdict now ships a `coverage`
block that says how many entries the 64 KiB window actually reached and how many bytes sat past it, because
"the table is legible" and "the payload has been seen" are different claims, and a report that cannot tell
them apart is how a bounded read becomes a verified package in someone's summary.

**The gates, and what they were mutated with.** 1727 tests became 1751 locally, and three of the new
clauses exist because the split could have been made silently: `PupContainerGateTests` compares eight
ceiling sentences byte for byte across the two files, refuses a `filesystemOnly` exemption that no xUnit
case proves, and pins both readers to one hash ceiling numerically; `CrossLanguageAgreement` demands the C#
`PupIntegrityState` enum and the Python state set stay one-to-one *and* that each name derive from its own
`snake_case` spelling; `CoverageTests` refuses a `covered_by_read_window` that a 64 KiB window cannot have
reached. Each was proven red by its own mutation: reverting the directory branch's ceiling, changing one
word of a sentence, `1L << 25`, dropping `Unreadable` from the C# exemption list, `totals`, a GPU row that
claims to know the kernel's requirements, a deleted chain step, a renamed evidence file.

**Phases Four to Seven, as data.** `docs/architecture/PS5_BOOT_DEPENDENCIES.{json,md}` is the dependency map
the campaign asked for: 12 rows over the 11 numbered steps of `docs/playstation/BOOT_FEASIBILITY.md`, each
with all eight attributes — publicly established, implemented in PC5, missing, needs hardware, needs
proprietary, lawfully reproducible, synthetically testable, needs real hardware — and the four rows the
campaign named (CPU, memory, GPU, storage) carrying a capability block of `observed_here`,
`required_by_the_genuine_system`, `gap` and `forbidden_inference`. The file has no total and cannot be given
one: `test_the_document_refuses_to_become_a_score` walks every key at every depth against a ban list.
`python3 tools/boot_dependencies.py --check` is run by the suite, so the Markdown cannot be edited into a
lie without the generator disagreeing, and every evidence path is checked for existence, so a citation cannot
rot quietly.


| Gate | Cases | Host | Verdict |
|---|---|---|---|
| `tests/test_pc5_app_structure.py::PupContainerGateTests` | 16 | `python3`, no .NET | passed; two new clauses, one for the ceiling pair a filesystem verdict needs and one for the hash bound both readers must share |
| `tests/test_pc5_app_structure.py::BootDependencyMapTests` | 10 | `python3`, no .NET | passed; eight clauses over the generated map, and `python3 tools/boot_dependencies.py --check` is run inside it |
| `tests/test_pup_format.py::IntegrityTests` | 9 | `python3`, no .NET | passed; the five integrity states, the pointer that may not borrow a payload's digest, and the refusal that names its own bound |
| `tests/test_pup_format.py::CoverageTests` | 2 | `python3`, no .NET | passed; what the 64 KiB window reached, as arithmetic rather than as a claim |
| `tests/test_pup_format.py::CeilingTests` | 6 | `python3`, no .NET | passed; a refused path may report no size and no verdict about bytes, and the two not-read sentences must differ |
| `tests/test_pup_format.py::CrossLanguageAgreement` | 6 | `python3`, no .NET | passed; `PupIntegrityState` and the Python state set are one-to-one and each name is its own `snake_case` in PascalCase |

**What this entry does not establish.** That the two new C# cases pass: they are at an unpushed head, and
the only hosted truth about them will belong to a later run — the rows above are careful to say so about
`46675217810`. That the payload is any more legible than it was: `PS5UPDATE.PUP` is the same 135-byte
pointer, `git ls-files -s` still says `100644 f76e9560…`, `pup_format` still answers `pointer-only`, and the
1,423,697,408 bytes it declares remain unread, unnamed as to version, and unreachable from this sandbox.
And above all, that a generic Linux guest under QEMU with an 11-of-11 verdict is anything like the objective:
it is PC5's pipeline working, which is the precondition for ever measuring the real thing and not a step
inside it.


## Entry 89 — a head that compiled, a test that forgot its own directory, and two workflows that disagree on purpose

**Read at `f10231783`, `3d12e9e4b` and `53009ce99`, on 2026-12-01.** Six more runs are filed above: the
`windows app` pair at `f10231783`, both **failure**; the `build` push at the same head, **`in_progress`** with
two of four jobs concluded; its PR twin, also **`in_progress`**; and the pair at the bot's
`3d12e9e4b`, both **`completed action_required`** with zero jobs. `53009ce99`, the head that fixes the defect,
was `in_progress`/`queued`/`pending` across its four runs when this entry was committed, so it is named here
and not counted: nothing in this record calls a `queued` run an answer.

**What the red was.** Not a compile error this time. `PC5.Core` built, the structure gates passed, and the
hosted xUnit tally read `Failed: 1, Passed: 204, Skipped: 0, Total: 205` on both the Windows and the
cross-platform leg. The single failure was one of the five cases Campaign 30 had just written:
`APointerCanMatchADigestWithoutVerifyingAnything` did `File.WriteAllText` into its per-test scratch directory
without first creating that directory, and the platform returned
`System.IO.DirectoryNotFoundException : Could not find a part of the path '…\pc5-pup-05501fdab1214a0d9fedba7f7789f617\pointer.PUP'`.
The remedy did not add the missing call to that case; it moved directory creation into the test class's field
initialiser, so no case can depend on a sibling call again and the seven existing `CreateDirectory` calls are
harmless rather than load-bearing.

**The part that changes how this record should be read.** The same head that is red in `windows app` is green
in `build`: `Real emulator guest integration` ended `success` in 15:49:42 → 15:51:23, the filing job wrote
`docs/evidence/real-guest/f10231783/bundle.json`, and that bundle reads `criteria_met: 11`,
`criteria_total: 11`, `e2_earned: true`, `unmet: []`. That is not a contradiction and not a loophole. The
`build` workflow's guest leg *builds* `PC5.Core` to obtain a backend and does not run the test project; the
`windows app` workflow does, and its own guest leg then correctly refused to answer —
`the packaging job reported 'failure', so there is no PC5.exe to start: the guest question this job exists to
answer is unanswered, and an unanswered question is not a pass`. So §113's rule, which this campaign stated too
broadly in `docs/TEST_RESULTS.md` §114 and corrected there once the bundle had arrived, is: **a compile error
in `PC5.Core` is an evidence event on both workflows; a test failure in `PC5.Core.Tests` is an evidence event
only where the tests run.** The distinction is worth having in writing because it decides which future red
owes this record an explanation for a missing bundle.

**Counts, as the tree gives them.** `docs/evidence/real-guest/` is 46 bundles, 44 with `e2_earned: true`; the
two without are still `cfd229f67` and `ddfb01efd`, the `CS0103` heads, and the new green bundle is not counted
as progress towards the objective in any sense — it is one more head at which PC5.exe started a real generic
guest, held it, read its serial file, classified its shutdown and left no orphan. Locally the suite is
`Ran 1751 tests … OK (skipped=141)`, `DOCS OK: 108 Markdown files, 50 make targets`, `CITATIONS OK: 263`,
PRESENTATION and BRAND green.

**Ceiling, stated with the count that tempts.** `level` in this record and in
`docs/architecture/roadmap.json` remains `application-builds (E1)`: 44 green bundles and a 205-case hosted
xUnit suite measure PC5's own pipeline, and the objective — the genuine original PlayStation 5 operating
system running inside `PC5.exe` on Windows 11 — is unmeasured by every one of them. Promotion of the level is
the owner's decision, not a run's.


## Entry 90 — 205 of 205, and the head that earned no bundle for a reason that is not a defect

**Read at `53009ce99`, on 2026-12-01.** Four rows above, two green and two cancelled, all four from one
head and one five-minute interval. The `windows app` pair at `53009ce99` — the commit that moved the scratch
directory into `PupContainerTests`'s field initialiser — is `completed success` on both triggers, and the
hosted Core leg prints `evidence record: subsystem app-windows, status passed (205 of 205 tests passed (0
skipped))`. The tally's shape is the whole story of the last three heads: 200/200 at `6224b5569` (the fix to
`CeilingContainer`, no new C# cases), 204 of 205 at `f10231783` (Campaign 30's five new cases, one of them
broken by its own setup), 205 of 205 here. On the same head the guest leg went green end to end:
`emulator: pid=6976 exit=0 timed_out=False serial-frames=308 verdict-line=… pc5.guestboot.result ok`, with
the two control boots still printing their refusals and the packaged binary hashed as
`PC5.exe sha256 (full): 2D7737FD9ADA39A06C26B001EDFFC514357BCBD789D3CE350B4F4762DF1DF1EB`.

**Why there is no forty-seventh bundle.** This head's `build` pair — `46685180309` push and `46685198667` PR
— is `completed cancelled` at 16:01:12 and 16:01:19, superseded by `3983a5b40`, which was pushed while both
were still queued. The job that *files* the eleven-criterion bundle lives in the `build` workflow, so a green
`windows app` guest leg, on its own, cannot produce one. That is worth writing down in those words because it
makes a property of the pipeline explicit that the record's shape otherwise hides: **the count of earned
bundles is not a count of heads whose guest legs passed.** 44 earned bundles and 46 filed are the numbers this
head leaves behind; a head can boot a guest successfully and still be absent from that directory, and a reader
who treats the two counts as interchangeable will conclude that a run was lost or that a result was suppressed
when in fact a cancellation was.

**What the cancellations are, and are not.** Both are the platform's own word `cancelled`, filed as its
conclusion and not as a `skipped` (nothing here chose them) and not as a failure (nothing measured anything).
They join the series Entry 87 described by method rather than by an aggregate, and this entry deliberately
adds no fresh count of them: the number quoted there and the number a reader would compute now come from
different needles over a growing file, and a discrepancy of that kind is better named than quietly
reconciled by editing an older entry — which this record does not do.

**Ceiling, again in the same sentence as the success.** `level` stays `application-builds (E1)` in
`record.json`, in `docs/architecture/roadmap.json` and in every document that mirrors it. 205 of 205 hosted
xUnit cases, a 308-frame serial log, and an `pc5.guestboot.result ok` line measure PC5.exe, its guest
pipeline, and a generic Linux guest. None of them measures the objective — the genuine original PlayStation 5
operating system running inside `PC5.exe` on Windows 11 — which remains unmeasured, and the two files that
classify why (`docs/architecture/PS5_BOOT_DEPENDENCIES.{json,md}`) still carry rows whose honest answer is
that the input is not public, not lawfully obtainable, or both.
**Addendum, ten minutes later, because the count moved under the entry that quoted it.** The filing bot's
`9f29bd9ad` landed while this entry was being written, carrying the bundle for `3983a5b40`: that head's
`build` push run `46686031071` is `in_progress` with `Real emulator guest integration` **success**,
`File the guest evidence bundle in the repository` **success**, and `build and verify` and
`UEFI boot under genuine OVMF` still without a conclusion, while `windows app` is `completed success` on the
pull request. So `docs/evidence/real-guest/` is 47 bundles, 45 with `e2_earned: true`, and the two unearned
records are still only `cfd229f67` and `ddfb01efd`. Two things follow, and neither is a promotion: the
eleven-criterion pipeline is green at the head Campaign 30 leaves this record at, and the two legs still
running are named as running rather than counted as passed.


## Entry 91 — the runs Campaign 30 left unread, and the wiring gap that reading exposed

**Read at `e1a09aa50`, on 2026-12-01, thirteen runs at once.** Campaign 30 closed with its own last two heads
still unfiled, so Phase Zero of this campaign did nothing but read: `3983a5b40`, `9f29bd9ad`, `2417581c2`,
`6bfbcb218` and `e1a09aa50`, every run each of them produced, job by job, with annotations pulled per job id
because a hosted job's `.stats` reports `0/0/0/0` even on a leg that printed a test count. Four of the
thirteen were `cancelled`, four were `action_required` with zero jobs, and five concluded. The one that matters
is the push `build` run `46688499010` at `6bfbcb218`: `Ran 1773 tests in 456.711s`, `OK (skipped=13)`, guest
integration green, `UEFI boot under genuine OVMF` green, and the filing job writing `e1a09aa50` — the 48th
bundle, **11 of 11 criteria met, `e2_earned: true`**, with eight files in `boot-1` including both serial logs
and the wrong-image control's.

**The addendum Entry 90 owed, paid.** That entry quoted `46686031071` as `in_progress`. It finished
`completed cancelled` at 16:13:10: the guest job (142780350345, 16:10:59) and the filing job (142787434421,
16:11:15) both got through, and `build and verify` (142780349632) and `UEFI boot` (142780350384) were killed
at 16:13:08 by the push that followed. The bundle at that head exists; its compile verdict does not. Entry 90
is left as it was written, because a record that quietly edits its own past is a record that cannot be
audited, and this paragraph is where the correction lives.

**One pair that disagrees without either leg being wrong.** At `6bfbcb218` the `pull_request` and `push`
`build` runs reached the same `Ran 1773 tests`, `OK (skipped=13)` — 770.803 s against 456.711 s — but their
filing jobs differ: the push event's **success**, the pull request's **skipped**. One bundle per head is the
design; a reader who counts jobs and a reader who counts bundles get different numbers here, and both are
right about what they counted.

**What this campaign actually changed in the code.** Campaign 30 shipped `PupContainer.VerifyIntegrity` with
five named states, thirty-four hosted xUnit cases and no caller outside a test — the review caught it, and the
fix is not another API. `WindowsHostProbe` now composes a third finding, `ps5-container-integrity`, from
`PupContainer.Probe` and `PupContainer.VerifyIntegrity(path, FirmwareExpectedSha256, container)`: the same
probe result the structure row prints is the one the integrity call is handed, so the two rows cannot disagree
about whether the file was opened; the finding's `NotProven` is `integrity.Ceiling`, the record's own sentence,
never a caveat the report invented; and `NotRequested`, `NotComputed` and `NotAPayload` each print `unknown`
under a sentence of their own, because "nobody asked", "this build declined to hash it" and "these bytes are a
pointer" are three different things a reader can act on. The expectation arrives through
`Pc5Settings.FirmwareExpectedSha256`, absent by default, and a malformed one is refused by `Problems()` —
`Save()` will not write a settings file past it, so a truncated digest cannot arrive as a `mismatch`. The
shipped `PC5.exe --diagnostics` path now carries `integrity-finding-is-wired-and-bounded`, which is the only
hosted proof the wiring is the application's and not a test's.

**The El Torito audit, and the harness that lied first.** Phase Five re-opened the classification §110 filed as
"confirmed, deliberately unfixed": `tools/iso_manifest.py` labelled a boot-catalog section header
`"final": head == 0x90`, the inverse of the format's `0x90` = another header follows / `0x91` = this is the
last. It was checked against three sources that are not the reader under test — the writer `tools/mkiso.py`
emits `0x91` for its single UEFI section, `tests/test_uefi.py:327` asserts that byte out of the raw sector,
and `Iso9660ElTorito.cs` names both constants — and all three agree with the fixed reader, so **nothing was
reclassified and no filed manifest was re-derived**, which is what an audit of a fix has to be allowed to
conclude. What was added is the coverage the built image cannot show: a trailing `0x90` is now filed as
`final: False` with the entry list unchanged (a reader that *repaired* the indicator would produce a manifest
describing an image nobody built); a BIOS-only catalog carries no `final` key at all; and the catalog's
32-byte slots are walked as raw bytes accepting only `0x00`, `0x44`, `0x88`, `0x90`, `0x91` without ever
calling `boot_catalog()`. Two of the three mutants of that pair looked like survivors — inverted indicator,
writer emitting `0x90` — until the suite was re-run with `python3 -B`: `python3 -m unittest` reuses a cached
`.pyc` whose source mtime matches to the whole second, so a mutant written and tested inside one second is not
the code under test. With the cache out of the way the two turned five cases red across two files. The rule
now sits in `docs/engineering/PUP_INSPECTION_PIPELINE.md` step 5, beside the restore-from-`/tmp` rule.

**What the new gates read.**

| gate | cases | what it holds |
| --- | --- | --- |
| `tests/test_pc5_app_structure.py::PupContainerGateTests` | 16 | the three-argument call, the ordering that prints structure before integrity, `NotProven = integrity.Ceiling`, and one meaning arm per `PupIntegrityState` parsed from the enum declaration — so a sixth state cannot be printed by accident |
| `tests/test_pc5_app_structure.py::HostCpuSurfaceGateTests` | 6 | the CPU surface's one ceiling constant, the two rows' opposite `Supported` values and the boot map's prose and citations — the half that keeps a measurement and the sentence describing it from drifting apart |
| `tests/test_pup_format.py::WiringCoverageTests` | 3 | that `expect_oid` is keyword-only with no default, that the app's expectation chain is present as source, and that the repository's own `PS5UPDATE.PUP` inspected against its own declared digest still reports `not_a_payload` with no `computed_sha256` key at all |
| `app/tests/PC5.Core.Tests/PupContainerTests.cs` | +1 | `TheSequenceTheApplicationRunsKeepsTheFourConfigurationsApart`: four settings configurations, four distinct states, four distinct ceilings, none of them the container caveat |
| `app/tests/PC5.Core.Tests/SettingsAndLogTests.cs` | +1 | round-trip of `firmwareExpectedSha256`, and seven malformed spellings refused at the boundary without a file being written |
| `tests/test_iso_manifest.py::ManifestContentTest` | 16 | the three catalog cases above, mutation-proved with `python3 -B`, and the reason a false survivor is cheaper than a false pass: this failure mode cannot make a weak test look strong, only a strong one look weak |
| `tests/test_pc5_app_structure.py::GuestEvidenceTests` | 17 | 10 gates, counted from the file rather than remembered, and the count is the same invariant that caught this record's own bookkeeping three times before. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_real_guest_evidence.py::RealGuestEvidenceTests` | 59 | the gate that makes the CI job's verdict checkable on a host that cannot host the experiment: per-boot kernel version, kind and nonce attribution; exact marker.expected_line/prefix and application-reader record-shape parity; positive integer artifact sizes; hashed artifact paths matched to QEMU's paths; exact tagged event shape, PID and order; corroborated host identity; malformed-record refusals; an explicit post-stop pgrep exit-status capture per boot, and the backend's reported ID reconciled against its compile-time factory ID and concrete implementation type (with mismatches refused). These are fixture-backed checks, not a QEMU run. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_guest_image.py::GuestImageTests` | 23 | the builder's refusals, including rejecting a nonce outside the sixteen-hex-character format the backend binds to a launch, pinned after the first hosted run showed that a refusal and a crash read the same from outside. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_ci_annotations.py::WiringTests` | 18 | the job graph and the annotation channels a reviewer can actually read, plus two width/order rules that runs `46416934222` and `46459142100` were the evidence for: a consumer of `app-hashes.txt` may compare no more digits than the producer records and must name `app-windows-evidence.json` as the source of the whole digest; and no step may read a `steps.<id>.` context that no *earlier* step of the same job wrote, because an unresolved expression is not a workflow error -- its text reaches the shell, where it stops the script from parsing. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_pc5_app_structure.py::SystemImageIntakeGateTests` | 4 | The four cases hold what the xUnit file cannot hold from the inside: every status the enum can report is reached by a test, the PS5 refusal is decided before the payload is opened (ordering is the guard, and a fixture passes either way), the settings key is validated and named in a problem message rather than declared and ignored the way `guestImageRecord` was for two campaigns, and no verb stronger than measuring - mounting, copying, installing, booting - reaches the intake surface. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_pc5_app_structure.py::Iso9660ElToritoGateTests` | 10 | Five cases over the read-only walk: every status the enum can report is named by a fixture; the walk opens its candidate read-only, allocates only fixed sectors, and keeps both its cap on trusted structures and its overflow guard in the offset helper; the intake refusal is ordered before the walk is entered and the before/after digest comparison survives; the report sentence keeps its denials and gains no affirmative verb about bootability, compatibility or installation; and the two arithmetic rules the format states - endianness agreement inside the volume space size, and the primary volume descriptor coming first - are present in the source with a fixture that refuses each. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |
| `tests/test_presentation.py::PupPointerReadingTest` | 5 |
| `tests/test_ci_triage.py::SuiteTotalProvenance` | 2 | Two cases on why a loader's total and a runner's total differ by 22 here and agree with the hosted line once `unicorn` is installed — `docs/TEST_RESULTS.md` §120 is the prose, this is the check. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. | Five cases on the generator that builds the README's package table, filed with the pointer-grammar audit that follows §118: `pup_facts` re-read the tracked file's lines with `startswith` and `split` instead of calling `tools/pup_format.parse_pointer`, which made it a fifth reader of one grammar and the laxest of them — an unvalidated `size` reached `int()` inside `make presentation` (so the gate that exists to keep the page honest could crash on a file the app merely refuses), a repeated declaration printed the last one, and a pointer missing its `size` line printed no `declared object` row at all, which is a fact vanishing into an absence. The full verdict is in [`record.json`](record.json), whose `gates_added` list is what these numbers must agree with, and `tests/test_pc5_app_structure.py::LaunchRecordTests` refuses a row that drifts. |

**Ceiling, in the same sentence as the wiring.** `application-builds (E1)`. A finding that reaches a user is
worth more than an API that does not, and that is the whole claim: the shipped binary will now say, truthfully
and with its own limit attached, that the bytes at a configured path do or do not hash to what somebody
expected. It does not follow that a package was obtained, that a container was decrypted, or that anything
inside one executes. The genuine original PlayStation 5 operating system running inside `PC5.exe` on Windows
11 remains unmeasured, and 11 of 11 at `6bfbcb218` is a measurement of the pipeline that would notice if it
ever did.


## Entry 92 — two heads, two hosted compile errors, and the one thing a sandbox cannot invent

**Filed at `b8808e67f`, on 2026-12-01.** Nine runs after Entry 91's thirteen: the two that decided `79a16b0dd`,
the two twins at `b8808e67f`, three legs still without a conclusion when this was read, and the duplicate
`build` run that pushing `recovery/campaign31-79a16b0` bought — a recovery ref is a real push, and it queues a
real run, which is worth knowing before a cycle files three of them.

**What the compiler said, twice.** At `79a16b0dd`: `CS1660` and `CS1503` on `SettingsAndLogTests.cs:88-89`,
because the settings-boundary case asked for `Assert.Contains(collection, predicate, message)` and the image
has no such overload — the third argument binds to an `IEqualityComparer` form that takes no lambda. Fixed, and
at `b8808e67f` the compiler moved on to `CS0117: 'Vector256' does not contain a definition for
'IsSupported'` (and the same for `Vector128`/`Vector512`) in the new CPU surface: those static classes expose
`IsHardwareAccelerated` and `Count`, and `IsSupported` belongs to the ISA classes. The register width is now
*derived* from the classes the surface already settled, so the number and the list can never disagree about
the same process, and `test_the_surface_asks_the_runtime_and_not_the_vector_types` refuses the three names
across all of `app/src` at `make check` — the local answer to a discovery only a hosted run could make.
Each head bought exactly one defect's removal; nothing about either red was a product fault.

**What stayed green through both.** `Application structure gates (no .NET required)` succeeded on all four
`windows app` runs, so the Python suite and both record recounts in these heads were executed by a runner
while their C# did not build — and `Real emulator guest integration` 142885600203 passed at `79a16b0dd` with
its filing job `skipped`, because the guest job compiles `PC5.Core` and the real-guest project and never
touches the broken suite. That asymmetry is the reason this record has never allowed a bundle and an xUnit
tally to vouch for each other, and the reason §113 exists.

**The CPU row, which is what this was for.** `HostInstructionSetSurface` reads the twelve instruction-set
classes the runtime will answer for, per process architecture, and `RuntimeHostProbe` prints them as
`host-instruction-sets` with `Supported = false`: measured, and the answer to the guest-facing question is
that PC5 has no CPUID surface to answer with. `cpu-features` keeps its null and its `not queried` sentence.
The boot map's `cpu` row — which had claimed the host reports "the flags PC5's own guest needs" while nothing
queried a flag, and had cited `tools/app_evidence.py` as evidence of CPU work — was narrowed to the
measurement that exists and re-cited to the files that make it; at the `b8808e67f` checkpoint, five gate cases
in `HostCpuSurfaceGateTests` refused the old sentence, the old citation, a paraphrased ceiling, a measured row
softened back to unknown, and the vector-type mistake, and all five were mutation-proved with `python3 -B`.
The table above records the later six-case inventory; these are historical counts at different heads, not a
current test-count disagreement.

**Ceiling.** `application-builds (E1)`, unchanged by thirteen cases and two heads: no CPUID value has been
read, no guest has been given a CPU feature mask, the PUP is still a 135-byte pointer, and the genuine
original PlayStation 5 operating system running inside `PC5.exe` on Windows 11 remains the sentence this
project does not hold.


## Entry 93 — the head that compiled, two assertions that were wrong, and the first xUnit tally this campaign owns

**Filed at `0488525f8`, on 2026-12-01.** The third head in a row to answer a hosted compiler, and the first to
be answered *by tests instead of by the build*: `Failed: 2, Passed: 210, Skipped: 0, Total: 212` in
`PC5.Core.Tests.dll (net8.0)`. Everything Campaign 31 added compiled — `HostInstructionSetSurface`, its five
cases, the `ps5-container-integrity` finding, `FirmwareExpectedSha256`, `IsExpectedDigestShape` — and the two
reds were both this campaign's own assertions overreaching: a `!File.Exists` about a file the same case had
written successfully two statements earlier, and `Assert.True(matched.DeclarationAgrees)` about a hashed
payload, where `DeclarationAgrees` is a pointer fact and both readers hold it null (the Python analyst omits
the key outright, which is the behaviour the C# case now pins instead of contradicting). Neither fix touched
the product, and that is the point of filing them: the API's semantics were right, and the test was the
overstatement.

**What the three reds add up to, said without rounding.** `79a16b0dd` an xUnit overload the image does not
have; `b8808e67f` `CS0117` for `Vector128`/`Vector256`/`Vector512`.`IsSupported`, three members that do not
exist, now refused locally by `test_the_surface_asks_the_runtime_and_not_the_vector_types`; `0488525f8` two
assertions. Three heads, three different classes of mistake, each removed by the head after it, and each one
found by a runner because this sandbox has no .NET SDK — `app/Dockerfile` installs one and nothing in this
session builds that image. The number that will not be guessed at: `Total: 212` is a hosted measurement of
`PC5.Core.Tests`, and the fix's own tally is whatever the next run prints.

**Ceiling.** `application-builds (E1)`. 210 passing cases, four `Application structure gates` greens and a
green `which app milestones this touches` measure a Windows application that reads a container honestly,
reports one CPU finding it can defend, and refuses a malformed digest at its own settings boundary. The
genuine original PlayStation 5 operating system running inside `PC5.exe` on Windows 11 is still unmeasured:
the payload remains 1,423,697,408 bytes that nobody has, `pup_format` still answers `pointer-only`, and no
CPUID value has been read by anything in this repository.


## Entry 94 — the head whose build went green, and the settings rule that accepted a digest it called SHA-256

**Filed at `4d3cbf10c` and at the bot's `dd7579cd5`, on 2026-12-01.** For the first time in this campaign the
`build` workflow concluded **`success` on both triggers** — `UEFI boot under genuine OVMF`, `Real emulator
guest integration` and `build and verify` green, and `File the guest evidence bundle in the repository` green
on the push leg, which is how `docs/evidence/real-guest/4d3cbf10c/bundle.json` exists: `criteria_met 11,
criteria_total 11, e2_earned true, unmet []`, `record_sha256 91bc4b3d9ffe87eed412c63c0d28018e3c56b0c32383ebbacc5cb83be10c5268`. That
is a generic Alpine kernel booted, held and stopped by the shipped C# backend under QEMU, and the project
level it leaves behind is still `application-builds (E1)`: the same job family reports `pup_format` answering
`pointer-only` for `PS5UPDATE.PUP`, and the 1,423,697,408 bytes the pointer declares are not in this
repository. A 49th bundle is evidence about the pipeline that would notice a real payload, not about a
PlayStation.

**The `windows app` leg went from two failures to one, and the survivor is a product defect.** `Failed: 1,
Passed: 211, Skipped: 0, Total: 212` on both triggers, in `PC5.Core.Tests.dll (net8.0)`: `IsExpectedDigestShape`
stripped everything before the first colon and *then* tested length-and-hex, so `sha1:<64 hex>` satisfied a
rule whose doc comment named that string as the thing to refuse, whose user-facing sentence promised `sha256:<64 hex>`
was the only labelled form, and whose CLI help had said `bare hex, or sha256:<hex>` since it was written. The
local gate did not see it because the gate asked whether a validator exists and is called — `the report would
then silently accept `sha1:`` was the failure message of a check that could not read the body. The fix honours
the label at both boundaries (a prefix other than `sha256` is refused in `Pc5Settings`, and
`pup_format.expect_oid_problem` refuses it before the CLI opens a `--json-out` file), leaves the comparison
primitives lenient on purpose — `_integrity` and `VerifyIntegrity` are documented to compare the digits they
are given, and `test_an_expected_digest_of_the_wrong_shape_is_a_finding_not_a_crash` requires that — and adds
one gate that parses the method body instead of its name.

**Two `action_required` runs are filed as nothing.** The bundle-filing commit `dd7579cd5` triggered both
workflows on the pull-request side and each has **zero jobs**: GitHub holds approval for a PR run whose head
was pushed by `github-actions[bot]`. They are recorded so that "no bundle at that head" cannot be read as a
suppressed verdict — and so that no reader mistakes an unstarted run for a failed one.


## Entry 95 — the recovery refs moved, because a branch is a branch and this repository commits to branches

**Found at `83e1180d6`, on 2026-12-01, and recorded rather than repaired.** `build.yml` triggers on
`push: branches: ["**"]`, and its `File the guest evidence bundle in the repository` job commits to whichever
ref triggered it. Both recovery refs pushed this campaign therefore gained a bot commit of their own:
`recovery/campaign31-4d3cbf1` is now `27b76b29c`, one child of `4d3cbf10c`, reading `evidence: file the
real-guest bundle at 4d3cbf10c from run 46719638286`, and `recovery/campaign31-79a16b0` is `8090a05ec`. The
heads and the local refs are untouched — `git rev-parse recovery/campaign31-4d3cbf1` still names the exact SHA
it was created at, which is the property a restore point needs — and nothing will be force-pushed to reclaim a
name, so the divergence stands as the finding. The sharp edge is not the extra commit but the *second run id*:
the branch's own bundle cites run `46719619304`, the recovery copy cites `46719638286`, and only the first is
filed here, because this record files runs on the working branch. Two consequences adopt a rule: a restore point
belongs in `refs/tags/` (the workflow lists `tags: ["v*", "pc5-*"]`, so a tag named for recovery can neither be
committed to nor trigger 25 minutes of QEMU), and narrowing `branches:` is an owner action — a GitHub App
without `workflows` permission cannot edit `build.yml` and has been refused doing so, twice, in the two
rejections recorded at `docs/TEST_RESULTS.md:1862` and `:3492`.

**Runs at this head are not filed.** `46737451454`/`46737456103`/`46737463517`/`46737463782` (`build` and
`windows app`, both triggers, at `83e1180d6`) were running when this was written — `Application structure gates
(no .NET required)` had already passed in 10 s on the PR leg, which is the two new gate cases green on the
hosted runner, and nothing else had concluded. A pending run is filed by the head after it, with its conclusion.


## Entry 96 — the app workflow went green, and the build workflow reddened on a figure this campaign moved

**Filed at `83e1180d6`, `52cfd605f` and the bot's `4e150d96f`, on 2026-12-01.** Ten runs, read job-by-job. The
one that matters first: **`windows app` concluded `success` on both triggers at `83e1180d6` and on the PR at
`52cfd605f`, five jobs green each time** — `PC5.Core builds and tests cross-platform`, `PC5.exe builds and
packages on Windows`, `Application structure gates`, `which app milestones this touches`, and `PC5.exe starts,
holds and stops a real guest`. That is the digest-label fix verified by the only runner that can verify C#:
the same `PC5.Core` job at the previous head was `Failed: 1, Passed: 211, Skipped: 0, Total: 212`, and the case
was the settings boundary refusing `sha1:<64 hex>`. No per-case count is quoted for a green run, because the
`Passed: N, Failed: 0` line lives in the job log and the log lives on `productionresultssa*.blob.core.windows.net`
— outside this sandbox's egress allow-list — so the honest sentence is "the job concluded `success`", and the
number stays where a run printed it.

**The `build` workflow went the other way, and for reasons this record should own.** At `52cfd605f`,
`build and verify` failed on both triggers while the guest and UEFI legs passed and the push leg filed the 50th
bundle (`docs/evidence/real-guest/52cfd605f/bundle.json`). The walk's summary was `ran 57 of 57 files in 739s;
3 did not return 0`: two files lost the generated README row — `Release readiness` lists the repository's
tags, and pushing the campaign's two `recovery-*` tags changed that line without anyone re-running
`make presentation` — and one file, `tests/test_tools.py`, could not be imported by the dotted name the walk
uses, so ~30 of its cases ran in the aggregate and none in the attribution pass. Both are fixed in the head
after this one, and one of them is not a process slip but a defect: `tools/completion.py` was counting any tag
as release evidence, which is what a recovery tag must never be.

**A recovery ref failed, and stayed.** `46737456103` ran the `build` workflow on
`recovery/campaign31-83e1180` — `head_branch` says so, `head_sha` is `83e1180d6` — went red on the same three
files, and its filing job succeeded, moving the ref to `13ddd5121` with a bundle that cites run
`46719638286` for a head whose branch bundle cites `46719619304`. Two runs, one head, two `run_id`s; the
branch's is the one filed here, and §117 records why the ref was left exactly where the bot put it. The two
`action_required` runs at `4e150d96f` have zero jobs and are filed as nothing, as are the two `cancelled`
`build` twins at `83e1180d6`.

**Ceiling.** `application-builds (E1)`, with 50 earned bundles on disk (recounted from
`docs/evidence/real-guest/`, not from this sentence): every one of them is QEMU booting a generic kernel under
a shipped C# backend, and the file PC5.exe would have to read is 135 bytes naming 1,423,697,408 bytes.


## Entry 97 — the first hosted compile of Campaign 32's C#, and a bundle filed before the host suite finished

**Filed at `1faa85421`, corrected at `3c677c077`, on 2026-12-02.** Both `windows app`
triggers concluded **`success`, five of five jobs** — `PC5.Core builds and tests cross-platform`, `PC5.exe builds and packages on
Windows`, `Application structure gates (no .NET required)`, `which app milestones this touches` — which is the
verdict that mattered: the pointer-contradiction refusal in `LfsPointer.TryParse`, the
`RepeatedFields` member, and their two xUnit cases had never been compiled by anything until this run, and the
runner says they compile and pass — including `PC5.exe starts, holds and stops a real guest`, so the fifth job is
green beside the new C# rather than in spite of it. The push leg's filing job filed
`docs/evidence/real-guest/1faa85421/bundle.json` as **the 51st directory** under `docs/evidence/real-guest/`;
`3c677c077`'s push leg filed the 52nd as `a68ed16`. §118's "50 bundles" is left exactly as it was written,
because it was the count at the head it was filed at and a log that quietly updates its own measurements is a
log you cannot date.

**`build and verify` never concluded at `1faa85421`: it was cancelled, by this campaign's own push of
`3c677c0`.** Both `build` rows now say `cancelled` with the two green legs inside them, which is the shape a
mid-flight filing has to be able to become — the rows were written as `unfinished`, and the record's rule is
that a pending run is corrected when the flight lands rather than left asserting a status that has since
changed. No hosted tally is claimed for that head, and the local `Ran 1783` is not offered in its place. The
filing commit `8117c7c09` and `a68ed1609` each hold two `action_required` runs with zero jobs — the fourth and
fifth times this campaign's heads have been unreviewable on the PR side because a bot-pushed head awaits a
maintainer.

**What this cycle changed, in one line each.** `presentation.pup_facts` re-read the tracked pointer with
`startswith`/`split` instead of calling `tools/pup_format.parse_pointer`, so a non-numeric `size` reached
`int()` and crashed `make presentation`, a duplicated `oid` printed the last one, and a pointer without a
readable `size` printed no `declared object` row at all — the row now exists on every path and says either the
declaration or the refusal (§119, `PupPointerReadingTest`, five cases, mutations M27-M29 at 5/3/1). And the
record's own gate tables were reconciled to `gates_added` for the first time: **11 stale case counts** (one row
still read `LaunchEvidenceTests | 10` next to a JSON entry of 42) and **7 gates with no row at all**, now
checked by regex so a future bump has to say so in both halves.

**Ceiling.** `application-builds (E1)`. 51 bundles, four green application legs and a generator that refuses
better: QEMU booting a generic kernel under the shipped C# backend, with the file PC5.exe would need still 135
bytes naming 1,423,697,408 of them. No PlayStation 5 firmware ran, nothing was retrieved or decrypted, and no
CPUID value has been read.


## Entry 98 — the pointer refusal compiled, the guest leg went green beside it, and the host suite was cancelled by its own successor

**Filed at `3c677c077`, on 2026-12-02.** Eleven rows: the four runs at `1faa85421`, the three at `3c677c077`
that had jobs concluding while this was written, and the four `action_required` pairs the filing commits
`8117c7c09` and `a68ed1609` each carry with **zero jobs**.

**The one that matters:** `windows app` concluded `success` with **five of five jobs** on both triggers at
`1faa85421` — `PC5.Core builds and tests cross-platform`, `PC5.exe builds and packages on Windows`,
`Application structure gates (no .NET required)`, `which app milestones this touches`, `PC5.exe starts, holds and
stops a real guest`. That is the first compile of the `LfsPointer` contradiction refusal and
`LfsPointer.RepeatedFields`, and the two xUnit cases that exercise them passed in the same assembly; the fifth
job being green in the same run is why the sentence is "beside the guest leg", not "despite it". No `Passed: N`
line is quoted for a green run — the figure lives in an unreachable job log, and the record's rule is that only
a run's own printed words count.

**`build and verify` never answered for `1faa85421`: it was cancelled by this campaign pushing `3c677c0`.**
Both `build` rows are filed as `cancelled`, with the guest integration, OVMF and bundle-filing jobs `success`
inside them — `docs/evidence/real-guest/1faa85421/bundle.json` is the 51st directory, filed by a run whose host
suite has no verdict, which is precisely the separation this record keeps insisting on. The rows were first
written as `unfinished` (a pending row must be admissible, and `LaunchEvidenceTests
.test_an_unfinished_run_may_be_filed_only_saying_that_it_is_unfinished` is what makes that word load-bearing);
they were rewritten when the flights landed. `3c677c077`'s push leg filed the 52nd bundle as `a68ed16` and its
`build and verify` was still running at filing time; those three rows are filed as unfinished on purpose, and the
head after them owes their conclusions.

**The hosted-vs-local total: a 22 that has a source now.** At `3c677c077`, discovery prints `Ran 1783 …
OK (skipped=141)` and the 57-file per-file walk sums to `Ran 1761` — the `tests/test_tools.py` import fix means
no file fails to load any more, and the entire remaining 22 is `test_madt64`'s 16 methods plus
`test_apic64_kernel`'s 6, which print `Ran 0 … OK (skipped=1)` standalone because their `setUpClass` skips
without `unicorn`, and are counted as methods under discovery. `1761 + 22 = 1783`, measured. The hosted figure
the record could not place (`Ran 1773` against a local `Ran 1751` at `6bfbcb218`) is larger by that same 22, and
`build.yml:104-122` installs `unicorn==2.1.4` on the runner for exactly that skip — so the two numbers are not
the same measurement, which is the honest finding. The "checkout-driven generators" story is half withdrawn:
dropping an extra `.cs` into `app/src/PC5.Core/` left `test_app_guest_lifecycle` at 26, `test_ci_annotations` at
36 and `test_pc5_app_structure` at 147, unchanged, because those `rglob` loops assert inside one method instead of
generating a case per file. §120 carries all of it.

**Ceiling.** `application-builds (E1)`. Green compiles, a green guest leg, a cancelled walk and 52 bundles: the
payload remains 1,423,697,408 bytes held here as 135 bytes of pointer text, nothing was retrieved or decrypted,
no CPUID value has been read, and no PlayStation 5 software has executed anywhere in this campaign.


## Entry 99 — the host suite went green, and the per-case tally turned out to be readable after all

**Filed at `3c677c077` (with `1faa85421` corrected alongside it), on 2026-12-02.** Five rows changed or were
added: both `windows app` runs at `1faa85421`, the PR `windows app` run at `3c677c077`, the push `build` run
`46771400658` at `3c677c077`, and its PR twin.

**`build and verify` concluded `success` at `3c677c077` — the first green host suite since `4d3cbf10c`** — with
`Real emulator guest integration` and `UEFI boot under genuine OVMF` green in the same run, the push leg filing
`docs/evidence/real-guest/3c677c077/bundle.json` as the 52nd directory, and `publish release assets` `skipped`
because the trigger is not a release tag. The two things that had reddened that job at `52cfd605f` are gone: the
generated row is derived before every push, and the release line now reads its pattern from
`.github/workflows/build.yml` instead of enumerating tags, so a recovery tag can no longer stale the page. No
new recovery tag was filed — §118 explains the paradox that any tag moves the total the row prints.

**The correction that matters for how this record reads green runs.** Entries 96-98 each said a green run's
per-case count is unreachable, because `actions/jobs/<id>/logs` resolves to
`productionresultssa*.blob.core.windows.net` and this sandbox cannot fetch it. That was true of the log and wrong
about the conclusion: `tools/app_evidence.py` and `tools/ci_triage.py` file their own summaries as **`notice`
annotations**, and `check-runs/<job>/annotations` is reachable. So the numbers are here, from the runner's
mouthful: `status passed (214 of 214 tests passed (0 skipped)) … 214/214 passed, 0 failed` at both `1faa85421`
and `3c677c077`, against `212 of 212` at `83e1180d6` and `52cfd605f` — the **+2 is exactly the two xUnit cases
the pointer-contradiction refusal added**, which is the strongest form of the claim this campaign could make
about its own C#. And the host aggregate for the same tree: `Ran 1805 tests in 505.591s`, `OK (skipped=13)`
hosted against `Ran 1783 … OK (skipped=141)` in this sandbox — **22 apart, and the 22 is
`test_madt64`'s 16 plus `test_apic64_kernel`'s 6**, class-level skips that only exist here because
`build.yml:104-122` installs `unicorn==2.1.4` for the runner. §120 closes the `1773`-vs-`1751` question the same
way (`1751 + 22 = 1773`), so the oldest unexplained figure in this record is a missing package, not a hidden
difference in the suite.

**Launch, in the same channel**: `launch record: verified: managed stacks: control frame-lines=3, parked child
status=not taken frame-lines=not taken, parked route status=not taken frame-lines=not taken; … no dialog was
opened`, with `marker:` filing `pc5.selfcheck.result ok`. `M23`'s launch step is `verified` on both heads.

**Ceiling.** `application-builds (E1)`. 214 application cases, 1805 host cases, 52 bundles and a verified
headless launch measure one thing: PC5 reads its inputs strictly and says what it cannot see. The genuine
original PlayStation 5 operating system has not executed; no firmware was retrieved or decrypted; no CPUID value
has been read; `PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 100 — a green job's notice asserted a red, and this repository's own gate went red on the runner

**Filed at `91fae4494` (with `8e181a39c`, the filing commit on top of it), on 2026-12-02.** Four runs were
rewritten or added: the `build` pair at `91fae4494`, the `windows app` PR run at the same head, and the
`action_required` pair the bot's own commit produced. All four had reached a conclusion by the time this entry was
finished, so none of them is filed as `in_progress`.

**`build and verify` concluded `failure` at `91fae4494`, on both twins, and the cause is a case in this
repository.** `Host tool tests` is the step that died — `FAIL:
test_a_class_level_skip_is_counted_by_the_loader_and_not_by_the_runner
(test_ci_triage.SuiteTotalProvenance…)`, with the walk's own note `ran 57 of 57 files in 590s; 1 did not return
0; interpreter python3` and the per-file tail `Ran 16 tests in 17.254s / FAILED (failures=1, skipped=1)`. The case
was written against this sandbox, where `unicorn` is absent, and asserted the loader-to-`Ran` shortfall is 22
outright; the runner installs `unicorn` on purpose, ran those 22 methods, and the shortfall was 0. §120's
instrument for saying "a total is a claim about an invocation" was itself the invocation-blind claim, and it has
been fixed to assert the mechanism instead — 22 without the dependency, 0 with it — verified in a venv with
`unicorn==2.1.4` installed, where the old assertion reproduces the hosted `22 != 0`. The rest of the run is
green: `Real emulator guest integration` and `UEFI boot under genuine OVMF` both `success`, the filing job
committed `docs/evidence/real-guest/91fae4494/` as the 54th directory in the same run (`8e181a39c`), and on the
PR twin the filing job and `publish release assets` are `skipped`, which is the trigger saying so and not a
verdict.

**The tally a red run did not file, which is the production change this entry carries.** The job's four
annotations name a case and never print a `Ran N` — not because the channel failed, but because `Host tool tests`
ran its discovery pipe under `set -eu` with `pipefail` unguarded, so a red suite aborts the step *before* the
`tail -n 3 … ::notice title=Host suite ::` line and the `### Host suite` summary block that follow it. The
numbers that let a reader tell "which test" from "which environment" were therefore emitted only on runs that
did not need them. `build.yml` now captures `status=$?`, emits the notice, writes the summary, and re-raises
`exit $status`; `WorkflowStructureTests.test_a_red_host_suite_still_files_its_own_tally` pins that order, and both
mutations that undo it (exit moved above the summary, capture removed) were run and reddened.

**The application half of the same head is five of five green.** `windows app` `46781234671` concluded with
`which app milestones this touches`, `PC5.Core builds and tests cross-platform`, `Application structure gates (no
.NET required)`, `PC5.exe builds and packages on Windows` and `PC5.exe starts, holds and stops a real guest` all
`success`. Its annotations carry `evidence record: subsystem app-windows, status passed (214 of 214 tests passed
(0 skipped)) … 214/214 passed, 0 failed, ceiling: application-builds (E1); no guest of any kind ran here`,
`launch record: verified: managed stacks: control frame-lines=1, parked child status=not taken frame-lines=not
taken, parked route status=not taken frame-lines=not taken; … no dialog was opened`, `marker:
pc5.selfcheck.result ok`, `process created=True pid=6804 exit=0 timedOut=False` and `PC5.exe: 280576 bytes,
sha256 CBE2C82D…`. 214 unchanged from `3c677c077` is the consistent reading, not a missing one: this cycle
touched `tools/`, `tests/` and a workflow comment, none of which has a C# counterparty. `control frame-lines=1`
where `3c677c077` printed `3` is filed as a reading and not a regression — no case in the tree asserts a frame
count beyond the text of the notice that reports it, which is exactly why it can move.

| Gate | Cases | Host | Verdict |
|---|---|---|---|
| `tests/test_completion.py::WorkflowStructureTests` | 7 | `python3`, no .NET | passed; one case holds `Host tool tests`' four lines in the order run → notice → summary → exit, the other pins all three workflows' concurrency settings as settings, and all four mutations across the pair were run |

**The notice this entry exists for.** Both green app jobs at this head filed `::notice::the result file holds no
Failed case, so the red is not a test assertion (a build or a runner failure is)` on jobs with no red, and the
comment above the Windows step said the step is silent on green when the code had never been silent. `format_failures`
now states the file's fact and makes the reading conditional on the reader's own job status; the comment says what
is silent about the verdict; and three cases hold it — the behavioural one in `tests/test_app_evidence.py`, the
source-and-workflow one in `tests/test_pc5_app_structure.py::LaunchEvidenceTests` (42 cases to 43), and the
suite-total class §120 added. A mutation in which the printed notice was reworded while the *comment* kept the
phrase slipped past the source gate for one run, which is why it matches `::notice::the result file holds no
Failed case` and not a phrase.

**Ceiling.** `application-builds (E1)`. Five green app jobs, a red host suite caused by a gate of our own, a
reporting step that could not report, and 54 bundles: the original PlayStation 5 operating system has not
executed; no firmware was retrieved or decrypted; no CPUID value has been read; `PS5UPDATE.PUP` is 135 bytes
naming 1,423,697,408.

## Entry 101 — §122's sentence read off a green runner, and four readers of one pointer grammar made three

**Filed at `a53785762`, on 2026-12-02.** Four rows added: both `windows app` triggers (green, five of five) and
both `build` twins (in flight, host step green).

**The wording fix is now verified by a runner rather than by a sandbox.** `PC5.Core builds and tests
cross-platform` 143134385407 and `PC5.exe builds and packages on Windows` 143134385115 both concluded `success`
and both filed `the result file holds no Failed case; if this job is red then the cause is not a test assertion (a
build or a runner failure is), and if it is green this line means nothing was asserted by the tests`. That is the
conditional sentence §122 wrote, printed on the two jobs whose earlier readings asserted a red that did not
exist — the strongest form available for a change of words, because the only evidence that a notice is honest is
the notice. The application's own count stayed `214 of 214 tests passed (0 skipped)`, which is the consistent
reading rather than a missing one: this head changed `tools/` and `tests/`, and no C# counterparty exists for a
Python-only refactor to move. `launch record: verified: managed stacks: control frame-lines=4 …` is the third
different frame count in three heads (`3`, `1`, `4`), recorded as a reading with the note that no case outside
the notice asserts one. Same 280576-byte `PC5.exe`, different digest than `91fae4494`'s (`961207EC0440E9D4`
against `CBE2C82D3D8037A9`) — a second measurement of why size is never identity in this record.

**The audit, and the disagreement it measured.** Phase Two re-read the pointer-grammar readers §119 counted and
found the count short: `tools/firmware.py` and `tools/presentation.py` each decided pointerhood from their *own*
`startswith` prefix (of different lengths, so they disagreed with each other on a `spec/v2` file), and
`tools/pup_identity.py` carried a byte-identical second copy of the grammar under a comment claiming it was kept
"in one place". Over a 15-blob battery the loose readers called 10 files pointers that the grammar refuses —
reordered fields, an uppercase object id, a `size` line with trailing text, a repeated declaration, CRLF, the
version line alone — and `presentation` wrote that answer into the generated README row two rows above
`declared object | **none**`. `firmware` promised "the bytes hash the object id" for bytes that name none. All
four now route through `pup_format.pointer_state`, whose middle state (`pointer-marker-refused`) is the fact the
booleans used to swallow; `identify` gained the kind `git-lfs-pointer-refused`; `pup_identity` lost its grammar
and gained a refusal field; and a refusal describes shape and never echoes the rejected bytes, which is a rule
this cycle learned from its own first draft.

| Gate | Cases | Host | Verdict |
|---|---|---|---|
| `tests/test_pup_format.py::PointerReaderAgreementTests` | 4 | `python3`, no .NET | passed; mutation-checked by restoring each old reader — 11 subtests, 8 subtests, the ownership case, the no-echo case |

**Host suite, mid-run and already decisive in one respect.** At the push twin, `Host tool tests` concluded
**`success`** and the job moved on to `Verify, test and stage the release assets`; because the step now re-raises
the suite's status after reporting (`§122`'s fix), that step conclusion *is* the suite's verdict and not the
absence of one. `Ran 1809 tests … OK (skipped=13)` had not yet arrived as an annotation — a check run in flight
returns an empty annotation list, measured as `[]` rather than a 404 — so §120's number is scored on the step
this entry can read and the line itself is left for the run's conclusion instead of being back-filled from the
arithmetic. `Real emulator guest integration` is `success` on both twins, `UEFI boot under genuine OVMF` on the
PR twin, and the push twin's filing job put `docs/evidence/real-guest/a53785762/` in the branch as the 55th
directory while the PR twin's filing job is `skipped` by its own trigger.

**Ceiling.** `application-builds (E1)`. A wording fix proven by a runner, four readers reduced to one grammar,
and a README that can no longer be generated into a contradiction: the genuine original PlayStation 5 operating
system has not executed; no firmware was retrieved, decrypted or executed; no CPUID value has been read;
`PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 102 — §120's number, read off a cancelled job, and the switch that cancelled it turned off

**Filed at `2c4141b98` (with `a53785762` and the bot's `d6a7de915` alongside it), on 2026-12-02.** Three rows
changed or were added: the push `build` run at `a53785762`, rewritten from `in progress` to its conclusion; the
push `build` run at this head, filed unfinished on purpose; and the `action_required` pair the filing commit `d6a7de915`
produced.

**The prediction is scored, and the run that scored it was cancelled.** `46785533655` at `a53785762` concluded
**`cancelled`** — this campaign's own push of `2c4141b98` took the per-ref concurrency group — and its five
surviving annotations begin with the two lines §120 predicted and §122 restated for exactly this head: `Ran 1809
tests in 749.978s`, `OK (skipped=13)`. `1787 + 22 = 1809`, `skipped=13`: hit. `Host tool tests` concluded
`success`, which is also the hosted half of §122's conditional class-level-skip case — the assertion that went red
at `91fae4494` because the runner had `unicorn` passes on that same runner once it asks about the mechanism
instead of the number.

**Which corrects a rule written earlier today.** Both §123 and the comment on `build.yml`'s concurrency block
claimed a cancelled job never has its check run patched, so a lost verdict is unrecoverable. Measured: notices
are filed as steps emit them, so this cancelled job kept everything its finished steps had said (the tally, the
Node warning, the two cancellation lines) and lost only the steps that had not run — here, `if: failure()`
reporting. And the `[]` this entry's predecessor read from the same check run at 01:37 held five annotations by
01:41: the channel lags by minutes, not by conclusions, and an empty read is not a missing number.

**The production change this entry carries.** `.github/workflows/build.yml`'s `concurrency` block is now
`cancel-in-progress: false`. The receipts are three: the `1faa85421` pair (`cancelled`, both triggers, guest and
OVMF green inside, no tally ever printed), `3c677c077`'s pull-request twin (filed `cancelled`, which is why the
52nd bundle had no host verdict beside it), and `a53785762` — a *green* suite, its tally emitted, its bundle
committed, cancelled anyway while its reporting step was still to come. `progress.yml` had already chosen `false`
for the workflow whose job is a commit, and `windows-app.yml` has no concurrency block at all, which is why no
application verdict has been lost this way in any campaign. The cost is latency, not facts: a burst of pushes now
queues behind an in-flight walk instead of destroying it. One gate holds all three settings, as settings —
`WorkflowStructureTests` (6 cases to 7) strips comment lines before matching, because the comment above the switch
quotes the value it forbids, and a gate over prose reads the explanation instead of the configuration. Both
mutations were run: `true` in `build.yml` reddens it, and a new `cancel-in-progress: true` block in
`windows-app.yml` reddens it.

**`2c4141b98`, in flight.** `Real emulator guest integration` and the bundle-filing job are `success` (the 56th
directory); `build and verify` and `UEFI boot under genuine OVMF` were running when this was filed. The head adds
§123's four cases, so the expectation on the runner is `1791 + 22 = 1813` with `skipped=13` — filed here before
the reading exists. The switch cannot protect this run: GitHub reads the workflow from the triggering commit, so
the first walk the fix guards is the next push's, which is why the push of these documents waits for this job to
close. `d6a7de915`, the bot's own filing commit, produced a fifth `action_required` pair (`46785934312` and its
twin), zero jobs, no result in either direction.

**Ceiling.** `application-builds (E1)`. One prediction hit on a cancelled job, one workflow switched from
destroying verdicts to queueing them, four pointer readers reduced to one grammar, and 56 bundles: the genuine
original PlayStation 5 operating system has not executed; no firmware was retrieved, decrypted or executed; no
CPUID value has been read; `PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 103 — main measured in a clone: two red cases, no hosted signal, and one file that explains all of it

**Filed at `2c4141b98`, on 2026-12-02.** No run was filed for this entry's central reading, because it is a
measurement of `origin/main` in this sandbox; the rows it does carry are the head's own twin and `d6a7de915`'s
`action_required` pair, filed in Entry 102 and left as they were read.

**What was measured.** `git clone --shared` of this repository, `git checkout --detach 9b20228ed`, run
`make check`: `Ran 1360 tests in 135.456s`, `FAILED (failures=2, skipped=148)`, and the run stops in the `suite`
leg — `make check FAILED in 'suite' (exit 1); every later leg was skipped` — so main's docs, citation,
presentation and brand gates never execute on main's own command, even though each passes when invoked
directly (`DOCS OK: 84 Markdown files, 48 make targets`; `CITATIONS OK: 263 commit reference(s)`; presentation and
brand current). The citations reading carries a caveat the table in §125 states outright: a shared clone has this
repository's refs, so a dead citation there can look alive.

**Why it is red.** `tests/test_ci_report.py::AlwaysSucceedsTests` — `test_exit_zero_when_a_log_is_unreadable` and
`test_a_truncated_log_is_distinguished_from_an_absent_one` — both fail because `tools/ci_report.py` at that head
builds its `### runner environment` block by running `python3 -c 'import unicorn; print(unicorn.__version__)'`
and pasting the result, and where the package is missing the result is a `Traceback (most recent call last)`
inside a report whose test forbids that token. This branch maps that probe to a stated answer instead; with
this branch's `tools/ci_report.py` and main's own tests the file is `Ran 33 tests in 0.428s`, `OK (skipped=9)`.
One file, one cause, and nothing about main's code.

**What main's CI says, which is the misleading part.** Nothing: main's most recent `build` run is
`46102447128` at `a79df489e` (`success`), and the ten newest runs recorded against main are
`refresh the progress dashboard`, all `skipped`. The README's `Hosted CI` row quotes that `a79df489e` run — two
commits behind main and one fix of `ci_report` behind it — so the sentence a reader trusts as "CI is green on
main" is a statement about main's predecessor, and the arithmetic still ties: `1360 + 22 = 1382`, the hosted
count that row prints. `git merge-base --is-ancestor origin/main HEAD` is true and this branch is 211 commits
ahead, so main is behind rather than diverged: nothing needs reconciling to land §123's grammar ownership or
§124's switch, both of which main still lacks.

**Ceiling.** `application-builds (E1)`. A branch that is green, a main that is red for a reason this branch has
already fixed, and neither of them able to say anything about the payload: the genuine original PlayStation 5
operating system has not executed; no firmware was retrieved, decrypted or executed; no CPUID value has been
read; `PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 104 — §123's number arrived before this entry did: `Ran 1813` on both twins, and the campaign's first head with nothing owed

**Filed at `2c4141b98`, on 2026-12-02.** Four rows added for the head's own runs (`build` push 46788673493 and
PR 46788679989, `windows app` push and PR), plus §125's measurements of main, which belong to no run at all.

**The prediction, the reading, and the order they happened in.** Entry 103 filed: "the expectation on the runner
is `1791 + 22 = 1813` with `skipped=13` — a number this record files *before* the reading exists." The reading:
`build and verify` 143145272551 annotated `Ran 1813 tests in 651.519s` / `OK (skipped=13)` and its PR twin
143145282751 `Ran 1813 tests in 504.037s` / `OK (skipped=13)`. The run it was read from is the campaign's first
*wholly successful* `build` run — `completed success`, four jobs `success`, `publish release assets` `skipped`
because this is not a tag — so the tally is no longer a fragment rescued from a cancelled job, as §124 had to read
it at the previous head. Fourth consecutive hit of the rule, across six heads: `1748 → 1763 → 1785 → 1787 →
1809 → 1813`.

**What the same head says about the ceiling.** `windows app` 46788679931 is `success` with five jobs green, and
the guest leg 143147017861 repeats the sentence the ceiling is built from:
`verdict-line=… INFO [guestboot] pc5.guestboot.result ok`, `serial-frames=307`, kernel `6.6.134-0-virt` fetched
and typed by digest, QEMU 11.1.0 accepted for naming itself. `214 of 214 tests passed (0 skipped)` again,
`control frame-lines=4` again, and `PC5.exe` 280576 bytes with a third different sha256 in three heads
(`857888E4C6667E5C…`, after `961207EC0440E9D4` and `CBE2C82D3D8037A9`): a stable size and a moving identity, which
is why no row here ever claims "the same binary".

**Recorded as read.** `make check` on this branch at these documents' head is `Ran 1792 tests`, `OK (skipped=141)`
— the four `PointerReaderAgreementTests` cases plus the concurrency case over §122's six — and main's two red
cases at `9b20228ed` (§125, §126) are *this branch's own fix not having landed there*: with this branch's
`tools/ci_report.py` dropped onto main's tests the file is `Ran 33 tests … OK (skipped=9)`. The launch record's
own tally line below is regenerated by the gate rather than typed, and Entry 103's caveat that the `2c4141b98`
host walk might be cancelled by a later push is left standing: it was not, and that is luck about a head that
predates the switch, not evidence that the switch works. §124's behaviour can only be observed at a head carrying
it, so the reading to look for is the next one: a push landing mid-walk must queue instead of cancelling.

**Ceiling.** `application-builds (E1)`. Every host gate green on a hosted runner, prediction and reading in
agreement, 56 guest bundles on disk — and the ceiling's condition untouched: the genuine original PlayStation 5
operating system has not executed; no firmware was retrieved, decrypted or executed; no CPUID value has been read;
`PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 105 — the generated README was reading the clone: one fetch, one extra tag, and a job that disagreed with itself

**Filed at `82e64bfa3` (the branch also carries the bot's filing commit `86583ac5f`), on 2026-12-02.** Three rows:
`build` push `46794149697` (`failure`), `build` PR `46794156256` (`failure`), `windows app` PR `46794156356`
(`success`, five of five). §127 is the section; this entry is what it means for the application's record.

**The headline number is the good one.** `Host tool tests` at `82e64bfa3` concluded **`success`** with
`Ran 1814 tests in 465.809s` and `OK (skipped=13)` on the push twin, and `Ran 1814 tests in 511.033s` on the PR
twin — §123's expectation (`1792 + 22 = 1814`, `skipped=13`), filed in Entry 103 before any reading existed,
confirmed on both triggers. That makes five consecutive heads on which the sandbox total plus the dependency's
cases equals the hosted total: `1748 → 1763 → 1785 → 1787 → 1809 → 1813 → 1814`.

**The red is inside the same job, and it is not a verdict about the application.** Step 16, `Verify, test and stage
the release assets`, re-ran the same suite on the same tree and lost three cases — `test_the_shipped_repository_is_clean`,
`test_the_shipped_page_is_current`, `test_the_real_repository_passes` — all with
`README.md: the generated completion block does not match the data — run make presentation`. The cause, reproduced
at this commit in a scratch clone: the committed `Release readiness` row interpolated `git tag --list`;
`make citation-refs` runs a real `git fetch` in step 12; git follows tags on a fetch; the count went 4 → 5; every
later leg that compares a committed document against a live census went red. `presentation.check()` answered
`CLEAN` before that command and the hosted message after it, with no tree change at all. The row now carries no
census — `tools/completion.py tags` prints it under a heading saying it describes *this clone* — and `Hosted CI`
gained the ref it measured (`run 46788679989 **SUCCESS** at 2c4141b on `arena/5e36f38b-pc5``), which is §125's
stale-two-behind hazard closed at the source rather than re-worded in prose.

| Gate | Cases | Verdict, and the mutation that proves it |
|---|---|---|
| `tests/test_host_tally.py::TallyPairTests` | 9 | passed; the pairing law, the `Ran 0` flag, and the refusal to borrow a verdict across legs — mutations redden 1, 1, 2 and 3 cases | — the ninth is `test_the_published_form_round_trips_into_the_pair`, §131's law that whatever `lines_of` publishes, `published_pair` hands back as the same pair |
| `tests/test_host_tally.py::CommandLineTests` | 7 | passed; `--github` notice/warning levels, `--summary` append-not-replace, unreadable-log honesty, and exit 0 in every branch (making an unpaired tally exit 1 reddens 2) |
| `tests/test_completion.py::AmbientRefIndependenceTests` | 3 | passed; re-interpolating the census into the committed row reddens 4 cases here and in the shipped-block checks |
| `tests/test_completion.py::WorkflowStructureTests` | 7 | passed, one case rewritten to pin `discover → tools/host_tally.py → summary → exit $status` and to forbid `tail -n 3 build/logs/host.log` by name; restoring the `tail` line reddens it |

**The application's own numbers, at the head whose host walk was red.** `214 of 214 tests passed (0 skipped)`,
`process created=True pid=10220 exit=0`, `marker: … pc5.selfcheck.result ok` at 02:22:45Z, the guest leg
`serial-frames=309` with `pc5.guestboot.result ok` at 02:28:29Z and both refusal legs at `serial-frames=0`,
`PC5.exe: 280576 bytes, sha256 001D9DF71D2977CD`. Two of those are findings in themselves:
`control frame-lines` reads **15** where the previous head read 4, the one before 1 and the first 3 — a fourth
distinct value in four heads for a number that counts managed stack frames in a parked thread, and the record
quotes it without asserting it, exactly as §123 decided — and the digest has now changed at every head in this
campaign while the size has not, which is why "the same binary" is never a claim made here.

**§124's switch, observed.** The bot pushed `86583ac5f` at 02:21:39, about two minutes into both walks at
`82e64bfa3`, and **neither was cancelled**: both ran to their own conclusions, where the same collision killed
`46785533655` at `a53785762` under `cancel-in-progress: true`. The queueing half is still unobserved, because the
runs the bot's head produced (`46794432103`, `46794432302`) are `action_required` with zero jobs — a bot-authored
commit cannot start a run — so what is demonstrated is survival, not waiting. 57 guest bundles are on disk,
including `82e64bfa3`'s, filed by the bot as the 57th.

**Ceiling.** `application-builds (E1)`. A committed document that could not be current is current by
construction, the workflow can no longer misreport its own suite, and the generic guest still boots on a Windows
runner: the genuine original PlayStation 5 operating system has not executed; no firmware was retrieved, decrypted
or executed; no CPUID value has been read; `PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 106 — §127's number, §124's queue, and the application at the head that rewrote the ISO readers

**Filed at `e2e6deabc` (the branch also carries the bot's filing commit `f2395bd71`), on 2026-12-02.** Four rows:
`build` push `46804835053` and PR `46804841489` at `9da4b3467`, both `success`; `windows app` PR `46804841816`
at `9da4b3467` and `46806752381` at `e2e6deabc`, both `success` with five of five jobs. §128 and §129 are the
sections; this entry is what they mean for the application's record.

**The host number, scored.** §127 filed its expectation before the reading existed — `1810 + 22 = 1832`,
`skipped=13`. Both twins at `9da4b3467` answered it: `Ran 1832 tests in 474.894s` on the push leg and
`Ran 1832 tests in 591.075s` on the PR leg, each `OK (skipped=13)`, and each arriving as a single `::notice`
line from `tools/host_tally.py` rather than as the tail of a log. That is the seventh head on which the
sandbox total plus the dependency's 22 cases equals the hosted total
(`1748 → 1763 → 1785 → 1787 → 1809 → 1813 → 1814 → 1832`), and the first where the sentence being checked
was produced by the tool under test: at `82e64bfa3` the same step's last three log lines were
`refusing to overwrite /dev/sda2: …`, and a reader of that log could only have said something false.

**The queue, seen from both ends.** §124's switch could previously be credited only with survival, because
every colliding push was bot-authored and produced an `action_required` run with no jobs. This collision was
mine: I pushed §128 at 04:00:45Z, eight minutes into both walks at `9da4b3467`. Neither walk was cancelled —
they concluded `success` at 04:08:29Z and 04:12:48Z on their own merits — and my own run `46806744407` sat
`pending` for 7m47s, starting its `build and verify` job 3 seconds after the older one released the runner.
The pair of numbers worth keeping is the cost: the PR twin took 27m46s where the push twin took 23m30s, the
same job on the same tree, because three walks were sharing capacity. Nothing here is a statement that the
scheduler is fair; it is a statement that nothing is killed any more and that waiting has become the visible
price.

**The application at the §128 head.** `windows app` `46806752381` is `success` with `214 of 214 tests passed
(0 skipped)`, `process created=True pid=8464 exit=0`, `marker: … INFO  [selfcheck] pc5.selfcheck.result ok` at
04:04:45Z, `serial-frames=308` with `pc5.guestboot.result ok` at 04:09:35Z, both refusal legs at
`serial-frames=0`, and `PC5.exe: 280576 bytes, sha256 BC344B53B916B1E0`. The head rewrote how
`tools/verify_iso.py` and `tools/iso_manifest.py` read an El Torito boot catalog (§128), and the application's
own dimension did not move — which is the correct outcome for a change that only touched *readers*, and is
recorded as such rather than as a victory.

**The calibration line, in its other branch.** Where `9da4b3467` printed
`launch record: verified: managed stacks: control frame-lines=13` (and `82e64bfa3` printed 15, `2c4141b98` 4,
`a53785762` 1), `e2e6deabc` printed
`the reader ran but saw 0 in the control, a process known to hold managed frames, so the child and route counts
here measure the reader and not the run (control status=reported)` — the tool saying out loud that its own
numbers are about itself. Five distinct readings of a field that counts managed stack frames in a parked
thread, one of them an explicit confession: §123's rule (quote it, assert nothing with it) is not a
convenience here, it is the only reading the field survives.

**Ceiling.** `application-builds (E1)`. A green host walk on both triggers, a concurrency switch that neither
kills anything nor lies about its cost, and the same generic guest booting on a Windows runner: the genuine
original PlayStation 5 operating system has not executed; no firmware was retrieved, decrypted or executed; no
CPUID value has been read; `PS5UPDATE.PUP` is 135 bytes naming 1,423,697,408.

## Entry 107 — the run that was green and red at once: `Ran 1848`, and a filing job that refused to overwrite me

**Filed at `e2e6deabc`, on 2026-12-02.** Two rows, both at the §128 head: `build` PR `46806752316`
(`success`, `Ran 1848 tests in 591.042s`) and `build` push `46806744407` (`failure`, same suite, same
`Ran 1848 tests in 504.405s`, one step of one job red). §130 is the section.

**The number, scored before it existed.** §129 filed `1826 + 22 = 1848` with `skipped=13` on both twins for
the head these documents were pushed at; both twins printed it. Ninth head of the rule, and the first where
the head also rewrote the two readers that describe the bootable medium — `Verify ISO structure and
checksums` and `Boot the image in the emulator` are the legs that would notice a catalog mis-parsed, and both
passed on both triggers.

**The red, stated exactly.** The push twin died in `File the guest evidence bundle in the repository`, step
`Commit the bundle`, `Process completed with exit code 2`, at 04:18:40Z→04:18:46Z — 67 seconds after I pushed
§129 (`f2149eae4`, 04:17:33Z) and moved the branch tip out from under a walk that §124's switch had correctly
refused to cancel. `tools/progress_record.py commit --apply` would not force over a human commit. Nothing
about the application, the image or the suite was in question: the same run's `build and verify` job concluded
`success` twenty-four minutes later, on 22 green steps.

**What it cost, and what changed.** This head's guest bundle is not in the repository: `docs/evidence/real-guest/`
holds 59 directories, in which `e2e6deabc` is absent (`f2149eae4` was filed by its own run at 04:35:20Z, 17 minutes
before the fix below was even committed, so the mechanism was never the problem — the race was) — which is the whole price of a refusal, and the reason
the tool now rebases once onto a fetched tip instead of only refusing: a conflict is still refused and aborted,
the sha a rebase rewrote is re-read rather than reported stale, and a patch the new tip already carries is
reported as `already_upstream` with `nothing was pushed` rather than as a push. Five cases in
`FilingPushRetryTests` against a real bare remote and two clones, twelve mutations, all caught — one of which
(a rejection pattern widened to match any output) survived the first version of the case meant to catch it, and
the case was rewritten to forbid a second `git` command in the refusal at all.

**Ceiling.** `application-builds (E1)`. A run can now be green where it measures and red where it files, and
the redness is a queue rather than a verdict: the genuine original PlayStation 5 operating system has not
executed; no firmware was retrieved, decrypted or executed; no CPUID value has been read; `PS5UPDATE.PUP` is
135 bytes naming 1,423,697,408.

## Entry 108 — the recovery audited as machinery: three refusals in `push_head`, and the record that dropped its own verdict

**Head under audit:** `4ad85b77e` (`docs §130`), pushed 05:01:59Z on 2026-12-02; the anchor for this pass is
the tag `recovery-campaign33-4ad85b7`, created before any edit and pointing at that commit.

**Scored, from the API by exact id.** `46814124622` (push) and `46814130300` (pull request) both `success`,
`Ran 1853 tests in 508.048s` / `OK (skipped=13)` and `Ran 1853 tests in 517.323s` / `OK (skipped=13)` — §130's
prediction, matched exactly on both twins. `46814130421` (`windows app`, PR) `success`, five jobs, no `Ran N`
line because this workflow prints per-project dot output instead — its record therefore carries no `host_tests`,
which is the honest absence and not a gap in the tool.

**The filing path, proven hosted.** The push twin's `File the guest evidence bundle in the repository`
(job `143235310514`) concluded `success` 05:11:44Z→05:11:54Z and committed `docs/evidence/real-guest/4ad85b77e/`
as `d2366d0` — the first time this session watched the *fixed* job file a bundle through the workflow rather than
being refilled by hand. What this does **not** prove: the retry branch. Nothing raced during that walk, so
`push_attempts` was 1 and `rebased` false; every recovery path below is fixture evidence, and no hosted run has
yet been observed taking the rebase.

**Auditing `push_head()` found three things it could say that were not true.** A branch name the remote lacked was
**created** by the push (`HEAD:refs/heads/<name>` creates what it cannot fast-forward); `already_upstream` was
**inferred** from "the rebase left nothing to push", which is also what a commit that staged nothing produces; and
the recovery would rebase onto **any** new tip, including one that no longer contained the commit the run was
built from. Each is now refused, and each refusal is tested against a real bare `origin` and two clones
(`FilingPushRetryTests`, ten cases), with three of the five mutations caught directly and the blob comparison
recorded as defence in depth because no fixture reaches it without tripping the staging guard first.

**The whole-tree claim audit then caught a second defect, in the same direction.** `build_record` read
annotations with a private guess at their shape — `"Ran "` in the text, or the text *starting* with `OK` — while
`tools/host_tally.py --github` publishes `Ran 1853 tests in 508.048s / OK (skipped=13)` as **one** line, in
`message`, with `body` null. So every record the hosted filing job wrote carried `ran` and no verdict, and the
generated row printed `1853 host tests ?`. The two-annotation fixture hid this because that is not the shape the
API returns. Now `host_tally.published_pair()` undoes the join beside the code that makes it, `build_record` calls
the one parser, and the record keeps the verbatim line, its level, its `.github:2650` location and the job it came
from. Three cases added to `RecordToolTests` (the class holds 14 as of §137, which added a timestamp case), four mutations caught (`U`–`X`).

**Queuing, corrected rather than generalised.** `46813983500` and `46813988526` at `ad7dc3e0f` concluded
`cancelled` with **zero jobs** — despite `cancel-in-progress: false` — while `46813988489`, the `windows app` run
at the same head in a different group, ran to `success`. Read narrowly: the switch protects a job that has a
runner, not a run that is still pending; §129's "waited 7m47s instead of dying" stands as a measurement of that
older in-progress job and not as a property of the setting. **`e2e6deabc`'s bundle stays absent** from
`docs/evidence/real-guest/` (61 directories after the run at `8c70743cd` filed its own bundle twelve seconds into its walk, Entry 108's second half): the artifact
(`15570305901`, 59688 B, `expired=false`) is reachable in metadata but this sandbox may only open
`github.com`/`api.github.com`/`codeload`/`pypi`/`npm`, and the zip host the redirect points at returns an EOF, so
no re-download path exists from here and no `bundle.json` was written by hand to fill the hole.

**Classification of every claim above:** the suite verdicts, job conclusions, durations and the filed bundle are
**hosted, scored**; the three refusals and the annotation fix are **demonstrated locally** (real git, real
fixtures, mutation-checked) and **not hosted** for the recovery branch; the `Ran N` reading of a live run is
**hosted-only** (no local .NET and no local `gh`-equivalent log channel); `PC5.exe` boots a **generic** guest on a
Windows runner, which is supporting infrastructure and not the objective. Ceiling unchanged:
`application-builds (E1)`; no genuine PS5 operating system has executed here.

| Gate | Cases | Verdict, and the mutation that proves it |
|---|---|---|
| `tests/test_completion.py::FilingPushRetryTests` | 12 | passed, against a real bare `origin` and two clones; the four refusals §131 added (ref must exist, `already_upstream` must be compared, no-paths is not a filing, ancestry must hold) each redden a named case when deleted, and the one mutation that survives — deleting only the blob comparison — is recorded as defence in depth rather than as tested behaviour |
| `tests/test_completion.py::RecordToolTests` | 15 | passed; three of them are the annotation channel the shipped tool could not read — the published one-line verdict, the count with no verdict recorded as a `gap`, and `FAILED (failures=2)` keeping its `details` — and every one of the four mutations applied to `build_record`/`published_pair` reddens at least one |
| `tests/test_evidence_bundle.py::CensusTests` | 8 | passed at the head that added it; every mutation §133 lists for this gate reddens a named case here |
| `tests/test_completion.py::TipCarriesFilingTests` | 6 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |
| `tests/test_completion.py::HostedRowOrderTests` | 13 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |
| `tests/test_ci_report.py::SuiteVerdictPairingTests` | 4 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |
| `tests/test_validation.py::SummariseTests` | 4 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |
| `tests/test_validation.py::CountsTests` | 8 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |
| `tests/test_validation.py::ReleaseMetadataTallyTests` | 4 | passed at the head that added it; every mutation §132 lists for this gate reddens a named case here |

## Entry 109 — Current worktree source gates; no hosted result (2026-11-16)

The current local patch bounds both descriptor decoding and LFS-pointer classification, requires one declared byte count,
and adds large-file regressions to the storage-intake contract. It also adds one workflow assertion distinguishing a
normal guest shutdown event from the evidence verdict. The Python source gates passed locally; the C# tests still need
a .NET runner, and no hosted run or generic-guest execution is claimed here.

| Gate | Cases | Host | Result |
|---|---:|---|---|
| `tests/test_pc5_app_structure.py::SystemImageIntakeGateTests` | 5 | `python3`, no .NET | passed locally; pins the 16 KiB descriptor ceiling, required unique byte count, bounded pointer classification, streamed digesting, and the large-payload xUnit regressions alongside the four existing intake contracts |
| `tests/test_completion.py::WorkflowStructureTests` | 8 | `python3`, no .NET | passed locally; pins ordinary graceful-shutdown output at notice level while preserving the evidence judge's error annotation and failing exit path |

## Entry 110 — Selected-engine readiness and lifecycle race source gate (2026-11-16)

The current local patch adds a source gate for the shared selected-engine preflight, its user-facing text/JSON report,
and the operation-specific UI controls. The selected QEMU backend remains record-gated even when the report caller
omits both plan/load arguments. The controls now reflect an in-flight selected-engine probe before the state machine
reaches `Initializing`; closing during that preflight cancels before backend initialization or process creation, and
close-path stop faults are logged rather than escaping the UI event. Focused Python tests pass, including the full
168-case application-structure suite. The C# preflight/session xUnit cases have not been compiled or run; the source
gate establishes no Windows GUI, QEMU guest, or PS5 execution result.

| Gate | Cases | Host | Result |
|---|---:|---|---|
| `tests/test_pc5_app_structure.py::RuntimeReadinessUiSourceTests` | 1 | `python3`, no .NET | passed locally; pins the shared selected-engine probe/status assessment, backend identity and ceiling gates, report files, and in-flight preflight/`Initializing` Start/Stop/Probe controls; C# behavior remains uncompiled |

198 PR runs, 112 push twins and 2 dispatched runs, 312 entries in `record.json`, 28 of them quoting `pc5.selfcheck.result ok` (25 distinct heads) and 36 recording `process created=True` (34 distinct heads)
