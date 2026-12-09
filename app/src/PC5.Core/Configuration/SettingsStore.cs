using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Pc5.Core.Errors;
using Pc5.Core.Logging;

namespace Pc5.Core.Configuration;

/// <summary>Where PC5 keeps its files, resolved the same way for every caller.</summary>
public static class Pc5Paths
{
    /// <summary>
    /// PC5_HOME wins, so a test or a portable install can point the whole application at a
    /// scratch directory. Otherwise the per-user local application data directory, which on
    /// Windows is %LOCALAPPDATA% and on other hosts its equivalent. PC5 never writes next to
    /// its own executable, and never into a Windows system directory.
    /// </summary>
    public static string Root()
    {
        var configured = Environment.GetEnvironmentVariable("PC5_HOME");
        if (!string.IsNullOrWhiteSpace(configured))
        {
            return System.IO.Path.GetFullPath(configured);
        }

        var local = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData,
            Environment.SpecialFolderOption.Create);
        return System.IO.Path.Combine(local, "PC5");
    }

    public static string SettingsFile() => System.IO.Path.Combine(Root(), "settings.json");

    public static string LogFile() => System.IO.Path.Combine(Root(), "logs", "pc5.log");

    public static string ReportsDirectory() => System.IO.Path.Combine(Root(), "reports");
}

/// <summary>
/// Reads and writes <see cref="Pc5Settings"/> as JSON on disk.
///
/// Save is atomic (temp file then move), so a power loss mid-write cannot leave a
/// half-written settings file that the next launch reads as configuration. A file that
/// cannot be parsed is moved to a non-overwriting .bad name (with a numeric suffix when
/// needed), then this launch is refused. The original is preserved, and a later launch can
/// use defaults only after the corrupt settings file has been moved out of the way.
/// </summary>
public sealed class SettingsStore
{
    private static readonly JsonSerializerOptions Json = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true,
    };

    private readonly ILog? log;
    private readonly ISettingsFileQuarantine fileQuarantine;

    public SettingsStore(ISettingsFileQuarantine fileQuarantine, string? directory = null, ILog? log = null)
    {
        ArgumentNullException.ThrowIfNull(fileQuarantine);
        DirectoryPath = directory ?? Pc5Paths.Root();
        this.log = log;
        this.fileQuarantine = fileQuarantine;
    }

    /// <summary>The directory holding settings.json. Named to avoid shadowing System.IO.Directory.</summary>
    public string DirectoryPath { get; }

    public string FilePath => System.IO.Path.Combine(DirectoryPath, "settings.json");

    public Pc5Settings Load()
    {
        FileStream stream;
        try
        {
            // Keep the opened file handle through parsing and quarantine. The Windows composition injects
            // a service that opens the current path with delete access, compares its file id to this parse
            // handle, then renames the checked handle itself; FileShare.Delete is needed for that operation.
            // A path-only File.Move here could quarantine a replacement instead of the bytes parsed above.
            stream = new FileStream(FilePath, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
        }
        catch (FileNotFoundException)
        {
            return DefaultsForMissingFile();
        }
        catch (DirectoryNotFoundException)
        {
            return DefaultsForMissingFile();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                             or ArgumentException or NotSupportedException
                                             or System.Security.SecurityException)
        {
            throw CreateSettingsReadFailure(exception);
        }

        Pc5Settings? loaded;
        using (stream)
        {
            string text;
            try
            {
                using var reader = new StreamReader(
                    stream, Encoding.UTF8, detectEncodingFromByteOrderMarks: true, bufferSize: 1024, leaveOpen: true);
                text = reader.ReadToEnd();
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                                 or System.Security.SecurityException)
            {
                throw CreateSettingsReadFailure(exception);
            }

            try
            {
                loaded = JsonSerializer.Deserialize<Pc5Settings>(text, Json);
            }
            catch (JsonException exception)
            {
                var quarantined = QuarantineCorruptSettings(stream);
                var disposition = quarantined is null
                    ? $"quarantine did not complete; inspect {FilePath} and its .bad siblings "
                        + "because the final location is unknown"
                    : $"the corrupt file was preserved at {quarantined}";
                log?.Error("cfg.002",
                    $"settings file contains invalid JSON ({exception.Message}); application startup aborted; "
                    + disposition);

                var nextStep = quarantined is null
                    ? $"inspect {FilePath} and its .bad siblings; repair or move any settings file found, then re-run; "
                        + "this launch failed before defaults could be used"
                    : $"review {quarantined}; restore a repaired file as {FilePath} "
                        + "or leave it quarantined, then re-run; this launch failed before defaults could be used";
                throw new Pc5Exception(
                    Pc5ErrorCategory.Configuration,
                    $"the settings file at {FilePath} is not valid JSON: {exception.Message}",
                    nextStep,
                    exception);
            }
        }

        if (loaded is null)
        {
            log?.Warn("cfg.003", "settings file parsed as null; defaults used");
            return new Pc5Settings();
        }

        var problems = loaded.Problems();
        foreach (var problem in problems)
        {
            log?.Warn("cfg.004", $"settings problem: {problem}");
        }

        return loaded;
    }

    private Pc5Settings DefaultsForMissingFile()
    {
        log?.Debug("cfg.001", $"no settings file at {FilePath}; using defaults");
        return new Pc5Settings();
    }

    private Pc5Exception CreateSettingsReadFailure(Exception exception)
    {
        log?.Error("cfg.002",
            $"settings file could not be read ({exception.Message}); application startup aborted; "
            + "no quarantine was attempted");
        return new Pc5Exception(
            Pc5ErrorCategory.Configuration,
            $"the settings file at {FilePath} could not be read: {exception.Message}",
            $"restore read access to {FilePath} or move it manually, then re-run; "
            + "this launch failed before defaults could be used",
            exception);
    }

    /// <summary>
    /// Move malformed settings to the first available quarantine name through the injected
    /// non-overwriting service. An occupied file or directory is preserved and the next
    /// numbered sibling is tried instead.
    /// </summary>
    private string? QuarantineCorruptSettings(FileStream parsedStream)
    {
        for (var suffix = 0; ; suffix++)
        {
            var quarantined = suffix == 0
                ? FilePath + ".bad"
                : FilePath + $".bad.{suffix}";
            var result = fileQuarantine.TryMoveOpenedFile(parsedStream, FilePath, quarantined);
            if (result == SettingsQuarantineMoveResult.Moved)
            {
                return quarantined;
            }

            if (result != SettingsQuarantineMoveResult.DestinationExists)
            {
                return null;
            }

            // Never replace an earlier quarantine; keep searching for an unused name.
        }
    }

    public void Save(Pc5Settings settings)
    {
        var problems = settings.Problems();
        if (problems.Count > 0)
        {
            throw new Pc5Exception(
                Pc5ErrorCategory.Configuration,
                "refused to write settings that this build would not accept: " + string.Join("; ", problems),
                "correct the values; PC5 does not persist configuration it would have to reject on load");
        }

        System.IO.Directory.CreateDirectory(DirectoryPath);
        var temporary = FilePath + ".tmp";
        File.WriteAllText(temporary, JsonSerializer.Serialize(settings, Json));
        File.Move(temporary, FilePath, overwrite: true);
        log?.Info("cfg.005", $"settings written to {FilePath}");
    }
}
