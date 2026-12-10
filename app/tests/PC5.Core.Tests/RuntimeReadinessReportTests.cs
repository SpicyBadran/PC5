using System.Text.Json;
using Pc5.Core.Diagnostics;
using Pc5.Core.Execution;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class RuntimeReadinessReportTests
{
    [Fact]
    public async Task AReadableQemuProbeWithNoImageRecordIsNotReportedAsAStartableGuest()
    {
        var hostProbe = new FixedHostProbe();
        var engine = new EmulatedGuestBackend(
            new EmulatedGuestOptions
            {
                BackendId = GuestEngineFactory.BackendId,
                DisplayName = "emulated generic guest (not PS5)",
                Executable = "fixture-qemu",
                SerialLogPath = Path.Combine(Path.GetTempPath(), "pc5-readiness-serial.log"),
            },
            new FixedLauncher());
        var missingRecord = new GuestImageLoadResult
        {
            Path = "missing-guest-evidence.json",
            Problems = new[] { "no image record was named" },
        };

        var report = await RuntimeReadinessReport.CaptureAsync(
            hostProbe, engine, plan: null, recordLoad: missingRecord);

        Assert.True(report.Execution.Support.Supported);
        Assert.True(report.Execution.CanAttemptStart);
        Assert.True(report.GuestImageRecordRequired);
        Assert.False(report.GuestImageRecordReadable);
        Assert.False(report.CanAttemptConfiguredOperation);
        Assert.Contains("no image record was named", report.Blockers);
        Assert.Contains("generic guest execution only; not PS5 execution", report.ToText(), StringComparison.Ordinal);
        Assert.Contains("no guest process was started", report.ToText(), StringComparison.Ordinal);

        var omittedRecord = await RuntimeReadinessReport.CaptureAsync(
            hostProbe, engine, plan: null, recordLoad: null);
        Assert.True(omittedRecord.GuestImageRecordRequired);
        Assert.False(omittedRecord.GuestImageRecordReadable);
        Assert.False(omittedRecord.CanAttemptConfiguredOperation);
        Assert.Contains("image-record reader did not produce a successful launch plan",
            string.Join("; ", omittedRecord.Blockers), StringComparison.Ordinal);

        using var json = JsonDocument.Parse(report.ToJson());
        var root = json.RootElement;
        Assert.Equal("pc5.runtime-readiness/1", root.GetProperty("schema").GetString());
        Assert.False(root.GetProperty("configuredOperationCanBeAttempted").GetBoolean());
        Assert.True(root.GetProperty("execution").GetProperty("supported").GetBoolean());
        Assert.True(root.GetProperty("execution").GetProperty("statusIdentityMatchesBackend").GetBoolean());
        Assert.True(root.GetProperty("execution").TryGetProperty("probeReportedCeiling", out _));
        Assert.False(root.GetProperty("execution").TryGetProperty("probeEvidenceCeiling", out _));
        Assert.False(root.GetProperty("guestImageRecord").GetProperty("readable").GetBoolean());
        Assert.False(root.TryGetProperty("overallPercentage", out _));
    }

    [Fact]
    public async Task ATestWorkloadPreflightIsClearlyNotAGenericGuestAndDoesNotNeedAnImageRecord()
    {
        var machine = new Pc5.Core.Lifecycle.ExecutionStateMachine();
        var engine = new Pc5TestBackend(machine, stepDelay: TimeSpan.Zero);
        var report = await RuntimeReadinessReport.CaptureAsync(
            new FixedHostProbe(), engine, plan: null, recordLoad: null);

        Assert.True(report.CanAttemptConfiguredOperation);
        Assert.False(report.GuestImageRecordRequired);
        Assert.Contains("not a guest", report.Execution.TargetDescription, StringComparison.Ordinal);
        Assert.Equal(Pc5.Core.Lifecycle.ExecutionState.NotInitialized, machine.Current);
    }

    private sealed class FixedHostProbe : IHostCapabilityProbe
    {
        public string Id => "readiness-report-test";

        public Task<HostCapabilities> DetectAsync(CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return Task.FromResult(new HostCapabilities
            {
                OsDescription = "synthetic host for unit test",
                ProcessArchitecture = "X64",
                LogicalProcessors = 4,
                TotalMemoryMiB = 8192,
                Findings = new[]
                {
                    new CapabilityFinding
                    {
                        Name = "fixture",
                        Supported = true,
                        Evidence = "unit-test-only value",
                        Meaning = "the report serializer can carry a finding",
                        NotProven = "any real host or guest capability",
                    },
                },
            });
        }
    }

    private sealed class FixedLauncher : IGuestLauncher
    {
        public IGuestProcess Start(GuestProcessSpec spec) =>
            throw new NotSupportedException("a readiness probe must not start QEMU");

        public Task<string?> ReadVersionAsync(string executable, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return Task.FromResult<string?>("QEMU emulator version 11.1.0 (fixture)");
        }
    }
}
