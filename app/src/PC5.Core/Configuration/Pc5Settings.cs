namespace Pc5.Core.Configuration;

/// <summary>
/// PC5's settings, versioned on disk.
///
/// Two rules, both load-bearing: a settings file never stores a path to proprietary Sony
/// firmware as a claim that the firmware exists (it stores a path, and the path is checked
/// at use time and reported honestly), and an unreadable file is not silently replaced --
/// it is reported, backed up, and the defaults are used so the application still starts.
/// </summary>
public sealed record Pc5Settings
{
    public const int CurrentVersion = 1;

    /// <summary>The backend ids <c>HostComposition</c> can build, and the only ones worth accepting here. The
    /// set is a string list rather than an enum because these are the ids the engine itself reports, and an
    /// enum would be a second name for the same thing free to drift from the first.</summary>
    public static readonly IReadOnlySet<string> KnownBackends =
        new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "test-backend", "qemu-generic-guest" };

    /// <summary>Schema version, so a future migration can tell what it is reading.</summary>
    public int Version { get; init; } = CurrentVersion;

    /// <summary>
    /// Execution backend id. "test-backend" is what this build ships and defaults to;
    /// "qemu-generic-guest" runs a generic guest through the production emulator backend and needs
    /// <see cref="GuestImageRecord"/> to point at a builder record. Any other name reaches an engine that refuses
    /// to do anything, because the alternative -- quietly falling back to the test backend -- would let a typo
    /// look like a lifecycle that had run.
    /// </summary>
    public string Backend { get; init; } = "test-backend";

    /// <summary>The emulator the guest backend starts. A command name or an absolute path, checked by the
    /// launcher at start time and reported honestly when it does not answer `--version`.</summary>
    public string EmulatorPath { get; init; } = "qemu-system-x86_64";

    /// <summary>
    /// The builder's <c>guest-evidence.json</c> for the image to run. It is the only way this build learns an
    /// image's digest, kind and completion line, and it is deliberately a path to a record rather than the values
    /// themselves: a settings file that carried its own digest would be an invitation to write one that matched
    /// whatever was on disk.
    /// </summary>
    public string? GuestImageRecord { get; init; }

    /// <summary>
    /// Path to a <c>pc5-system-image/1</c> intake descriptor naming a candidate system image: an identity,
    /// a payload path, and the payload's declared SHA-256 and byte count. Optional, and never defaulted:
    /// with no descriptor the application reports that intake is not configured, because a guessed path is
    /// how a missing payload turns into a quiet success. Like <see cref="GuestImageRecord"/> this is a path
    /// to a record rather than the values themselves, so a settings file cannot carry a digest chosen to
    /// match whatever happens to be on disk. What a descriptor may name is limited by the intake itself:
    /// PS5 system software is refused before it is read, hashed or copied.
    /// </summary>
    public string? SystemImageIntake { get; init; }

    /// <summary>How long the guest backend waits for its marker before calling the attempt a failure.</summary>
    public int BootTimeoutSeconds { get; init; } = 180;

    /// <summary>Guest memory request in mebibytes. A request, not a promise about contiguity.</summary>
    public int GuestMemoryMiB { get; init; } = 512;

    /// <summary>Guest vCPU count, bounded by validation below.</summary>
    public int GuestProcessors { get; init; } = 2;

    /// <summary>Directory holding guest-visible virtual disks, isolated from host system files.</summary>
    public string? StorageDirectory { get; init; }

    /// <summary>Optional path to a firmware package for integrity verification. Never its contents.</summary>
    public string? FirmwarePath { get; init; }

    /// <summary>Log verbosity: Trace, Debug, Info, Warn or Error.</summary>
    public string LogLevel { get; init; } = "Info";

    /// <summary>Refuse nonsense at the boundary instead of passing it to a backend.</summary>
    public IReadOnlyList<string> Problems()
    {
        var problems = new List<string>();
        if (Version != CurrentVersion)
        {
            problems.Add($"version is {Version}, this build writes {CurrentVersion}");
        }

        if (GuestMemoryMiB < 128 || GuestMemoryMiB > 32768)
        {
            problems.Add($"guestMemoryMiB {GuestMemoryMiB} is outside the 128..32768 range this build validates");
        }

        if (GuestProcessors < 1 || GuestProcessors > Math.Max(1, Environment.ProcessorCount))
        {
            problems.Add($"guestProcessors {GuestProcessors} is outside 1..{Math.Max(1, Environment.ProcessorCount)} on this host");
        }

        if (string.IsNullOrWhiteSpace(Backend))
        {
            problems.Add("backend must name an execution backend");
        }
        else if (!KnownBackends.Contains(Backend.Trim().ToLowerInvariant()))
        {
            problems.Add($"backend '{Backend}' names no engine this build composes "
                         + $"({string.Join(", ", KnownBackends)})");
        }

        if (string.IsNullOrWhiteSpace(EmulatorPath))
        {
            problems.Add("emulatorPath must name the program that will run a guest");
        }

        if (GuestImageRecord is { Length: > 0 } record && PathChecks.IsRelative(record))
        {
            problems.Add($"guestImageRecord {record} is not an absolute path; a record found by the working "
                         + "directory is a record that can change between two launches");
        }

        if (SystemImageIntake is { Length: > 0 } intake && PathChecks.IsRelative(intake))
        {
            problems.Add($"systemImageIntake {intake} is not an absolute path; an intake descriptor found by a "
                         + "relative path resolves against whichever directory the application happened to start "
                         + "in, which makes the file being classified a property of the launcher rather than of "
                         + "the settings a person edited");
        }

        if (BootTimeoutSeconds < 5 || BootTimeoutSeconds > 3600)
        {
            problems.Add($"bootTimeoutSeconds {BootTimeoutSeconds} is outside the 5..3600 range this build "
                         + "validates; a boot that needs longer is a measurement to file, not a bound to widen");
        }

        if (!Enum.TryParse<Logging.LogLevel>(LogLevel, ignoreCase: true, out _))
        {
            problems.Add($"logLevel '{LogLevel}' is not one of Trace, Debug, Info, Warn, Error");
        }

        if (StorageDirectory is { Length: > 0 } directory && PathChecks.IsRelative(directory))
        {
            problems.Add($"storageDirectory {directory} is not an absolute path");
        }

        return problems;
    }

    public bool IsValid => Problems().Count == 0;
}

/// <summary>Path rules PC5 applies to configured locations.</summary>
internal static class PathChecks
{
    /// <summary>True when a configured directory is relative, which PC5 refuses for guest storage.</summary>
    public static bool IsRelative(string candidate) =>
        !System.IO.Path.IsPathFullyQualified(candidate);
}
