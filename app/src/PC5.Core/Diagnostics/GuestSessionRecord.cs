using System.Globalization;
using System.Text.Json;
using Pc5.Core.Configuration;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;

namespace Pc5.Core.Diagnostics;

/// <summary>
/// What the owning code writes about a guest it ran, and the only place a session files a result.
///
/// The rule that shapes this type: a session either ran, or it did not, and the difference has to survive the
/// process. The log already carries the backend's lines (<c>exec.012</c> the pid, <c>exec.014</c> the guest's own
/// completion, <c>exec.015</c> the end of the process) — but a log is a stream, not a record, and an application
/// that owns a lifecycle has to be able to answer "what did you start, what did you see, how did it end, what is
/// still running" about one specific attempt. This file is that answer, in one JSON object per attempt, under
/// <c>PC5_HOME/reports/</c>.
///
/// Three things keep it from becoming a second ledger of claims:
/// <list type="bullet">
///   <item><strong>Every field is read from the engine or the plan.</strong> Nothing is inferred here, no verdict
///   is computed, and no sentence is authored. The claim string is
///   <see cref="ExecutionStatus.AllowableClaim()"/>, which PC5.Core already owns; copying a claim out of the
///   status and into a friendlier phrasing is how a record starts meaning more than the run did.</item>
///   <item><strong>The failures are filed too</strong>, with the reader's refusal list attached, so a directory of
///   reports is a directory of attempts and not of successes.</item>
///   <item><strong><c>not_claimed</c> travels with the record.</strong> The same discipline
///   <c>tools/guest_image.py</c> applies to an image file: a record states what it does not establish, in the
///   same object a reader would otherwise read as establishing everything.</item>
/// </list>
///
/// A write failure never becomes an application failure: a locked or unwritable reports directory is logged and
/// the guest's own result stands. The record is the application's account of the attempt, and losing the account is
/// a defect to report — not a reason to pretend the attempt did not happen, and not a reason to kill a running
/// guest either.
/// </summary>
public static class GuestSessionRecord
{
    /// <summary>The marker line a reader (or a CI step) greps for, holding this record's own verdict.</summary>
    public const string ResultMarker = "pc5.guestsession.result";

    /// <summary>
    /// One options instance for the whole process, because building one per write is what CA1869 reports and
    /// because a record written with different settings than its sibling is a record a diff has to read twice.
    /// Nulls are dropped rather than printed as `null`: an absent `image_record` block and an
    /// `"image_record": null` mean the same thing to a reader, and only one of them is honest about which keys
    /// the writer had.
    /// </summary>
    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull,
    };

    private static Dictionary<string, object?> Describe(ExecutionStatus status) => new()
    {
        ["state"] = status.State.ToString(),
        ["level"] = status.Level.ToString(),
        ["guest"] = status.Guest.ToString(),
        ["claim"] = status.AllowableClaim(),
        ["detail"] = status.Detail,
        ["at_utc"] = status.AtUtc.ToString("O", CultureInfo.InvariantCulture),
    };

    public static Task WriteAsync(
        ILog? log,
        Pc5Settings settings,
        ExecutionStateMachine machine,
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        GuestSessionOutcome outcome,
        GuestImageLoadResult? load) =>
        WriteRecordAsync(log, settings, machine, engine, plan, outcome, load, existingPath: null);

    internal static Task<string?> WriteAndReturnPathAsync(
        ILog? log,
        Pc5Settings settings,
        ExecutionStateMachine machine,
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        GuestSessionOutcome outcome,
        GuestImageLoadResult? load) =>
        WriteRecordAsync(log, settings, machine, engine, plan, outcome, load, existingPath: null);

    internal static Task<string?> UpdateAfterTeardownAsync(
        ILog? log,
        Pc5Settings settings,
        ExecutionStateMachine machine,
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        GuestSessionOutcome outcome,
        GuestImageLoadResult? load,
        string existingPath) =>
        WriteRecordAsync(log, settings, machine, engine, plan, outcome, load, existingPath);

    private static async Task<string?> WriteRecordAsync(
        ILog? log,
        Pc5Settings settings,
        ExecutionStateMachine machine,
        IExecutionEngine engine,
        GuestLaunchPlan? plan,
        GuestSessionOutcome outcome,
        GuestImageLoadResult? load,
        string? existingPath)
    {
        string path = string.Empty;
        string temporaryPath = string.Empty;
        try
        {
            var directory = Pc5Paths.ReportsDirectory();
            Directory.CreateDirectory(directory);
            var name = $"guest-session-{outcome.StartedAtUtc:yyyyMMdd-HHmmss}-{Guid.NewGuid():N}.json";
            path = existingPath ?? System.IO.Path.Combine(directory, name);

            var document = new Dictionary<string, object?>
            {
                ["schema"] = "pc5.guest-session/1",
                ["experiment"] = "EXP-BG",
                ["written_at_utc"] = DateTimeOffset.UtcNow.ToString("O", CultureInfo.InvariantCulture),
                ["outcome"] = outcome.Outcome,
                ["claim"] = outcome.Claim,
                ["started_at_utc"] = outcome.StartedAtUtc.ToString("O", CultureInfo.InvariantCulture),
                ["ended_at_utc"] = outcome.EndedAtUtc.ToString("O", CultureInfo.InvariantCulture),
                ["wall_seconds"] = Math.Round(
                    (outcome.EndedAtUtc - outcome.StartedAtUtc).TotalSeconds, 3, MidpointRounding.ToZero),
                ["backend"] = new Dictionary<string, object?>
                {
                    ["id"] = engine.Id,
                    ["display_name"] = engine.DisplayName,
                    ["maximum_evidence_level"] = engine.MaximumEvidenceLevel.ToString(),
                },
                // Two statuses, because the objective has two halves and a single status object can only answer
                // one of them honestly. `observed` is what the engine said while the lifecycle was up. A completed
                // stop adds `after_teardown`; a successful interactive Start initially writes `current_status`
                // and says explicitly that teardown has not happened yet. StopAsync atomically finalizes that same
                // report when cleanup returns; if the rewrite fails, the prior snapshot remains and the failure is
                // logged. A status snapshot is not a claim that a child process exited; the concrete emulator
                // record carries its own orphan observation below.
                ["observed"] = Describe(outcome.Status),
                ["teardown_completed"] = outcome.TeardownCompleted,
                ["settings"] = new Dictionary<string, object?>
                {
                    ["backend"] = settings.Backend,
                    ["emulator_path"] = settings.EmulatorPath,
                    ["guest_image_record"] = settings.GuestImageRecord,
                    ["boot_timeout_seconds"] = settings.BootTimeoutSeconds,
                    ["guest_memory_mib"] = settings.GuestMemoryMiB,
                    ["guest_processors"] = settings.GuestProcessors,
                },
                ["lifecycle"] = machine.History
                    .Select(change => new Dictionary<string, object?>
                    {
                        ["at_utc"] = change.Utc.ToString("O", CultureInfo.InvariantCulture),
                        ["from"] = change.From.ToString(),
                        ["to"] = change.To.ToString(),
                        ["reason"] = change.Reason,
                    })
                    .ToList(),
                ["not_claimed"] = GuestImageLoadResult.NotClaimed.Concat(new[]
                {
                    "a live emulator process is not a booted guest: the `booted` statement in this record rests on "
                    + "the marker line filed under `guest`, and an empty `guest` block means no boot was observed",
                    "this is a session the application owned; it does not make the CI evidence pipeline redundant, "
                    + "and it is not the record a milestone is granted from",
                    "no PS5 material ran here, and no level above the status's own is implied by this file",
                }).ToList(),
            };
            document[outcome.TeardownCompleted ? "after_teardown" : "current_status"] =
                Describe(outcome.FinalStatus);

            if (load is { } refused)
            {
                document["image_record"] = new Dictionary<string, object?>
                {
                    ["path"] = refused.Path,
                    ["read"] = refused.Succeeded,
                    ["problems"] = refused.Problems.ToList(),
                };
            }

            if (outcome.Problems.Count > 0)
            {
                document["problems"] = outcome.Problems.ToList();
            }

            if (plan is { } read)
            {
                document["image"] = new Dictionary<string, object?>
                {
                    ["path"] = plan.Record.Image.Path,
                    ["sha256"] = plan.Record.Image.Sha256,
                    ["bytes"] = plan.Record.Image.SizeBytes,
                    ["kind"] = plan.Record.Image.Kind.ToString(),
                    ["origin"] = plan.Record.Image.Origin,
                    ["built_at_utc"] = plan.Record.BuiltAt,
                    ["nonce"] = plan.Record.Nonce,
                    ["boot_marker"] = plan.Record.BootMarker,
                    ["serial_log"] = plan.SerialLogPath,
                };
            }

            // Only what the concrete backend can say, and said by asking it. `IExecutionEngine` has no member for
            // the emulator's banner or the guest's own line, and inventing a status field to carry them would put
            // a claim in the contract that every future backend would be expected to be able to make.
            if (engine is EmulatedGuestBackend guest)
            {
                document["emulator"] = new Dictionary<string, object?>
                {
                    ["version"] = guest.EmulatorVersion ?? "unread",
                    ["orphan_suspected"] = guest.SuspectedOrphan,
                };
                document["guest"] = guest.Completion is { } completion
                    ? new Dictionary<string, object?>
                    {
                        ["marker"] = completion.Marker,
                        ["observed_line"] = completion.ObservedLine,
                        ["at_utc"] = completion.AtUtc.ToString("O", CultureInfo.InvariantCulture),
                        ["source"] = completion.Source,
                    }
                    : "no completion line was observed";
            }

            // A Start record is initially a current-status snapshot. On an interactive Stop the same record is
            // replaced atomically with the completed lifecycle rather than leaving a stale "running" report or
            // exposing a partially rewritten JSON file to a concurrent reader.
            temporaryPath = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            await File.WriteAllTextAsync(
                temporaryPath,
                JsonSerializer.Serialize(document, Options) + "\n").ConfigureAwait(false);
            File.Move(temporaryPath, path, overwrite: existingPath is not null);
            temporaryPath = string.Empty;

            log?.Info(
                "ui.007",
                $"{ResultMarker} {outcome.Outcome}: {path}; claim: {outcome.Claim}");
            return path;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                          or System.Security.SecurityException)
        {
            if (temporaryPath.Length > 0)
            {
                try
                {
                    File.Delete(temporaryPath);
                }
                catch (Exception cleanupException) when (cleanupException is IOException or UnauthorizedAccessException
                                                          or System.Security.SecurityException)
                {
                    log?.Warn("ui.008", $"the temporary session record could not be removed: "
                                        + $"{cleanupException.GetType().Name}: {cleanupException.Message}");
                }
            }

            log?.Warn(
                "ui.008",
                $"the session record could not be written{(path.Length == 0 ? "" : $" to {path}")}: "
                + $"{exception.GetType().Name}: {exception.Message}; "
                + (existingPath is null
                    ? "the lifecycle result stands and this record is missing, which is a fact about the reports "
                      + "directory and not about the guest"
                    : "the lifecycle result stands and the previous snapshot remains, but its teardown update is "
                      + "missing, which is a fact about the reports directory and not about the guest"));
            return null;
        }
    }
}
