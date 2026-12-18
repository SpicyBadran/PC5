# Windows 11 launch failure — owner-reported evidence

## Artifact identity

- Workflow: [windows app run 49261070118](https://github.com/SpicyBadran/PC5/actions/runs/49261070118)
- Artifact name: `pc5-windows-test-build`
- Source commit: `ccf5af293a925e1348f7c2f675b701f17eee9f40`
- Artifact validity: **rejected for interactive testing** after the owner reproduced a startup crash; this is a record of the failed build, not a release candidate.

## Observation supplied by the Windows 11 tester

The process wrote the PC5 startup log, then exited before presenting a usable window. The log reports:

- `app.001`: PC5 launched and settings were read.
- `app.003`: initialization failed with `Microsoft.UI.Xaml.Markup.XamlParseException: XAML parsing failed.`
- Stack: `MainWindow.InitializeComponent()` → `MainWindow` constructor → `App.OnLaunched()`.
- Process exit code reported by PowerShell: `-1073741189` (`0xC000027B`).

Windows Error Reporting, on Windows build `10.0.26100.9711`, independently reported repeated Application Error 1000 / WER 1001 events:

- PC5 version `0.3.0.0`.
- Faulting module `Microsoft.UI.Xaml.dll`, version `3.1.6.0`.
- Exception code `0xC000027B`, fault offset `0x0000000000009125`.
- WER problem signature includes `0x802B000A`.

The exact XAML element/resource responsible is **not identified by this evidence**. The report establishes a repeatable failure while loading the main window's compiled XAML, not a missing .NET or Windows App Runtime dependency. The executable and companion runtime were present: PC5 created its own log before the fault.

## Follow-up run on the candidate

The candidate commit `3ba3af5be502d5ea70898e66675bdb750876f5e0` was exercised by [windows app run 50400236963](https://github.com/SpicyBadran/PC5/actions/runs/50400236963). The self-contained executable built and was hashed, and the checked-in PowerShell smoke script parsed. The WinUI window initialization smoke then failed; the required `pc5-windows-test-build` artifact upload was skipped. The runner did upload `pc5-app-windows` diagnostics, but its signed artifact download and the step log were not accessible from the sandbox, so this record does not identify the smoke exception. The separate project-validation job reported 303/304 tests with one failure; annotations do not name it. The Windows app job's separate core test reported 304/304 passed. These are not an overall green Windows validation result.

## Investigation and current status

- `App.xaml` uses the standard WinUI `XamlControlsResources` merge.
- The project pins `Microsoft.WindowsAppSDK` 1.6.2, corresponding to `Microsoft.UI.Xaml.dll` 3.1.6.0. The pinned WinUI source includes `BodyTextBlockStyle`, `SubtitleTextBlockStyle`, `CardStrokeColorDefaultBrush`, and `CardBackgroundFillColorDefaultBrush` in its resource definitions ([text styles](https://github.com/microsoft/microsoft-ui-xaml/blob/winui3/release/1.6.2/src/controls/dev/CommonStyles/TextBlock_themeresources.xaml), [common theme resources](https://github.com/microsoft/microsoft-ui-xaml/blob/winui3/release/1.6.2/src/controls/dev/CommonStyles/Common_themeresources_any.xaml)). Therefore a missing key is not established as the root cause.
- The candidate `MainWindow.xaml` simplification remains an **unverified hypothesis**, not a declared fix.
- Commit `3ba3af5be502d5ea70898e66675bdb750876f5e0` added `--ui-smoke-test`, PowerShell parser validation, and startup failure logging for HRESULT and parser line/resource context when WinUI exposes it.
- Exact-SHA Windows workflow run [50400236963](https://github.com/SpicyBadran/PC5/actions/runs/50400236963) built and packaged `PC5.exe` (SHA-256 `35200BC35431624F9946D6390B3537C9042E4E992ED0601908D17C3C597EDF30`) and parsed the smoke script, but **the WinUI window initialization smoke failed**. Therefore the `pc5-windows-test-build` publication step was skipped; this is not a replacement test artifact. The workflow did upload `pc5-app-windows` diagnostics. The detailed Actions log/artifact download was not retrievable in the sandbox, so the smoke failure's specific exception or log cause is not established here.
- A separate Windows project-validation job in the same run reported 303/304 tests passed (one failed; exact case not available in the annotations). The Windows app job's own core test step separately reported 304/304. Do not conflate those results or claim the extra validation gate passed.
- The CI smoke was intended to distinguish runtime window initialization from the headless self-check, but the exact failure has not yet been diagnosed. If it passes in a future run, its ceiling is still only window construction/activation and orderly queued close; it cannot prove a person saw, focused, resized, or interacted with the window.

No genuine PlayStation 5 system software was involved or executed.
