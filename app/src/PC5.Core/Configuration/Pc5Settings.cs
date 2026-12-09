namespace Pc5.Core.Configuration;

/// <summary>
/// PC5's settings, versioned on disk.
///
/// Two rules, both load-bearing: a settings file never stores a path to proprietary Sony
/// firmware as a claim that the firmware exists (it stores a path, and the path is checked
/// at use time and reported honestly), and settings that cannot be read or parsed are not
/// silently replaced -- this launch fails, and defaults are available only on a later launch
/// after a malformed file has been quarantined or a missing file is observed.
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

    /// <summary>
    /// The digest the bytes at <see cref="FirmwarePath"/> are expected to have, if anybody has one: a bare
    /// 64-digit SHA-256 or the <c>sha256:&lt;hex&gt;</c> spelling. Optional, and never defaulted.
    /// </summary>
    /// <remarks>
    /// The absence is a finding, not a gap: with nothing configured the report says so, and the integrity
    /// state is <c>not_requested</c> — which is the honest answer and the reason this field may not be given
    /// a value derived from the file it is meant to check. A settings file that carried a digest computed from
    /// whatever happens to be on disk would be a verification of nothing, and would look identical in the
    /// report to a real one. <see cref="FirmwareExpectedSizeBytes"/> optionally adds the independently sourced
    /// payload byte count; it requires this digest and is compared without being inferred from the file.
    /// This is the same rule <see cref="GuestImageRecord"/> and <see cref="SystemImageIntake"/> are built on:
    /// the configuration names an expectation, and the measurement decides whether it holds.
    /// </remarks>
    public string? FirmwareExpectedSha256 { get; init; }

    /// <summary>
    /// Optional expected payload size in bytes. This is a separate declaration from the digest and must come
    /// from the same trusted source; it is never inferred from <see cref="FirmwarePath"/>. When the configured
    /// path is an LFS pointer, this is compared with the pointer's claimed payload size, not with the pointer
    /// text's on-disk length.
    /// </summary>
    public long? FirmwareExpectedSizeBytes { get; init; }

    /// <summary>Log verbosity: Trace, Debug, Info, Warn or Error.</summary>
    public string LogLevel { get; init; } = "Info";

    /// <summary>
    /// Whether <paramref name="value"/> is shaped like a SHA-256 at all, in either spelling the tooling uses.
    /// </summary>
    /// <remarks>
    /// Shape, not truth: this says a string could be a digest, never that any file matches it. It exists so a
    /// typo (40 digits, a copy that lost a character) is refused at the settings boundary instead of arriving
    /// at the report as a mismatch — a mismatch is a statement about bytes, and a truncated digest would print
    /// one. A label is checked for the same reason and a sharper one: <c>sha1:&lt;64 hex&gt;</c> is not short,
    /// so a length test waves it through, and the reader then strips the label and compares a number the caller
    /// named as something else. That is not a typo being forgiven, it is a different digest being adopted, and
    /// it prints as a mismatch about bytes that were never claimed. So a prefix is only forgiven when it says
    /// the thing the field holds; <c>md5:</c>, <c>sha512:</c> and an empty label are refused rather than
    /// normalised away.
    /// </remarks>
    public static bool IsExpectedDigestShape(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return false;
        }

        var text = value.Trim();
        var colon = text.IndexOf(':');
        if (colon >= 0)
        {
            if (!text[..colon].Equals("sha256", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            text = text[(colon + 1)..];
        }

        if (text.Length != 64)
        {
            return false;
        }

        foreach (var character in text)
        {
            if (!Uri.IsHexDigit(character))
            {
                return false;
            }
        }

        return true;
    }

    /// <summary>Refuse nonsense at the boundary instead of passing it to a backend.</summary>
    public IReadOnlyList<string> Problems()
    {
        var problems = new List<string>();
        if (Version != CurrentVersion)
        {
            problems.Add($"version is {Version}, this build writes {CurrentVersion}");
        }

        if (!string.IsNullOrWhiteSpace(FirmwareExpectedSha256) && !IsExpectedDigestShape(FirmwareExpectedSha256))
        {
            problems.Add("firmwareExpectedSha256 is neither 64 hex digits nor a `sha256:<64 hex>` pair, so it "
                + "is not a SHA-256 expectation anything in this build could honour; a digest labelled as "
                + "another algorithm is a different claim, not a shorter form of this one");
        }

        if (FirmwareExpectedSizeBytes is < 0)
        {
            problems.Add("firmwareExpectedSizeBytes cannot be negative");
        }

        if (FirmwareExpectedSizeBytes is not null && !IsExpectedDigestShape(FirmwareExpectedSha256))
        {
            problems.Add("firmwareExpectedSizeBytes requires a valid firmwareExpectedSha256; a byte count alone "
                + "cannot establish payload identity");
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
