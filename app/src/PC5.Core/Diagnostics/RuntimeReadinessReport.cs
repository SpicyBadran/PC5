using System.Text;
using System.Text.Json;
using Pc5.Core.Execution;

namespace Pc5.Core.Diagnostics;

/// <summary>
/// A read-only, fileable snapshot of host facts and the exact execution backend selected by settings. Backend
/// probing is shared with <see cref="GuestSession"/> through <see cref="ExecutionPreflight"/>; the record gate is
/// reported separately so "QEMU is installed" cannot be mistaken for "there is a guest image to run".
/// </summary>
public sealed record RuntimeReadinessReport
{
    public required HostCapabilities Host { get; init; }

    public required ExecutionPreflight Execution { get; init; }

    public required bool GuestImageRecordRequired { get; init; }

    public required bool GuestImageRecordReadable { get; init; }

    public IReadOnlyList<string> GuestImageRecordProblems { get; init; } = Array.Empty<string>();

    public DateTimeOffset CapturedAtUtc { get; init; } = DateTimeOffset.UtcNow;

    /// <summary>A start attempt is allowed only if the engine checks and any required image-record checks pass.</summary>
    public bool CanAttemptConfiguredOperation =>
        Execution.CanAttemptStart && (!GuestImageRecordRequired || GuestImageRecordReadable);

    public IReadOnlyList<string> Blockers
    {
        get
        {
            var blockers = Execution.Blockers.ToList();
            if (GuestImageRecordRequired && !GuestImageRecordReadable)
            {
                if (GuestImageRecordProblems.Count > 0)
                {
                    blockers.AddRange(GuestImageRecordProblems);
                }
                else
                {
                    blockers.Add("the selected guest backend has no readable launch plan from its image record");
                }
            }

            return blockers;
        }
    }

    /// <summary>
    /// Capture independent host and selected-engine probes concurrently. Neither path initializes or starts the
    /// configured operation; the emulator backend's probe is limited to its bounded version check.
    /// </summary>
    public static async Task<RuntimeReadinessReport> CaptureAsync(
        IHostCapabilityProbe hostProbe,
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        GuestImageLoadResult? recordLoad,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(hostProbe);
        ArgumentNullException.ThrowIfNull(engine);
        cancellationToken.ThrowIfCancellationRequested();

        var hostTask = hostProbe.DetectAsync(cancellationToken);
        var executionTask = ExecutionPreflight.CaptureAsync(engine, cancellationToken);
        await Task.WhenAll(hostTask, executionTask).ConfigureAwait(false);
        var host = await hostTask.ConfigureAwait(false);
        var execution = await executionTask.ConfigureAwait(false);

        var recordRequired = string.Equals(engine.Id, GuestEngineFactory.BackendId, StringComparison.Ordinal)
                             || plan is not null || recordLoad is not null;
        var recordReadable = !recordRequired || (plan is not null && recordLoad is { Succeeded: true });
        var recordProblems = recordLoad?.Problems ?? Array.Empty<string>();
        if (recordRequired && !recordReadable && recordProblems.Count == 0)
        {
            recordProblems = new[] { "the image-record reader did not produce a successful launch plan" };
        }

        return new RuntimeReadinessReport
        {
            Host = host,
            Execution = execution,
            GuestImageRecordRequired = recordRequired,
            GuestImageRecordReadable = recordReadable,
            GuestImageRecordProblems = recordProblems,
            CapturedAtUtc = DateTimeOffset.UtcNow,
        };
    }

    public string ToText()
    {
        var builder = new StringBuilder();
        builder.AppendLine("PC5 runtime readiness report");
        builder.AppendLine("============================");
        builder.AppendLine($"captured UTC : {CapturedAtUtc:O}");
        builder.AppendLine();
        builder.Append(HostCapabilityReport.ToText(Host));
        builder.AppendLine("selected execution backend");
        builder.AppendLine("---------------------------");
        builder.AppendLine($"backend id                 : {Execution.BackendId}");
        builder.AppendLine($"backend name               : {Execution.BackendDisplayName}");
        builder.AppendLine($"configured operation       : {Execution.TargetDescription}");
        builder.AppendLine($"probe supported            : {YesNo(Execution.Support.Supported)}");
        builder.AppendLine($"probe reason               : {Execution.Support.Reason}");
        builder.AppendLine($"declared evidence ceiling  : {Execution.DeclaredMaximumEvidenceLevel}");
        builder.AppendLine($"probe-reported ceiling     : {Execution.Support.Ceiling} (a limit, not a guest result)");
        builder.AppendLine($"probe ceiling within limit : {YesNo(Execution.ProbeCeilingWithinDeclaration)}");
        builder.AppendLine($"status level within limit  : {YesNo(Execution.StatusLevelWithinDeclaration)}");
        builder.AppendLine($"status identity matches    : {YesNo(Execution.StatusIdentityMatchesBackend)}");
        builder.AppendLine($"engine status              : {Execution.Status.State}; guest={Execution.Status.Guest}; "
                           + $"level={Execution.Status.Level}");
        builder.AppendLine($"status claim               : {Execution.Status.AllowableClaim()}");
        builder.AppendLine($"guest image record required: {YesNo(GuestImageRecordRequired)}");
        builder.AppendLine($"guest image record readable: {YesNo(GuestImageRecordReadable)}");
        builder.AppendLine($"configured operation gate : {YesNo(CanAttemptConfiguredOperation)} "
                           + "(permission to attempt, not a boot result)");
        builder.AppendLine();
        if (Blockers.Count == 0)
        {
            builder.AppendLine("preflight blockers: none observed");
        }
        else
        {
            builder.AppendLine($"preflight blockers ({Blockers.Count}):");
            foreach (var blocker in Blockers)
            {
                builder.AppendLine($"  - {blocker}");
            }
        }

        builder.AppendLine();
        builder.AppendLine("Not established by this report:");
        builder.AppendLine("  - kernel/initramfs bytes have not been re-hashed here; the backend checks them during initialization");
        builder.AppendLine("  - no guest process was started and no guest completion line was observed by this report");
        builder.AppendLine("  - no interactive Windows desktop acceptance or genuine PS5 OS execution is demonstrated");
        return builder.ToString();
    }

    public string ToJson()
    {
        var document = new
        {
            schema = "pc5.runtime-readiness/1",
            capturedAtUtc = CapturedAtUtc.ToString("O"),
            host = new
            {
                osDescription = Host.OsDescription,
                processArchitecture = Host.ProcessArchitecture,
                logicalProcessors = Host.LogicalProcessors,
                totalMemoryMiB = Host.TotalMemoryMiB,
                fullyDetermined = Host.FullyDetermined,
                findings = Host.Findings.Select(finding => new
                {
                    name = finding.Name,
                    supported = finding.Supported,
                    evidence = finding.Evidence,
                    meaning = finding.Meaning,
                    notProven = finding.NotProven,
                }),
            },
            execution = new
            {
                backendId = Execution.BackendId,
                backendName = Execution.BackendDisplayName,
                target = Execution.TargetDescription,
                supported = Execution.Support.Supported,
                supportReason = Execution.Support.Reason,
                declaredMaximumEvidenceLevel = Execution.DeclaredMaximumEvidenceLevel.ToString(),
                probeReportedCeiling = Execution.Support.Ceiling.ToString(),
                probeCeilingWithinDeclaration = Execution.ProbeCeilingWithinDeclaration,
                statusLevelWithinDeclaration = Execution.StatusLevelWithinDeclaration,
                statusIdentityMatchesBackend = Execution.StatusIdentityMatchesBackend,
                stateAllowsInitialization = Execution.StateAllowsInitialization,
                status = new
                {
                    state = Execution.Status.State.ToString(),
                    guest = Execution.Status.Guest.ToString(),
                    level = Execution.Status.Level.ToString(),
                    backendId = Execution.Status.BackendId,
                    claim = Execution.Status.AllowableClaim(),
                    detail = Execution.Status.Detail,
                },
                canAttemptStart = Execution.CanAttemptStart,
            },
            guestImageRecord = new
            {
                required = GuestImageRecordRequired,
                readable = GuestImageRecordReadable,
                problems = GuestImageRecordProblems,
            },
            configuredOperationCanBeAttempted = CanAttemptConfiguredOperation,
            blockers = Blockers,
            notEstablished = new[]
            {
                "kernel and initramfs bytes are checked during backend initialization, not by this report",
                "no guest process or guest completion line is established by a preflight",
                "no interactive Windows desktop acceptance or genuine PS5 OS execution is demonstrated",
            },
        };

        return JsonSerializer.Serialize(document, new JsonSerializerOptions { WriteIndented = true });
    }

    private static string YesNo(bool value) => value ? "yes" : "no";
}
