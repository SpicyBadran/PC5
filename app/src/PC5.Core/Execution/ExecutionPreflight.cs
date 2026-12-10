using Pc5.Core.Errors;
using Pc5.Core.Lifecycle;

namespace Pc5.Core.Execution;

/// <summary>
/// One non-starting assessment of the selected execution engine. It runs the engine's own bounded host probe and
/// reads its current status, then checks both against the ceiling the engine declared before use. It never
/// initializes an engine, creates a guest process, or promotes a status into a stronger claim.
/// </summary>
public sealed record ExecutionPreflight
{
    public required string BackendId { get; init; }

    public required string BackendDisplayName { get; init; }

    public required string TargetDescription { get; init; }

    public required EvidenceLevel DeclaredMaximumEvidenceLevel { get; init; }

    public required HostSupportResult Support { get; init; }

    public required ExecutionStatus Status { get; init; }

    public DateTimeOffset CapturedAtUtc { get; init; } = DateTimeOffset.UtcNow;

    /// <summary>A probe may report a lower ceiling, but never one higher than the backend's own declaration.</summary>
    public bool ProbeCeilingWithinDeclaration => Support.Ceiling <= DeclaredMaximumEvidenceLevel;

    /// <summary>The engine's current status is checked independently of the probe's advertised ceiling.</summary>
    public bool StatusLevelWithinDeclaration => Status.Level <= DeclaredMaximumEvidenceLevel;

    /// <summary>The status must belong to the exact engine selected by configuration, not a fallback.</summary>
    public bool StatusIdentityMatchesBackend => string.Equals(Status.BackendId, BackendId, StringComparison.Ordinal);

    /// <summary>Only states from which a fresh initialization can legally proceed are eligible.</summary>
    public bool StateAllowsInitialization => Status.State is
        ExecutionState.NotInitialized or ExecutionState.Ready or ExecutionState.Stopped
        or ExecutionState.Failed or ExecutionState.Blocked;

    /// <summary>True only when every preflight gate is satisfied; this permits an attempt, not a claim of success.</summary>
    public bool CanAttemptStart => Support.Supported
                                   && ProbeCeilingWithinDeclaration
                                   && StatusLevelWithinDeclaration
                                   && StatusIdentityMatchesBackend
                                   && StateAllowsInitialization;

    public IReadOnlyList<string> Blockers
    {
        get
        {
            var blockers = new List<string>();
            if (!Support.Supported)
            {
                blockers.Add($"backend probe refused: {Support.Reason}");
            }

            if (!ProbeCeilingWithinDeclaration)
            {
                blockers.Add($"probe ceiling {Support.Ceiling} exceeds declared maximum "
                             + $"{DeclaredMaximumEvidenceLevel}");
            }

            if (!StatusLevelWithinDeclaration)
            {
                blockers.Add($"status level {Status.Level} exceeds declared maximum "
                             + $"{DeclaredMaximumEvidenceLevel}");
            }

            if (!StatusIdentityMatchesBackend)
            {
                blockers.Add($"selected backend id {BackendId} does not match status backend id {Status.BackendId}");
            }

            if (!StateAllowsInitialization)
            {
                blockers.Add($"engine status {Status.State} does not permit a fresh initialization");
            }

            return blockers;
        }
    }

    /// <summary>
    /// Ask the selected engine, then read the status produced by that same engine. The result is a snapshot: no
    /// other backend is substituted, and this method deliberately stops before InitializeAsync or StartAsync.
    /// </summary>
    public static async Task<ExecutionPreflight> CaptureAsync(
        IExecutionEngine engine,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(engine);
        cancellationToken.ThrowIfCancellationRequested();

        // Snapshot the declaration before calling backend code. A probe is evidence from the engine; it must not
        // be allowed to raise the limit against which that same evidence is checked.
        var backendId = engine.Id;
        var displayName = engine.DisplayName;
        var targetDescription = DescribeTarget(engine);
        var declaredMaximumEvidenceLevel = engine.MaximumEvidenceLevel;
        var support = await engine.ProbeAsync(cancellationToken).ConfigureAwait(false);
        var status = await engine.GetStatusAsync(cancellationToken).ConfigureAwait(false);
        return new ExecutionPreflight
        {
            BackendId = backendId,
            BackendDisplayName = displayName,
            TargetDescription = targetDescription,
            DeclaredMaximumEvidenceLevel = declaredMaximumEvidenceLevel,
            Support = support,
            Status = status,
            CapturedAtUtc = DateTimeOffset.UtcNow,
        };
    }

    /// <summary>Use the assessment's measured refusal when the actual lifecycle is about to start.</summary>
    public Pc5Exception? Refusal()
    {
        if (!Support.Supported)
        {
            return new Pc5Exception(
                Pc5ErrorCategory.Capability,
                $"the host cannot run this backend: {Support.Reason}",
                "resolve the exact blocker the selected backend reported; for QEMU, install it or name it in "
                + "emulatorPath, and for an unresolved prior process, clear the orphan and restart PC5 before retrying. PC5 never "
                + "substitutes a different backend and calls it the selected operation");
        }

        if (!ProbeCeilingWithinDeclaration || !StatusLevelWithinDeclaration || !StatusIdentityMatchesBackend)
        {
            return new Pc5Exception(
                Pc5ErrorCategory.Internal,
                $"backend `{BackendId}` violated its declared preflight contract: "
                + string.Join("; ", Blockers),
                "correct the backend's probe/status identity and evidence-ceiling contract before allowing it to "
                + "initialize; PC5 refuses a status that exceeds or misnames the selected engine");
        }

        if (!StateAllowsInitialization)
        {
            return new Pc5Exception(
                Pc5ErrorCategory.InvalidTransition,
                $"backend `{BackendId}` is not ready for a fresh initialization: {Status.State}",
                "finish the active lifecycle or re-probe the configured backend; PC5 will not overlap lifecycles");
        }

        return null;
    }

    private static string DescribeTarget(IExecutionEngine engine) => engine switch
    {
        Pc5TestBackend => "PC5-authored test workload; not a guest and not PS5 execution",
        EmulatedGuestBackend => "generic guest execution only; not PS5 execution",
        UnsupportedBackend unsupported =>
            $"unsupported configured backend `{unsupported.RequestedBackendId}`; no operation is substituted",
        _ => $"target is not classified by backend `{engine.Id}`; no guest kind is inferred",
    };
}
