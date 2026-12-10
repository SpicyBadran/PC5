using System.Diagnostics;
using System.Text.Json;
using Pc5.Core.Configuration;
using Pc5.Core.Errors;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Xunit;

namespace Pc5.Core.Tests;

[CollectionDefinition("GuestSession report isolation", DisableParallelization = true)]
public sealed class GuestSessionReportIsolation
{
    public const string Name = "GuestSession report isolation";
}

[Collection(GuestSessionReportIsolation.Name)]
public sealed class GuestSessionTests : IDisposable
{
    private readonly string reportRoot = Path.Combine(
        Path.GetTempPath(), "pc5-guest-session-tests-" + Guid.NewGuid().ToString("N"));
    private readonly string? previousHome = Environment.GetEnvironmentVariable("PC5_HOME");

    public GuestSessionTests()
    {
        Directory.CreateDirectory(reportRoot);
        Environment.SetEnvironmentVariable("PC5_HOME", reportRoot);
    }

    public void Dispose()
    {
        Environment.SetEnvironmentVariable("PC5_HOME", previousHome);
        try
        {
            Directory.Delete(reportRoot, recursive: true);
        }
        catch (IOException)
        {
            // Test cleanup must not turn a correct lifecycle into a failure of the reports directory.
        }
    }

    [Fact]
    public async Task RunRecordsTheObservedBootAndTheStoppedStatusSeparately()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        var log = new MemoryLog();
        using var session = Session(engine, machine, log);

        var outcome = await session.RunAsync(TimeSpan.Zero);

        Assert.Equal(GuestSession.OutcomeBooted, outcome.Outcome);
        Assert.True(outcome.ObservedBoot);
        Assert.True(outcome.TeardownCompleted);
        Assert.Equal(ExecutionState.Running, outcome.Status.State);
        Assert.Equal(ExecutionState.Stopped, outcome.FinalStatus.State);
        Assert.Equal(ExecutionState.Stopped, session.State);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(new[] { "probe", "status", "initialize", "start-enter", "start-running", "status", "stop-enter", "stop-exit", "status" },
            engine.Calls);

        using var record = ReadSingleRecord();
        var root = record.RootElement;
        Assert.Equal(GuestSession.OutcomeBooted, root.GetProperty("outcome").GetString());
        Assert.True(root.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", root.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", root.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task ABackendThatAdvertisesPastItsDeclaredCeilingCannotInitializeOrStart()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine)
        {
            AdvertisedProbeCeiling = EvidenceLevel.GenuineOsBoots,
        };
        using var session = Session(engine, machine);

        var refusal = await Assert.ThrowsAsync<Pc5Exception>(async () => await session.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Internal, refusal.Category);
        Assert.Contains("violated its declared preflight contract", refusal.Message, StringComparison.Ordinal);
        Assert.DoesNotContain("initialize", engine.Calls);
        Assert.DoesNotContain("start-enter", engine.Calls);
        Assert.Equal(ExecutionState.NotInitialized, machine.Current);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, session.LastStatus?.Level);
    }

    [Fact]
    public async Task AnInitializationExceptionCannotLeaveTheSharedStateMachineStuckInitializing()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { ThrowFromInitialize = true };
        using var session = Session(engine, machine);

        var failure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());

        Assert.Contains("injected initialization failure", failure.Message, StringComparison.Ordinal);
        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Equal(ExecutionState.Failed, session.LastStatus?.State);
        Assert.DoesNotContain("start-enter", engine.Calls);
    }

    [Fact]
    public async Task NonActiveStartFailuresDoNotStopTheEngineOrStrandTheSession()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { ThrowBeforeStartTransition = true };
        using var session = Session(engine, machine);

        var readyFailure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());

        Assert.Contains("injected failure before Starting", readyFailure.Message, StringComparison.Ordinal);
        Assert.Equal(ExecutionState.Ready, machine.Current);
        Assert.Equal(0, engine.StopCallCount);
        Assert.Equal(ExecutionState.Ready, session.LastStatus?.State);

        engine.ThrowBeforeStartTransition = false;
        engine.FailAfterStartingTransition = true;
        var failedFailure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());

        Assert.Contains("injected failure after Failed", failedFailure.Message, StringComparison.Ordinal);
        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Equal(0, engine.StopCallCount);
        Assert.Equal(ExecutionState.Failed, session.LastStatus?.State);

        var failedPaths = Directory.GetFiles(ReportsDirectory(), "guest-session-*.json");
        Assert.Equal(2, failedPaths.Length);
        foreach (var failedPath in failedPaths)
        {
            using var record = JsonDocument.Parse(await File.ReadAllTextAsync(failedPath));
            var root = record.RootElement;
            Assert.False(root.GetProperty("teardown_completed").GetBoolean());
            Assert.True(root.TryGetProperty("current_status", out _));
            Assert.False(root.TryGetProperty("after_teardown", out _));
        }

        engine.FailAfterStartingTransition = false;
        Assert.Equal("the PC5 application exists; no guest has been started", await session.StartAsync());
        await session.StopAsync();

        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(ExecutionState.Stopped, machine.Current);
    }

    [Fact]
    public async Task StopOnCloseLogsTeardownFaultsInsteadOfThrowingFromTheClosedHandler()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        var log = new MemoryLog();
        using var session = Session(engine, machine, log);
        await session.StartAsync();
        engine.ThrowOnNextStop = true;

        var closeFailure = await Record.ExceptionAsync(() =>
            Task.Run(() => session.StopOnClose(TimeSpan.FromSeconds(3))));

        Assert.Null(closeFailure);
        Assert.True(log.Contains("window-close stop failed"));
        await session.StopAsync();
        Assert.Equal(ExecutionState.Stopped, machine.Current);
    }

    [Fact]
    public async Task StopOnCloseCancelsASelectedEnginePreflightBeforeInitialization()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { BlockProbe = true };
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.ProbeEntered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(ExecutionState.NotInitialized, machine.Current);
        Assert.True(session.HasActiveAttempt);

        await Task.Run(() => session.StopOnClose(TimeSpan.FromSeconds(5))).WaitAsync(TimeSpan.FromSeconds(6));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () =>
            await starting.WaitAsync(TimeSpan.FromSeconds(5)));

        Assert.Equal(ExecutionState.NotInitialized, machine.Current);
        Assert.False(session.HasActiveAttempt);
        Assert.Equal(0, engine.StopCallCount);
        Assert.DoesNotContain("initialize", engine.Calls);
    }

    [Fact]
    public async Task StopOnCloseCancelsAnInitializationInProgress()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { BlockInitialize = true };
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.InitializeEntered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        await Task.Run(() => session.StopOnClose(TimeSpan.FromSeconds(5))).WaitAsync(TimeSpan.FromSeconds(6));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);

        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Equal(0, engine.StopCallCount);
        Assert.Equal(ExecutionState.Failed, session.LastStatus?.State);
    }

    [Fact]
    public async Task StopDuringInitializationCancelsTheAttemptWithoutStoppingAnUnstartedBackend()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { BlockInitialize = true };
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.InitializeEntered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var stopping = session.StopAsync();

        var stopResult = await stopping;
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);

        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Equal(0, engine.StopCallCount);
        Assert.Equal(ExecutionState.Failed, session.LastStatus?.State);
        Assert.Contains("stop completed with Failed", stopResult, StringComparison.Ordinal);
    }

    [Fact]
    public async Task InteractiveStartFilesTheRunningStatusWithoutClaimingTeardown()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        using var session = Session(engine, machine);

        Assert.Contains("no lifecycle has run", session.ClaimLine, StringComparison.Ordinal);
        var claim = await session.StartAsync();
        var initialRecordPath = Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json"));

        Assert.Equal("the PC5 application exists; no guest has been started", claim);
        Assert.Equal(
            "ApplicationBuilds: the PC5 application exists; no guest has been started",
            session.ClaimLine);
        Assert.True(engine.ProcessAlive);
        Assert.Equal(ExecutionState.Running, session.State);
        using (var record = ReadSingleRecord())
        {
            var root = record.RootElement;
            Assert.Equal(GuestSession.OutcomeRunning, root.GetProperty("outcome").GetString());
            Assert.False(root.GetProperty("teardown_completed").GetBoolean());
            Assert.Equal("Running", root.GetProperty("observed").GetProperty("state").GetString());
            Assert.Equal("Running", root.GetProperty("current_status").GetProperty("state").GetString());
            Assert.False(root.TryGetProperty("after_teardown", out _));
        }

        await session.StopAsync();

        Assert.False(engine.ProcessAlive);
        Assert.Equal(ExecutionState.Stopped, session.State);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(initialRecordPath, Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json")));
        Assert.Empty(Directory.GetFiles(ReportsDirectory(), "*.tmp"));
        using var stoppedRecord = ReadSingleRecord();
        var stoppedRoot = stoppedRecord.RootElement;
        Assert.Equal(GuestSession.OutcomeBooted, stoppedRoot.GetProperty("outcome").GetString());
        Assert.True(stoppedRoot.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", stoppedRoot.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", stoppedRoot.GetProperty("after_teardown").GetProperty("state").GetString());
        Assert.False(stoppedRoot.TryGetProperty("current_status", out _));
    }

    [Fact]
    public async Task RepeatedStopIsIdempotentAndLeavesTheFinalizedRecordUntouched()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        using var session = Session(engine, machine);
        await session.StartAsync();
        var path = Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json"));

        var firstStop = await session.StopAsync();
        var finalized = await File.ReadAllTextAsync(path);
        var secondStop = await session.StopAsync();

        Assert.Contains("stopped", firstStop, StringComparison.Ordinal);
        Assert.Contains("stopped", secondStop, StringComparison.Ordinal);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(finalized, await File.ReadAllTextAsync(path));
        Assert.Equal(path, Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json")));
        Assert.Empty(Directory.GetFiles(ReportsDirectory(), "*.tmp"));
    }

    [Fact]
    public async Task RepeatedStartStopInteractionsProduceOneCompleteRecordPerAttempt()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        using var session = Session(engine, machine);

        for (var attempt = 0; attempt < 2; attempt++)
        {
            var claim = await session.StartAsync();
            Assert.Equal("the PC5 application exists; no guest has been started", claim);
            await session.StopAsync();
            Assert.Equal(ExecutionState.Stopped, session.State);
        }

        Assert.Equal(2, engine.StopCallCount);
        var paths = Directory.GetFiles(ReportsDirectory(), "guest-session-*.json");
        Assert.Equal(2, paths.Length);
        foreach (var path in paths)
        {
            using var report = JsonDocument.Parse(await File.ReadAllTextAsync(path));
            Assert.Equal(GuestSession.OutcomeBooted, report.RootElement.GetProperty("outcome").GetString());
            Assert.True(report.RootElement.GetProperty("teardown_completed").GetBoolean());
            Assert.Equal("Running", report.RootElement.GetProperty("observed").GetProperty("state").GetString());
            Assert.Equal("Stopped", report.RootElement.GetProperty("after_teardown").GetProperty("state").GetString());
        }

        Assert.Empty(Directory.GetFiles(ReportsDirectory(), "*.tmp"));
    }

    [Fact]
    public async Task ACleanupExceptionIsRecordedAndALaterStopAtomicallyFinalizesTheSameReport()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine)
        {
            ThrowAfterRunning = true,
            ThrowOnNextStop = true,
        };
        var log = new MemoryLog();
        using var session = Session(engine, machine, log);

        var failure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());

        Assert.Equal("injected start failure after Running", failure.Message);
        Assert.Equal(1, engine.StopCallCount);
        Assert.True(engine.ProcessAlive, "the injected stop failure must leave the child lifecycle active");
        Assert.True(log.Contains("cleanup after InvalidOperationException also failed with InvalidOperationException"));
        var path = Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json"));
        using (var failedReport = JsonDocument.Parse(await File.ReadAllTextAsync(path)))
        {
            var root = failedReport.RootElement;
            Assert.Equal(GuestSession.OutcomeFailed, root.GetProperty("outcome").GetString());
            Assert.False(root.GetProperty("teardown_completed").GetBoolean());
            Assert.Equal("Running", root.GetProperty("observed").GetProperty("state").GetString());
            Assert.Equal("Running", root.GetProperty("current_status").GetProperty("state").GetString());
            Assert.False(root.TryGetProperty("after_teardown", out _));
        }

        await session.StopAsync();

        Assert.Equal(2, engine.StopCallCount);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(path, Assert.Single(Directory.GetFiles(ReportsDirectory(), "guest-session-*.json")));
        using var stoppedReport = JsonDocument.Parse(await File.ReadAllTextAsync(path));
        var stopped = stoppedReport.RootElement;
        Assert.Equal(GuestSession.OutcomeFailed, stopped.GetProperty("outcome").GetString());
        Assert.True(stopped.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", stopped.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", stopped.GetProperty("after_teardown").GetProperty("state").GetString());
        Assert.False(stopped.TryGetProperty("current_status", out _));
        Assert.Empty(Directory.GetFiles(ReportsDirectory(), "*.tmp"));
    }

    [Fact]
    public async Task AReportStorageExceptionDoesNotChangeTheSuccessfulLifecycleResult()
    {
        var blockedHome = Path.Combine(reportRoot, "not-a-directory");
        await File.WriteAllTextAsync(blockedHome, "the reports root is deliberately blocked by a regular file");
        var previousHome = Environment.GetEnvironmentVariable("PC5_HOME");
        Environment.SetEnvironmentVariable("PC5_HOME", blockedHome);
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        var log = new MemoryLog();
        using var session = Session(engine, machine, log);

        try
        {
            var outcome = await session.RunAsync(TimeSpan.Zero);

            Assert.Equal(GuestSession.OutcomeBooted, outcome.Outcome);
            Assert.True(outcome.TeardownCompleted);
            Assert.False(engine.ProcessAlive);
            Assert.Equal(ExecutionState.Stopped, session.State);
            Assert.True(log.Contains("the session record could not be written"));
        }
        finally
        {
            Environment.SetEnvironmentVariable("PC5_HOME", previousHome);
        }
    }

    [Fact]
    public async Task IndependentSessionsSerializeDistinctValidReportsWhenTheirRunsOverlap()
    {
        var firstMachine = new ExecutionStateMachine();
        var secondMachine = new ExecutionStateMachine();
        var firstEngine = new ControlledEngine(firstMachine) { BlockStart = true };
        var secondEngine = new ControlledEngine(secondMachine) { BlockStart = true };
        using var firstSession = Session(firstEngine, firstMachine);
        using var secondSession = Session(secondEngine, secondMachine);

        var first = firstSession.RunAsync(TimeSpan.Zero);
        var second = secondSession.RunAsync(TimeSpan.Zero);
        await Task.WhenAll(
            firstEngine.StartEntered.Task.WaitAsync(TimeSpan.FromSeconds(2)),
            secondEngine.StartEntered.Task.WaitAsync(TimeSpan.FromSeconds(2)));
        firstEngine.ReleaseStart();
        secondEngine.ReleaseStart();
        var outcomes = await Task.WhenAll(first, second).WaitAsync(TimeSpan.FromSeconds(5));

        Assert.All(outcomes, outcome => Assert.Equal(GuestSession.OutcomeBooted, outcome.Outcome));
        Assert.Equal(1, firstEngine.StopCallCount);
        Assert.Equal(1, secondEngine.StopCallCount);
        var paths = Directory.GetFiles(ReportsDirectory(), "guest-session-*.json");
        Assert.Equal(2, paths.Length);
        Assert.Equal(2, paths.Distinct(StringComparer.OrdinalIgnoreCase).Count());
        foreach (var path in paths)
        {
            using var report = JsonDocument.Parse(await File.ReadAllTextAsync(path));
            Assert.Equal("pc5.guest-session/1", report.RootElement.GetProperty("schema").GetString());
            Assert.Equal(GuestSession.OutcomeBooted, report.RootElement.GetProperty("outcome").GetString());
            Assert.True(report.RootElement.GetProperty("teardown_completed").GetBoolean());
            Assert.Equal("Stopped", report.RootElement.GetProperty("after_teardown").GetProperty("state").GetString());
        }

        Assert.Empty(Directory.GetFiles(ReportsDirectory(), "*.tmp"));
    }

    [Fact]
    public async Task GuestSessionStartsAndStopsARealChildProcessWithoutSleepBasedTestCoordination()
    {
        var machine = new ExecutionStateMachine();
        using var engine = new ProcessBackedEngine(machine, announceReady: true);
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.ProcessStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var claim = await starting.WaitAsync(TimeSpan.FromSeconds(5));
        var childPid = engine.ProcessId;
        Assert.True(engine.ProcessAlive);
        Assert.Equal("the PC5 application exists; no guest has been started", claim);
        Assert.Equal(
            "ApplicationBuilds: the PC5 application exists; no guest has been started",
            session.ClaimLine);

        await session.StopAsync().WaitAsync(TimeSpan.FromSeconds(5));

        Assert.False(engine.ProcessAlive);
        Assert.Equal(1, engine.StopCallCount);
        AssertProcessExited(childPid);
        using var report = ReadSingleRecord();
        Assert.Equal(GuestSession.OutcomeBooted, report.RootElement.GetProperty("outcome").GetString());
        Assert.True(report.RootElement.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", report.RootElement.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", report.RootElement.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task GuestSessionCancellationDuringARealChildStartWaitsForStopToReapIt()
    {
        var machine = new ExecutionStateMachine();
        using var engine = new ProcessBackedEngine(machine, announceReady: false);
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.ProcessStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var childPid = engine.ProcessId;
        await session.StopAsync().WaitAsync(TimeSpan.FromSeconds(5));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);

        Assert.False(engine.ProcessAlive);
        Assert.Equal(1, engine.StopCallCount);
        AssertProcessExited(childPid);
        using var report = ReadSingleRecord();
        var root = report.RootElement;
        Assert.Equal(GuestSession.OutcomeCancelled, root.GetProperty("outcome").GetString());
        Assert.True(root.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Starting", root.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", root.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task GuestSessionFailureAfterARealChildReachesRunningReapsItAndFilesBothStatuses()
    {
        var machine = new ExecutionStateMachine();
        using var engine = new ProcessBackedEngine(machine, announceReady: true, throwAfterRunning: true);
        using var session = Session(engine, machine);

        var failure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());
        var childPid = engine.ProcessId;

        Assert.Equal("injected failure after the real child reported ready", failure.Message);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(1, engine.StopCallCount);
        AssertProcessExited(childPid);
        using var report = ReadSingleRecord();
        var root = report.RootElement;
        Assert.Equal(GuestSession.OutcomeFailed, root.GetProperty("outcome").GetString());
        Assert.True(root.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", root.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", root.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task AConcurrentSecondRunIsRefusedAndFiledWithoutEnteringTheEngineTwice()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { BlockStart = true };
        using var session = Session(engine, machine);

        var first = session.RunAsync(TimeSpan.Zero);
        await engine.StartEntered.Task.WaitAsync(TimeSpan.FromSeconds(2));

        var refusal = await Assert.ThrowsAsync<Pc5Exception>(async () => await session.RunAsync(TimeSpan.Zero));

        Assert.Equal(Pc5ErrorCategory.InvalidTransition, refusal.Category);
        Assert.Contains("already active", refusal.Message, StringComparison.Ordinal);
        Assert.Equal(1, engine.Calls.Count(call => call == "probe"));
        Assert.Equal(1, engine.Calls.Count(call => call == "initialize"));
        Assert.Equal(1, engine.Calls.Count(call => call == "start-enter"));

        using (var refusedRecord = ReadRecordWithOutcome(GuestSession.OutcomeRefused))
        {
            Assert.Equal(GuestSession.OutcomeRefused,
                refusedRecord.RootElement.GetProperty("outcome").GetString());
            Assert.Contains("already active",
                refusedRecord.RootElement.GetProperty("problems")[0].GetString(), StringComparison.Ordinal);
        }

        engine.ReleaseStart();
        var success = await first.WaitAsync(TimeSpan.FromSeconds(2));
        Assert.Equal(GuestSession.OutcomeBooted, success.Outcome);
        Assert.Equal(ExecutionState.Stopped, success.FinalStatus.State);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(2, Directory.GetFiles(ReportsDirectory(), "guest-session-*.json").Length);
    }

    [Fact]
    public async Task StopDuringABlockedStartCancelsItAndReapsBeforeReturning()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { BlockStart = true };
        using var session = Session(engine, machine);

        var starting = session.StartAsync();
        await engine.StartEntered.Task.WaitAsync(TimeSpan.FromSeconds(2));

        var stopped = await session.StopAsync().WaitAsync(TimeSpan.FromSeconds(2));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);

        Assert.Contains("stopped", stopped, StringComparison.Ordinal);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(ExecutionState.Stopped, session.State);
        Assert.True(engine.Calls.IndexOf("start-cancelled") < engine.Calls.IndexOf("stop-enter"));

        using var record = ReadSingleRecord();
        var root = record.RootElement;
        Assert.Equal(GuestSession.OutcomeCancelled, root.GetProperty("outcome").GetString());
        Assert.True(root.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Starting", root.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", root.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task AFailureAfterStartEnteredRunningIsFiledBeforeCleanupAndStoppedAfterwards()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { ThrowAfterRunning = true };
        using var session = Session(engine, machine);

        var failure = await Assert.ThrowsAsync<InvalidOperationException>(
            async () => await session.RunAsync(TimeSpan.Zero));

        Assert.Equal("injected start failure after Running", failure.Message);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(ExecutionState.Stopped, session.State);
        using var record = ReadSingleRecord();
        Assert.Equal(GuestSession.OutcomeFailed, record.RootElement.GetProperty("outcome").GetString());
        Assert.True(record.RootElement.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", record.RootElement.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", record.RootElement.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task AnInteractiveStartFailureAfterRunningIsCleanedBeforeTheFailureReturns()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { ThrowAfterRunning = true };
        using var session = Session(engine, machine);

        var failure = await Assert.ThrowsAsync<InvalidOperationException>(async () => await session.StartAsync());

        Assert.Equal("injected start failure after Running", failure.Message);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(1, engine.StopCallCount);
        Assert.Equal(ExecutionState.Stopped, session.State);
        using var record = ReadSingleRecord();
        var root = record.RootElement;
        Assert.Equal(GuestSession.OutcomeFailed, root.GetProperty("outcome").GetString());
        Assert.True(root.GetProperty("teardown_completed").GetBoolean());
        Assert.Equal("Running", root.GetProperty("observed").GetProperty("state").GetString());
        Assert.Equal("Stopped", root.GetProperty("after_teardown").GetProperty("state").GetString());
    }

    [Fact]
    public async Task AnExplicitStopRacingFailureCleanupDoesNotStopTheEngineTwice()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine) { ThrowAfterRunning = true, BlockStop = true };
        using var session = Session(engine, machine);

        var failing = session.RunAsync(TimeSpan.Zero);
        await engine.StopEntered.Task.WaitAsync(TimeSpan.FromSeconds(2));
        var stopping = session.StopAsync();
        engine.ReleaseStop();

        await Assert.ThrowsAsync<InvalidOperationException>(async () => await failing);
        await stopping.WaitAsync(TimeSpan.FromSeconds(2));

        Assert.Equal(1, engine.StopCallCount);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(ExecutionState.Stopped, session.State);
    }

    [Fact]
    public async Task AnAcceptedStopCompletesCleanupEvenAfterItsCallerCancels()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        using var session = Session(engine, machine);
        await session.StartAsync();
        engine.BlockStop = true;
        using var cancellation = new CancellationTokenSource();

        var stopping = session.StopAsync(cancellation.Token);
        await engine.StopEntered.Task.WaitAsync(TimeSpan.FromSeconds(2));
        await cancellation.CancelAsync();
        engine.ReleaseStop();

        await stopping.WaitAsync(TimeSpan.FromSeconds(2));

        Assert.Equal(1, engine.StopCallCount);
        Assert.False(engine.ProcessAlive);
        Assert.Equal(ExecutionState.Stopped, session.State);
        Assert.DoesNotContain("stop-cancelled", engine.Calls);
    }

    [Fact]
    public async Task ANewRunRacingAnAcceptedStopIsRefusedUntilCleanupFinishes()
    {
        var machine = new ExecutionStateMachine();
        var engine = new ControlledEngine(machine);
        using var session = Session(engine, machine);
        await session.StartAsync();
        engine.BlockStop = true;

        var stopping = session.StopAsync();
        await engine.StopEntered.Task.WaitAsync(TimeSpan.FromSeconds(2));
        var refusal = await Assert.ThrowsAsync<Pc5Exception>(async () => await session.RunAsync(TimeSpan.Zero));
        Assert.Equal(Pc5ErrorCategory.InvalidTransition, refusal.Category);
        Assert.Contains("stop is in progress", refusal.Message, StringComparison.Ordinal);
        Assert.Equal(1, engine.Calls.Count(call => call == "start-enter"));

        engine.ReleaseStop();
        await stopping.WaitAsync(TimeSpan.FromSeconds(2));
        Assert.Equal(ExecutionState.Stopped, session.State);
        Assert.Equal(2, Directory.GetFiles(ReportsDirectory(), "guest-session-*.json").Length);
        using var refusedRecord = ReadRecordWithOutcome(GuestSession.OutcomeRefused);
        Assert.Equal(GuestSession.OutcomeRefused,
            refusedRecord.RootElement.GetProperty("outcome").GetString());
    }

    private GuestSession Session(IExecutionEngine engine, ExecutionStateMachine machine, ILog? log = null) =>
        new(engine, plan: null, new Pc5Settings(), machine, log);

    private static void AssertProcessExited(int processId)
    {
        try
        {
            using var process = Process.GetProcessById(processId);
            Assert.True(process.WaitForExit(5_000), $"child process {processId} survived GuestSession cleanup");
        }
        catch (ArgumentException)
        {
            // A process id the operating system no longer exposes is the reaped case.
        }
    }

    private string ReportsDirectory() => Path.Combine(reportRoot, "reports");

    private JsonDocument ReadSingleRecord()
    {
        var paths = Directory.GetFiles(ReportsDirectory(), "guest-session-*.json");
        Assert.Single(paths);
        return JsonDocument.Parse(File.ReadAllText(paths[0]));
    }

    private JsonDocument ReadRecordWithOutcome(string outcome)
    {
        foreach (var path in Directory.GetFiles(ReportsDirectory(), "guest-session-*.json"))
        {
            var record = JsonDocument.Parse(File.ReadAllText(path));
            if (record.RootElement.GetProperty("outcome").GetString() == outcome)
            {
                return record;
            }

            record.Dispose();
        }

        throw new Xunit.Sdk.XunitException($"no guest-session report has outcome {outcome}");
    }

    private sealed class ControlledEngine(ExecutionStateMachine machine) : IExecutionEngine
    {
        private readonly TaskCompletionSource<bool> allowProbe =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private readonly TaskCompletionSource<bool> allowInitialize =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private readonly TaskCompletionSource<bool> allowStart =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private readonly TaskCompletionSource<bool> allowStop =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public string Id => "guest-session-test-engine";

        public string DisplayName => "guest-session test double";

        public EvidenceLevel MaximumEvidenceLevel => EvidenceLevel.ApplicationBuilds;

        public bool BlockProbe { get; init; }

        public bool BlockInitialize { get; init; }

        public bool ThrowFromInitialize { get; init; }

        public bool ThrowBeforeStartTransition { get; set; }

        public bool FailAfterStartingTransition { get; set; }

        public bool BlockStart { get; init; }

        public EvidenceLevel? AdvertisedProbeCeiling { get; init; }

        public bool BlockStop { get; set; }

        public bool ThrowAfterRunning { get; init; }

        public bool ThrowOnNextStop { get; set; }

        public bool ProcessAlive { get; private set; }

        public int StopCallCount { get; private set; }

        public List<string> Calls { get; } = new();

        public TaskCompletionSource<bool> ProbeEntered { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public TaskCompletionSource<bool> InitializeEntered { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public TaskCompletionSource<bool> StartEntered { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public TaskCompletionSource<bool> StopEntered { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public async Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls.Add("probe");
            ProbeEntered.TrySetResult(true);
            if (BlockProbe)
            {
                await allowProbe.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
            }

            return new HostSupportResult(
                true, "test host", AdvertisedProbeCeiling ?? MaximumEvidenceLevel);
        }

        public async Task InitializeAsync(
            ExecutionConfiguration configuration,
            CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls.Add("initialize");
            machine.MoveTo(ExecutionState.Initializing, "test engine initialization entered");
            InitializeEntered.TrySetResult(true);
            try
            {
                if (BlockInitialize)
                {
                    await allowInitialize.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
                }

                cancellationToken.ThrowIfCancellationRequested();
            }
            catch (OperationCanceledException)
            {
                if (ExecutionStateMachine.CanMove(machine.Current, ExecutionState.Failed))
                {
                    machine.MoveTo(ExecutionState.Failed, "test initialization cancelled before a workload existed");
                }

                Calls.Add("initialize-cancelled");
                throw;
            }

            if (ThrowFromInitialize)
            {
                throw new InvalidOperationException("injected initialization failure");
            }

            machine.MoveTo(ExecutionState.Ready, "test engine ready; no workload has started");
        }

        public async Task StartAsync(CancellationToken cancellationToken = default)
        {
            Calls.Add("start-enter");
            if (ThrowBeforeStartTransition)
            {
                throw new InvalidOperationException("injected failure before Starting");
            }

            machine.MoveTo(ExecutionState.Starting, "test start entered");
            if (FailAfterStartingTransition)
            {
                machine.MoveTo(ExecutionState.Failed, "injected start failure after Starting");
                throw new InvalidOperationException("injected failure after Failed");
            }

            ProcessAlive = true;
            StartEntered.TrySetResult(true);
            if (BlockStart)
            {
                try
                {
                    await allowStart.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    ProcessAlive = false;
                    Calls.Add("start-cancelled");
                    throw;
                }
            }

            cancellationToken.ThrowIfCancellationRequested();
            machine.MoveTo(ExecutionState.Running, "test engine reports its running state");
            Calls.Add("start-running");
            if (ThrowAfterRunning)
            {
                throw new InvalidOperationException("injected start failure after Running");
            }
        }

        public Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls.Add("status");
            var running = machine.Current is ExecutionState.Running or ExecutionState.Paused;
            return Task.FromResult(new ExecutionStatus
            {
                State = machine.Current,
                Guest = running ? GuestKind.TestWorkload : GuestKind.None,
                Level = EvidenceLevel.ApplicationBuilds,
                BackendId = Id,
                Detail = "controlled lifecycle test double; no Sony material or PS5 execution is involved",
            });
        }

        public Task StopAsync(CancellationToken cancellationToken = default) => StopCoreAsync(cancellationToken);

        private async Task StopCoreAsync(CancellationToken cancellationToken)
        {
            cancellationToken.ThrowIfCancellationRequested();
            StopCallCount++;
            Calls.Add("stop-enter");
            StopEntered.TrySetResult(true);
            if (ThrowOnNextStop)
            {
                ThrowOnNextStop = false;
                throw new InvalidOperationException("injected stop cleanup failure");
            }

            if (BlockStop)
            {
                await allowStop.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
            }

            ProcessAlive = false;
            if (machine.Current is ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused)
            {
                machine.MoveTo(ExecutionState.Stopping, "test stop accepted");
            }

            if (machine.Current == ExecutionState.Stopping)
            {
                machine.MoveTo(ExecutionState.Stopped, "test process reaped");
            }

            Calls.Add("stop-exit");
        }

        public Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("pause is not used in GuestSession tests");

        public Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("resume is not used in GuestSession tests");

        public void ReleaseInitialize() => allowInitialize.TrySetResult(true);

        public void ReleaseStart() => allowStart.TrySetResult(true);

        public void ReleaseStop() => allowStop.TrySetResult(true);
    }

    /// <summary>A small process-backed engine for proving that GuestSession owns a real OS child, not only a fake
    /// state transition. A ready line is the handshake; the tests never sleep and guess whether the child started.</summary>
    private sealed class ProcessBackedEngine(
        ExecutionStateMachine machine,
        bool announceReady,
        bool throwAfterRunning = false) : IExecutionEngine, IDisposable
    {
        private readonly TaskCompletionSource<bool> ready =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
        private Process? process;

        public string Id => "guest-session-real-child-test-engine";

        public string DisplayName => "real child process lifecycle fixture";

        public EvidenceLevel MaximumEvidenceLevel => EvidenceLevel.ApplicationBuilds;

        public TaskCompletionSource<bool> ProcessStarted { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public int ProcessId { get; private set; } = -1;

        public int StopCallCount { get; private set; }

        public bool ProcessAlive => process is { } child && !child.HasExited;

        public Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return Task.FromResult(new HostSupportResult(true, "test process host", MaximumEvidenceLevel));
        }

        public Task InitializeAsync(
            ExecutionConfiguration configuration,
            CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            _ = configuration;
            if (machine.Current == ExecutionState.NotInitialized)
            {
                machine.MoveTo(ExecutionState.Initializing, "real child fixture initialized");
                machine.MoveTo(ExecutionState.Ready, "real child fixture ready");
            }
            else if (machine.Current is ExecutionState.Stopped or ExecutionState.Failed or ExecutionState.Blocked)
            {
                machine.MoveTo(ExecutionState.Ready, "real child fixture ready for another attempt");
            }

            return Task.CompletedTask;
        }

        public async Task StartAsync(CancellationToken cancellationToken = default)
        {
            machine.MoveTo(ExecutionState.Starting, "real child process start requested");
            var child = new Process
            {
                StartInfo = ChildStartInfo(announceReady),
                EnableRaisingEvents = true,
            };
            child.OutputDataReceived += (_, eventArgs) =>
            {
                if (string.Equals(eventArgs.Data, "READY", StringComparison.Ordinal))
                {
                    ready.TrySetResult(true);
                }
            };
            if (!child.Start())
            {
                child.Dispose();
                throw new InvalidOperationException("the real child process did not start");
            }

            process = child;
            ProcessId = child.Id;
            child.BeginOutputReadLine();
            ProcessStarted.TrySetResult(true);
            await ready.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
            cancellationToken.ThrowIfCancellationRequested();
            machine.MoveTo(ExecutionState.Running, "the real child process emitted its ready line");
            if (throwAfterRunning)
            {
                throw new InvalidOperationException("injected failure after the real child reported ready");
            }
        }

        public Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var running = ProcessAlive;
            return Task.FromResult(new ExecutionStatus
            {
                State = machine.Current,
                Guest = running ? GuestKind.TestWorkload : GuestKind.None,
                Level = EvidenceLevel.ApplicationBuilds,
                BackendId = Id,
                Detail = "real child process lifecycle fixture; no guest OS or Sony material was executed",
            });
        }

        public async Task StopAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            StopCallCount++;
            if (machine.Current is ExecutionState.Starting or ExecutionState.Running or ExecutionState.Paused)
            {
                machine.MoveTo(ExecutionState.Stopping, "real child process stop accepted");
            }

            var child = process;
            if (child is not null)
            {
                try
                {
                    if (!child.HasExited)
                    {
                        child.Kill(entireProcessTree: true);
                    }
                }
                catch (InvalidOperationException) when (child.HasExited)
                {
                    // A simultaneous natural exit is already the desired cleanup result.
                }

                await child.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false);
                child.Dispose();
                process = null;
            }

            if (machine.Current == ExecutionState.Stopping)
            {
                machine.MoveTo(ExecutionState.Stopped, "the real child process exited and was reaped");
            }
        }

        public Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("pause is not used in GuestSession process tests");

        public Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException("resume is not used in GuestSession process tests");

        public void Dispose()
        {
            var child = process;
            process = null;
            if (child is null)
            {
                return;
            }

            try
            {
                if (!child.HasExited)
                {
                    child.Kill(entireProcessTree: true);
                }

                _ = child.WaitForExit(5_000);
            }
            catch (InvalidOperationException)
            {
                // The process raced to its own exit while the test fixture was being disposed.
            }
            finally
            {
                child.Dispose();
            }
        }

        private static ProcessStartInfo ChildStartInfo(bool emitReady)
        {
            var command = OperatingSystem.IsWindows()
                ? "powershell.exe"
                : "/bin/sh";
            var startInfo = new ProcessStartInfo(command)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = false,
            };
            if (OperatingSystem.IsWindows())
            {
                startInfo.ArgumentList.Add("-NoLogo");
                startInfo.ArgumentList.Add("-NoProfile");
                startInfo.ArgumentList.Add("-NonInteractive");
                startInfo.ArgumentList.Add("-Command");
                startInfo.ArgumentList.Add(emitReady
                    ? "[Console]::Out.WriteLine('READY'); Start-Sleep -Seconds 60"
                    : "Start-Sleep -Seconds 60");
            }
            else
            {
                startInfo.ArgumentList.Add("-c");
                startInfo.ArgumentList.Add(emitReady
                    ? "printf 'READY\\n'; exec sleep 60"
                    : "exec sleep 60");
            }

            return startInfo;
        }
    }
}
