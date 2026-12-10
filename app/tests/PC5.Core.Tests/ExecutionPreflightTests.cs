using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class ExecutionPreflightTests
{
    [Fact]
    public async Task TheShippedTestBackendPreflightDoesNotInitializeOrStartAWorkload()
    {
        var machine = new ExecutionStateMachine();
        var engine = new Pc5TestBackend(machine, stepDelay: TimeSpan.Zero);

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.True(result.CanAttemptStart);
        Assert.Empty(result.Blockers);
        Assert.Equal(ExecutionState.NotInitialized, result.Status.State);
        Assert.Equal(EvidenceLevel.GenericGuest, result.Support.Ceiling);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, result.Status.Level);
        Assert.Contains("not a guest", result.TargetDescription, StringComparison.Ordinal);
        Assert.Equal(ExecutionState.NotInitialized, machine.Current);
    }

    [Fact]
    public async Task AProbeCannotExceedTheCeilingItsBackendDeclared()
    {
        var engine = new FixedEngine(
            EvidenceLevel.ApplicationBuilds,
            new HostSupportResult(true, "synthetic support", EvidenceLevel.GenuineOsBoots),
            EvidenceLevel.ApplicationBuilds);

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.False(result.ProbeCeilingWithinDeclaration);
        Assert.False(result.CanAttemptStart);
        Assert.Contains(result.Blockers, item => item.Contains("exceeds declared maximum", StringComparison.Ordinal));
        Assert.Contains("violated its declared preflight contract", result.Refusal()!.Message, StringComparison.Ordinal);
        Assert.Empty(engine.LifecycleCalls);
    }

    [Fact]
    public async Task AStatusCannotExceedTheCeilingItsBackendDeclared()
    {
        var engine = new FixedEngine(
            EvidenceLevel.GenericGuest,
            new HostSupportResult(true, "synthetic support", EvidenceLevel.GenericGuest),
            EvidenceLevel.GenuineOsBoots);

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.False(result.StatusLevelWithinDeclaration);
        Assert.False(result.CanAttemptStart);
        Assert.Contains(result.Blockers, item => item.Contains("status level", StringComparison.Ordinal));
        Assert.Equal(EvidenceLevel.GenuineOsBoots, result.Status.Level);
    }

    [Fact]
    public async Task TheDeclaredCeilingIsSnapshottedBeforeTheProbeRuns()
    {
        var engine = new FixedEngine(
            EvidenceLevel.ApplicationBuilds,
            new HostSupportResult(true, "synthetic support", EvidenceLevel.GenuineOsBoots),
            EvidenceLevel.ApplicationBuilds,
            maximumAfterProbe: EvidenceLevel.GenuineOsBoots);

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.Equal(EvidenceLevel.ApplicationBuilds, result.DeclaredMaximumEvidenceLevel);
        Assert.False(result.ProbeCeilingWithinDeclaration);
        Assert.False(result.CanAttemptStart);
    }

    [Fact]
    public async Task AStatusForADifferentBackendCannotPassPreflight()
    {
        var engine = new FixedEngine(
            EvidenceLevel.ApplicationBuilds,
            new HostSupportResult(true, "synthetic support", EvidenceLevel.ApplicationBuilds),
            EvidenceLevel.ApplicationBuilds,
            statusBackendId: "unselected-engine");

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.False(result.StatusIdentityMatchesBackend);
        Assert.False(result.CanAttemptStart);
        Assert.Contains(result.Blockers, item => item.Contains("does not match status backend id", StringComparison.Ordinal));
    }

    [Fact]
    public async Task AnActiveLifecycleIsNotReportedAsStartable()
    {
        var machine = new ExecutionStateMachine();
        machine.MoveTo(ExecutionState.Initializing, "fixture initialized");
        machine.MoveTo(ExecutionState.Ready, "fixture ready");
        machine.MoveTo(ExecutionState.Starting, "fixture start in progress");
        var engine = new FixedEngine(
            EvidenceLevel.ApplicationBuilds,
            new HostSupportResult(true, "synthetic support", EvidenceLevel.ApplicationBuilds),
            EvidenceLevel.ApplicationBuilds,
            machine);

        var result = await ExecutionPreflight.CaptureAsync(engine);

        Assert.False(result.StateAllowsInitialization);
        Assert.False(result.CanAttemptStart);
        Assert.Contains(result.Blockers, item => item.Contains("Starting", StringComparison.Ordinal));
    }

    private sealed class FixedEngine(
        EvidenceLevel declaredCeiling,
        HostSupportResult support,
        EvidenceLevel statusLevel,
        ExecutionStateMachine? machine = null,
        EvidenceLevel? maximumAfterProbe = null,
        string? statusBackendId = null) : IExecutionEngine
    {
        private readonly ExecutionStateMachine state = machine ?? new ExecutionStateMachine();
        private EvidenceLevel maximum = declaredCeiling;

        public string Id => "preflight-fixture";

        public string DisplayName => "preflight test double";

        public EvidenceLevel MaximumEvidenceLevel => maximum;

        public List<string> LifecycleCalls { get; } = new();

        public Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (maximumAfterProbe is { } replacement)
            {
                maximum = replacement;
            }

            return Task.FromResult(support);
        }

        public Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return Task.FromResult(new ExecutionStatus
            {
                State = state.Current,
                Guest = GuestKind.None,
                Level = statusLevel,
                BackendId = statusBackendId ?? Id,
                Detail = "synthetic status for the preflight contract tests",
            });
        }

        public Task InitializeAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken = default)
        {
            LifecycleCalls.Add("initialize");
            throw new NotSupportedException("preflight must not initialize the engine");
        }

        public Task StartAsync(CancellationToken cancellationToken = default)
        {
            LifecycleCalls.Add("start");
            throw new NotSupportedException("preflight must not start the engine");
        }

        public Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("preflight must not pause the engine");

        public Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("preflight must not resume the engine");

        public Task StopAsync(CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("preflight must not stop the engine");
    }
}
