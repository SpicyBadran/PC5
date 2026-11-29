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
            Check("engine-is-the-shipped-backend", engine.Id == Pc5TestBackendId,
                $"id={engine.Id} display='{engine.DisplayName}'");
            // A ceiling is a limit and a claim is a result, so both are checked here and neither is
            // inferred from the other. M24 requires the shipped backend to *declare* generic-guest; EXP-BE
            // is what made the *status* stop handing that level out for a tick loop, and a self-check that
            // tested only the declaration would pass on code that overstates itself.
            Check("ceiling-declared-before-use", engine.MaximumEvidenceLevel == EvidenceLevel.GenericGuest,
                $"declared {engine.MaximumEvidenceLevel}");

            var support = await engine.ProbeAsync(cancellation).ConfigureAwait(false);
            Check("probe-ceiling-is-honest", support.Ceiling == EvidenceLevel.GenericGuest,
                $"supported={support.Supported} ceiling={support.Ceiling} reason='{support.Reason}'");

            var status = await engine.GetStatusAsync(cancellation).ConfigureAwait(false);
            Check("status-carries-its-own-claim",
                status.State == ExecutionState.NotInitialized && status.Level == EvidenceLevel.ApplicationBuilds,
                // The ceiling is E2 and the earned level is E1 in the same breath: that difference is
                // what `ceiling-is-a-limit-not-a-claim` below exists to keep from being collapsed again.

                $"state={status.State} level={status.Level} claim='{status.AllowableClaim()}'");
            Check("ceiling-is-a-limit-not-a-claim",
                engine.MaximumEvidenceLevel == EvidenceLevel.GenericGuest
                && status.Level == EvidenceLevel.ApplicationBuilds,
                $"declared ceiling={engine.MaximumEvidenceLevel} earned level={status.Level}");

            Check("no-guest-was-started", status.State == ExecutionState.NotInitialized,
                $"the lifecycle is still {status.State}; a self-check that moved it would be reporting on itself");

            // M24's capability line, asserted on the real Windows probe rather than on a fixture: a
            // row that has not been measured has to read `unknown`, has to carry both of its sentences,
            // and must not be rendered as support. These strings are the report's own format, taken
            // from HostCapabilityReport.ToText, so a rewording there fails here — which is the point.
            var probe = host.Services.Resolve<IHostCapabilityProbe>();
            var capabilities = await probe.DetectAsync(cancellation).ConfigureAwait(false);
            var text = HostCapabilityReport.ToText(capabilities);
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
