using Pc5.Core.Errors;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Pc5.Core.Versioning;
using Xunit;

namespace Pc5.Core.Tests;

public class TestBackendLifecycleTests
{
    private static ExecutionConfiguration Config(string label = "unit-test-workload") => new()
    {
        BackendId = "test-backend",
        GuestMemoryMiB = 256,
        GuestProcessors = 1,
        Label = label,
    };

    [Fact]
    public async Task AFullLifecycleEndsStoppedAndNeverClaimsAGuest()
    {
        var machine = new ExecutionStateMachine();
        var log = new MemoryLog();
        var backend = new Pc5TestBackend(machine, log, stepDelay: TimeSpan.Zero);

        await backend.InitializeAsync(Config());
        await backend.StartAsync();
        var running = await backend.GetStatusAsync();
        await backend.StopAsync();

        Assert.Equal(ExecutionState.Stopped, machine.Current);
        Assert.Equal(GuestKind.TestWorkload, running.Guest);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, running.Level);
        // The workload no longer gets to print the E2 sentence at all: a running test backend may
        // support exactly the E1 claim, and that is what this assertion now holds it to.
        Assert.Equal("the PC5 application exists; no guest has been started", running.AllowableClaim());
        Assert.DoesNotContain("a generic guest ran", running.AllowableClaim(), StringComparison.Ordinal);
        // The E1 claim sentence is about the application existing and says nothing about a PlayStation,
        // which is exactly the point of the level: only E2's sentence has "not PS5" in it, and this
        // backend cannot reach E2. The wording a reader of the window sees is in the detail and the
        // display name, so that is where the assertion looks. Run 46309489963 failed here for asking a
        // claim string to carry a sentence from a rung the backend never earned.
        Assert.Contains("not PS5", running.Detail, StringComparison.Ordinal);
        Assert.Contains("not PS5", backend.DisplayName, StringComparison.Ordinal);
        Assert.True(log.Contains("test workload running"));
    }

    [Fact]
    public async Task TheSameComposedBackendCanRunTwoLifecycleAttempts()
    {
        var machine = new ExecutionStateMachine();
        var backend = new Pc5TestBackend(machine, null, stepDelay: TimeSpan.Zero);

        for (var attempt = 0; attempt < 2; attempt++)
        {
            await backend.InitializeAsync(Config($"repeat-{attempt}"));
            await backend.StartAsync();
            Assert.Equal(ExecutionState.Running, machine.Current);
            await backend.StopAsync();
            Assert.Equal(ExecutionState.Stopped, machine.Current);
        }

        Assert.Equal(2, machine.History.Count(change => change.To == ExecutionState.Running));
        Assert.Equal(2, machine.History.Count(change => change.To == ExecutionState.Stopped));
    }

    [Fact]
    public async Task AStoppedBackendReportsNoGuestAtAll()
    {
        var backend = new Pc5TestBackend(new ExecutionStateMachine(), null, TimeSpan.Zero);
        await backend.InitializeAsync(Config());
        var status = await backend.GetStatusAsync();

        Assert.Equal(GuestKind.None, status.Guest);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, status.Level);
        Assert.Equal("the PC5 application exists; no guest has been started", status.AllowableClaim());
    }

    [Fact]
    public async Task StartingBeforeInitializingIsRefusedAndSaysWhatToCall()
    {
        var backend = new Pc5TestBackend(new ExecutionStateMachine(), null, TimeSpan.Zero);
        var error = await Assert.ThrowsAsync<Pc5Exception>(() => backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.InvalidTransition, error.Category);
        Assert.Contains("InitializeAsync", error.NextStep, StringComparison.Ordinal);
    }

    [Fact]
    public async Task AnInjectedFailureAtStartLeavesTheMachineFailedNotStopped()
    {
        var machine = new ExecutionStateMachine();
        var backend = new Pc5TestBackend(machine, null, TimeSpan.Zero, TestFailurePoint.Start);
        await backend.InitializeAsync(Config());

        await Assert.ThrowsAsync<Pc5Exception>(() => backend.StartAsync());

        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.DoesNotContain(machine.History, change => change.To == ExecutionState.Stopped);
    }

    [Fact]
    public async Task CancellationDuringStartFailsTheLifecycleAndPropagates()
    {
        var machine = new ExecutionStateMachine();
        var backend = new Pc5TestBackend(machine, null, TimeSpan.FromMilliseconds(50));
        await backend.InitializeAsync(Config());
        using var timeout = new CancellationTokenSource(TimeSpan.FromMilliseconds(2));

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => backend.StartAsync(timeout.Token));
        Assert.Equal(ExecutionState.Failed, machine.Current);
    }

    [Fact]
    public async Task PauseAndResumeRequireTheHandleThePauseReturned()
    {
        var backend = new Pc5TestBackend(new ExecutionStateMachine(), null, TimeSpan.Zero);
        await backend.InitializeAsync(Config());
        await backend.StartAsync();

        var handle = await backend.PauseAsync();
        var status = await backend.GetStatusAsync();
        Assert.Equal(ExecutionState.Paused, status.State);

        await Assert.ThrowsAsync<Pc5Exception>(() => backend.ResumeAsync(new PauseHandle(Guid.NewGuid())));
        await backend.ResumeAsync(handle);
        Assert.Equal(ExecutionState.Running, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task TheWorkloadOnlyAdvancesWhileRunning()
    {
        var backend = new Pc5TestBackend(new ExecutionStateMachine(), null, TimeSpan.Zero);
        await backend.InitializeAsync(Config());

        Assert.Throws<Pc5Exception>(() => backend.AdvanceWorkload());
        await backend.StartAsync();
        Assert.Equal(3, backend.AdvanceWorkload(3));
        await backend.StopAsync();
        Assert.Throws<Pc5Exception>(() => backend.AdvanceWorkload());
    }

    [Fact]
    public async Task TheBackendDeclaresItsOwnCeilingBeforeAnyoneAsks()
    {
        var backend = new Pc5TestBackend(new ExecutionStateMachine(), null, TimeSpan.Zero);
        var support = await backend.ProbeAsync();

        Assert.True(support.Supported);
        // M24's line, kept exactly: the declaration is the ceiling, and the ceiling is generic-guest.
        Assert.Equal(EvidenceLevel.GenericGuest, support.Ceiling);
        Assert.Equal(EvidenceLevel.GenericGuest, backend.MaximumEvidenceLevel);
        Assert.True(backend.MaximumEvidenceLevel < EvidenceLevel.GenuineOsBoots);
        // EXP-BF's line, added beside it rather than instead of it: a ceiling is not a claim, and the
        // level this backend has earned for a running workload sits below the rung it is capped at.
        await backend.InitializeAsync(Config());
        await backend.StartAsync();
        var earned = await backend.GetStatusAsync();
        Assert.Equal(EvidenceLevel.ApplicationBuilds, earned.Level);
        Assert.True(earned.Level < backend.MaximumEvidenceLevel);
        Assert.True(backend.MaximumEvidenceLevel < EvidenceLevel.GenuineOsBoots);
    }

    [Fact]
    public void TheBuildCarriesAPublicCeilingAndATruthStatement()
    {
        Assert.Equal(EvidenceLevel.ApplicationBuilds, BuildInfo.BuildEvidenceCeiling);
        Assert.Contains("has not been demonstrated", BuildInfo.TruthStatement, StringComparison.Ordinal);
        Assert.StartsWith("PC5 ", BuildInfo.Describe(), StringComparison.Ordinal);
    }
}
