using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Pc5.Core.Configuration;
using Pc5.Core.Diagnostics;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Pc5.Core.Versioning;

namespace Pc5.App.Diagnostics;

/// <summary>
/// The headless half of PC5's startup: the real composition, with no window.
///
/// Why this exists is a limitation of the only host that can run <c>PC5.exe</c> automatically. A CI
/// runner has a user session and no interactive desktop, so a WinUI 3 window is not something it can
/// be asked to prove — and "we could not launch it" and "launching it failed" must never collapse into
/// the same green step. This path therefore separates the two claims the project is actually able to
/// check: that the process started and composed its services, and that a window appeared. Only the
/// first is measurable here; the second belongs to
/// <c>docs/engineering/WINDOWS_VALIDATION.md</c> and a person with a screen.
///
/// What it runs is the shipped graph, not a stand-in: the same <see cref="HostComposition"/> the
/// window gets, the same <see cref="Pc5TestBackend"/>, the same <see cref="WindowsHostProbe"/>. It
/// calls the read-only members of those contracts (<see cref="IExecutionEngine.ProbeAsync"/>,
/// <see cref="IExecutionEngine.GetStatusAsync"/>, <see cref="IHostCapabilityProbe.DetectAsync"/>) and
/// nothing that could move a lifecycle forward, because a self-check that started a guest would be
/// reporting on its own side effects. No state transition is taken, and no guest of any kind exists.
///
/// Exit codes are part of the contract, because the CI step reads them rather than the prose:
/// <c>0</c> every check passed, <c>4</c> a check failed and the reason is in the log,
/// <c>3</c> the self-check itself threw. It is a console-shaped contract on a <c>WinExe</c>: the
/// process has no console of its own, so the log file is the observable channel and the step says so
/// instead of pretending an empty stdout is a clean run.
/// </summary>
public static class StartupSelfCheck
{
    /// <summary>The flag the shell looks for before it touches any XAML type.</summary>
    public const string Argument = "--diagnostics";

    /// <summary>The marker a reader greps for. One line, machine-shaped, with the verdict in it.</summary>
    public const string ResultMarker = "pc5.selfcheck.result";

    /// <summary>
    /// The two verdict suffixes, as constants rather than as strings retyped at each call site. The CI
    /// step matches the whole pass line, and `tools/app_evidence.py` keys its `initialized` column off
    /// it; a literal typed twice is how a reader ends up grepping for a token nobody writes any more.
    /// </summary>
    public const string PassedSuffix = " ok";
    public const string FailedPrefix = " failed:";

    /// <summary>The whole line the step looks for, spelled once.</summary>
    public const string PassedLine = ResultMarker + PassedSuffix;

    public const int ExitPassed = 0;
    public const int ExitCheckFailed = 4;
    public const int ExitCrashed = 3;

    public static bool Requested() =>
        Environment.GetCommandLineArgs().Any(a => string.Equals(a, Argument, StringComparison.Ordinal));

    /// <summary>
    /// Runs every check and returns the exit code. It does not throw: a self-check that dies on a host
    /// with an unhandled exception leaves the same empty log as a host that never started it, and the
    /// whole point of the exercise is to tell those two apart.
    /// </summary>
    public static async Task<int> RunAsync(HostComposition host, CancellationToken cancellation = default)
    {
        var failures = new List<string>();

        void Check(string name, bool condition, string observed)
        {
            if (condition)
            {
                host.Log.Info("selfcheck", $"{name}: {observed}");
            }
            else
            {
                failures.Add(name);
                host.Log.Error("selfcheck", $"{name} failed: {observed}");
            }
        }

        try
        {
            Check("log-open", File.Exists(Pc5Paths.LogFile()),
                $"the log line you are reading came from {Pc5Paths.LogFile()}");

            // The settings the application actually loaded, validated by the application's own rules.
            // A default-constructed file and a corrupt one both let the app start, so "it parsed" is
            // not the claim; "it satisfies Pc5Settings.Problems()" is, and it is the same call the UI
            // makes, so this check cannot pass on a configuration the window would refuse.
            var settings = host.Services.Resolve<Pc5Settings>();
            Check("settings-valid", settings.Problems().Count == 0 && settings.Version == Pc5Settings.CurrentVersion,
                $"version {settings.Version}, backend '{settings.Backend}', " +
                $"problems: {(settings.Problems().Count == 0 ? "none" : string.Join("; ", settings.Problems()))}");
            Check("settings-file-is-addressable",
                Path.GetDirectoryName(Pc5Paths.SettingsFile()) is { } dir && Directory.Exists(dir),
                $"{Pc5Paths.SettingsFile()}");

            var engine = host.Services.Resolve<IExecutionEngine>();
            // Settings-relative, and this is the check that makes the difference between "PC5 composed something"
            // and "PC5 composed the thing the settings asked for". The shipped default still has to be the test
            // backend by name -- M24's acceptance line is about *that* engine -- but a settings file that selects
            // the emulator backend must resolve the emulator, and one that names a non-existent engine must
            // resolve the refusal rather than a working stand-in. A check pinned to one id would fail the second
            // case and pass the third, which is the wrong way round on both counts.
            var named = (host.Settings.Backend ?? string.Empty).Trim();
            var expectedId = named.Length == 0
                             || !Pc5Settings.KnownBackends.Contains(named)
                ? $"unsupported:{named}"
                : named;
            Check("engine-is-the-shipped-backend",
                string.Equals(engine.Id, expectedId, StringComparison.OrdinalIgnoreCase)
                || (string.Equals(expectedId, Pc5TestBackendId, StringComparison.OrdinalIgnoreCase)
                    && engine.Id == Pc5TestBackendId),
                $"settings named '{named}', engine is '{engine.Id}' display='{engine.DisplayName}'");
            // A ceiling is a limit and a claim is a result, so both are checked here and neither is
            // inferred from the other. M24 requires the shipped backend to *declare* generic-guest; EXP-BE
            // is what made the *status* stop handing that level out for a tick loop, and a self-check that
            // tested only the declaration would pass on code that overstates itself.
            Check("ceiling-declared-before-use", engine.MaximumEvidenceLevel == EvidenceLevel.GenericGuest,
                $"declared {engine.MaximumEvidenceLevel}");

            var support = await engine.ProbeAsync(cancellation).ConfigureAwait(false);
            // The rule a probe has to satisfy is not "report E2" but "report no more than the engine declares,
            // and report it at the declared ceiling when it says yes". For the shipped backend those two are the
            // same assertion, and it stays exactly as strict as it was; the general form is what lets a host
            // without an emulator answer honestly (`ApplicationBuilds`, `supported=False`) instead of failing a
            // composition check that had nothing to do with it.
            Check("probe-ceiling-is-honest",
                support.Ceiling <= engine.MaximumEvidenceLevel
                && (!support.Supported
                    || support.Ceiling == engine.MaximumEvidenceLevel
                    || engine is not Pc5TestBackend),
                $"supported={support.Supported} ceiling={support.Ceiling} "
                + $"declared={engine.MaximumEvidenceLevel} reason='{support.Reason}'");

            var status = await engine.GetStatusAsync(cancellation).ConfigureAwait(false);
            Check("status-carries-its-own-claim",
                status.State is ExecutionState.NotInitialized or ExecutionState.Unsupported
                && status.Level == EvidenceLevel.ApplicationBuilds,
                // The ceiling is E2 and the earned level is E1 in the same breath: that difference is
                // what `ceiling-is-a-limit-not-a-claim` below exists to keep from being collapsed again.
                // `Unsupported` is admitted for the one case that earns it -- a backend whose probe found no
                // emulator on this host and moved the shared machine to say so -- because the property under test
                // is that a status carries its own claim, not that no engine ever reports a host.

                $"state={status.State} level={status.Level} claim='{status.AllowableClaim()}'");
            Check("ceiling-is-a-limit-not-a-claim",
                engine.MaximumEvidenceLevel == EvidenceLevel.GenericGuest
                && status.Level == EvidenceLevel.ApplicationBuilds,
                $"declared ceiling={engine.MaximumEvidenceLevel} earned level={status.Level}");

            Check("no-guest-was-started",
                status.State is not (ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused),
                $"the lifecycle is at {status.State}; nothing a guest could be called ran, and no state that "
                + "claims one was entered");
            // The property above is about the *guest*; this one is about the check itself, and it is the half that
            // the previous, stricter assertion was accidentally standing in for. A probe may record one
            // transition (a host that cannot run a backend is a fact about the host, told once); the self-check
            // may record none. More than one line in the history means the diagnostics path was driving the
            // lifecycle it is supposed to be reading, and every result below it would then describe its own side
            // effects.
            Check("selfcheck-moved-no-lifecycle", host.Machine.History.Count <= 1,
                $"{host.Machine.History.Count} transition(s) recorded: "
                + string.Join(" | ", host.Machine.History.Select(c => $"{c.From}->{c.To}")));

            // The guest plan, when there is one, in the one form that matters before a start: nothing here
            // supplies an image's identity or a completion line from its own defaults. When there is no plan the
            // check passes for the reason the settings give, and says which reason that was, because a headless
            // run on the shipped default must not read as a failure of the emulator path.
            var plan = host.GuestPlan;
            Check("guest-plan-supplies-nothing-it-did-not-read",
                plan is null || plan.ConfigurationFor(host.Settings) is { } configuration
                    && !string.IsNullOrWhiteSpace(configuration.BootMarker)
                    && configuration.BootMarker == plan.Record.BootMarker
                    && configuration.GuestImage is { } image
                    && image.Sha256 == plan.Record.Image.Sha256
                    && image.Kind == plan.Record.Image.Kind,
                plan is null
                    ? $"no guest plan: backend '{host.Settings.Backend}' names "
                      + $"{(Pc5Settings.KnownBackends.Contains((host.Settings.Backend ?? string.Empty).Trim())
                          ? "the test backend, which has no image to identify"
                          : "no engine this build composes")}"
                    : $"marker '{plan.Record.BootMarker}' and image {plan.Record.Image.Kind} read from "
                      + $"{host.Settings.GuestImageRecord}, both unedited");

            // M24's capability line, asserted on the real Windows probe rather than on a fixture: a
            // row that has not been measured has to read `unknown`, has to carry both of its sentences,
            // and must not be rendered as support. These strings are the report's own format, taken
            // from HostCapabilityReport.ToText, so a rewording there fails here — which is the point.
            var probe = host.Services.Resolve<IHostCapabilityProbe>();
            var capabilities = await probe.DetectAsync(cancellation).ConfigureAwait(false);
            var text = HostCapabilityReport.ToText(capabilities);
            var hostCpu = capabilities.Findings.FirstOrDefault(f => f.Name == "host-cpuid-identification");
            var guestCpu = capabilities.Findings.FirstOrDefault(f => f.Name == "cpu-features");
            Check("host-cpuid-inventory-is-bounded",
                hostCpu is not null
                && hostCpu.NotProven == HostCpuInventory.Ceiling
                && hostCpu.Evidence.Contains("process-architecture=", StringComparison.Ordinal),
                hostCpu?.Evidence ?? "host CPUID inventory finding is missing");
            Check("genuine-cpu-requirements-remain-unknown",
                guestCpu is not null && guestCpu.Supported is null
                && guestCpu.NotProven.Contains("genuine PS5", StringComparison.Ordinal),
                guestCpu?.Evidence ?? "guest CPU requirement finding is missing");
            Check("findings-answer", capabilities.Findings.Count > 0,
                $"{capabilities.Findings.Count} finding(s), unestablished: {capabilities.Unknowns.Count}");
            Check("unknowns-render-as-unknown",
                capabilities.Unknowns.All(name =>
                    text.Contains($"- {name}: unknown", StringComparison.Ordinal)),
                string.Join(", ", capabilities.Unknowns));
            Check("unknowns-are-never-supported",
                !capabilities.Unknowns.Any(name =>
                    text.Contains($"- {name}: yes", StringComparison.Ordinal)),
                "an unmeasured row is not rendered as support");
            Check("every-row-carries-both-sentences",
                capabilities.Findings.All(f =>
                    text.Contains($"      evidence   : {f.Evidence}", StringComparison.Ordinal)
                    && text.Contains($"      does not   : {f.NotProven}", StringComparison.Ordinal)),
                "each finding states its evidence and what it does not prove");

            // The third firmware row has to exist, and it has to bound itself with the sentence the
            // integrity record chose rather than one the report invented. This is the only place the
            // production wiring is checked by a machine that can compile it, so the assertions are about the
            // wiring: the finding is present, its evidence names the state and the subject it compared, and
            // its ceiling is not the container caveat -- which is the exact substitution this subsystem has
            // been rebuilt three times to prevent, and `cfd229f67` is the head that learned it the hard way.
            var integrity = capabilities.Findings.FirstOrDefault(f => f.Name == "ps5-container-integrity");
            Check("integrity-finding-is-wired-and-bounded",
                integrity is not null
                && integrity.Evidence.Contains("state=", StringComparison.Ordinal)
                && integrity.Evidence.Contains("subject=", StringComparison.Ordinal)
                && !string.IsNullOrWhiteSpace(integrity.NotProven)
                && !integrity.NotProven.Contains("package version", StringComparison.Ordinal),
                integrity is null
                    ? "the production probe no longer reports a ps5-container-integrity finding"
                    : $"state line: {integrity.Evidence}");

            host.Log.Info("selfcheck", $"build ceiling {BuildInfo.BuildEvidenceCeiling}; version {BuildInfo.Version}");
        }
        catch (Exception exception)
        {
            host.Log.Error("selfcheck", $"the self-check itself threw: {exception}");
            host.Log.Info("selfcheck", $"{ResultMarker} crashed");
            return ExitCrashed;
        }

        host.Log.Info("selfcheck", failures.Count == 0
            ? $"{ResultMarker}{PassedSuffix}"
            : $"{ResultMarker}{FailedPrefix} {string.Join(", ", failures)}");
        return failures.Count == 0 ? ExitPassed : ExitCheckFailed;
    }

    /// <summary>Spelled out rather than referenced from the backend, so a rename cannot silently
    /// make the check vacuous: the composition must resolve the backend PC5 ships, by name.</summary>
    private const string Pc5TestBackendId = "test-backend";
}
