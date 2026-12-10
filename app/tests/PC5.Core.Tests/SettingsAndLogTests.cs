using System.Text.Json;
using Pc5.App.Platform;
using Pc5.Core.Configuration;
using Pc5.Core.Errors;
using Pc5.Core.Logging;
using Xunit;

namespace Pc5.Core.Tests;

public class SettingsAndLogTests : IDisposable
{
    private readonly string directory;

    public SettingsAndLogTests() =>
        directory = Path.Combine(Path.GetTempPath(), "pc5-tests-" + Guid.NewGuid().ToString("N"));

    private SettingsStore CreateStore(ILog? log = null)
    {
        ISettingsFileQuarantine quarantine = OperatingSystem.IsWindows()
            ? new WindowsSettingsFileQuarantine()
            : new PathSettingsFileQuarantine();
        return new SettingsStore(quarantine, directory, log);
    }

    [Fact]
    public void AbsentSettingsYieldDefaultsThatAreValid()
    {
        var settings = CreateStore().Load();

        Assert.Equal("test-backend", settings.Backend);
        Assert.True(settings.IsValid);
        Assert.Equal(Pc5Settings.CurrentVersion, settings.Version);
    }

    [Fact]
    public void SettingsSurviveAWriteAndReadWithoutLosingAnything()
    {
        var store = CreateStore();
        var written = new Pc5Settings
        {
            Backend = "test-backend",
            GuestMemoryMiB = 4096,
            GuestProcessors = 4,
            LogLevel = "Debug",
            FirmwarePath = "/secure/PS5UPDATE.PUP",
        };

        store.Save(written);
        var read = store.Load();

        Assert.Equal(written, read);
        Assert.Equal("/secure/PS5UPDATE.PUP", read.FirmwarePath);
    }

    /// <summary>
    /// The expectation a digest comparison needs has to survive the disk, and a malformed one has to be
    /// refused before it reaches a report.
    /// </summary>
    /// <remarks>
    /// Two halves, both about the settings file rather than the comparison. The first matters because the
    /// probe reads the expectation out of a loaded settings object: a property that does not round-trip is a
    /// feature that silently never happens, and <c>Supported</c> would sit at <c>null</c> forever with no
    /// error anywhere. The second matters because a digest with a character lost is not a weaker expectation,
    /// it is a different claim — the report would print <c>mismatch</c>, which is a statement about bytes,
    /// when the true statement is that nobody wrote a valid expectation down.
    /// </remarks>
    [Fact]
    public void AFirmwareExpectationRoundTripsAndAMalformedOneIsRefusedAtTheBoundary()
    {
        const string Oid = "42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb";
        var store = CreateStore();
        var written = new Pc5Settings
        {
            FirmwarePath = "/secure/PS5UPDATE.PUP",
            FirmwareExpectedSha256 = $"sha256:{Oid}",
            FirmwareExpectedSizeBytes = 1423697408L,
        };

        store.Save(written);
        var read = store.Load();

        Assert.Equal(written, read);
        Assert.Equal($"sha256:{Oid}", read.FirmwareExpectedSha256);
        Assert.Equal(1423697408L, read.FirmwareExpectedSizeBytes);
        Assert.Empty(read.Problems());

        var sizeWithoutDigest = new Pc5Settings { FirmwareExpectedSizeBytes = 1423697408L };
        Assert.Contains(sizeWithoutDigest.Problems(), problem =>
            problem.Contains("requires a valid firmwareExpectedSha256", StringComparison.Ordinal));
        Assert.Throws<Pc5Exception>(() => store.Save(sizeWithoutDigest));
        Assert.Equal(written, store.Load());

        var negativeSize = written with { FirmwareExpectedSizeBytes = -1 };
        Assert.Contains(negativeSize.Problems(), problem =>
            problem.Contains("cannot be negative", StringComparison.Ordinal));

        // The bare spelling is the one the pointer file itself uses inside its `oid sha256:` line, and both
        // are accepted because refusing one would mean the value in the repository's own declaration had to be
        // rewritten by hand to be usable — the kind of transcription this subsystem exists to avoid.
        Assert.True(Pc5Settings.IsExpectedDigestShape(Oid));
        Assert.True(Pc5Settings.IsExpectedDigestShape($"sha256:{Oid}"));
        Assert.True(Pc5Settings.IsExpectedDigestShape($"  SHA256:{Oid.ToUpperInvariant()}  "));

        // Three of these are the same number with a different label on it. That is the family of input a length
        // check cannot see: `sha1:` + 64 hex digits is 64 hex digits once the prefix is stripped, so a reader
        // that strips first and checks second accepts a digest the caller named as something else, and the
        // report then prints a mismatch — a claim about bytes — about a value that never claimed to be a
        // SHA-256. Run `46719632065`/`46719632331` found this by asserting what the rule's own doc comment and
        // the CLI's own `--help` already promised (`bare hex, or sha256:<hex>`).
        foreach (var malformed in new[]
                 {
                     Oid[..63], Oid + "0", Oid[..40], "the real one", "sha256:",
                     $"sha256 :{Oid}", $"sha256: {Oid}", $"sha1:{Oid}", $"md5:{Oid}", $"sha512:{Oid}",
                     $":{Oid}", $"sha1:{Oid[..40]}",
                 })
        {
            Assert.False(Pc5Settings.IsExpectedDigestShape(malformed), $"accepted as a digest: {malformed}");
            var rejected = new Pc5Settings { FirmwareExpectedSha256 = malformed };
            // `Assert.Contains(IEnumerable<T>, Predicate<T>)` has no custom-message overload in the xUnit
            // this image ships (run `46715292240` said so twice: CS1660 on the lambda and CS1503 on the
            // string, which is the compiler trying to bind the third argument as an equality comparer), so
            // the refusal is asserted as a predicate over the list. Same claim, one overload the image has.
            Assert.True(rejected.Problems().Any(problem =>
                            problem.Contains("firmwareExpectedSha256", StringComparison.Ordinal)),
                        $"a malformed expectation reached the report instead of the boundary: {malformed}");
            // The file on disk is the one the valid write above produced, and it has to stay exactly that:
            // `Save()` validates before it touches anything, so a rejected write leaves the previous settings
            // alone rather than deleting or truncating them. Asserting `!File.Exists` here — which is what the
            // first version of this case did, copying the shape of `InvalidSettingsAreRefusedAtTheBoundary`,
            // whose store has never had a successful write — failed on `46718014586` for the best reason a
            // test can fail for: the file was there, and it was right.
            Assert.True(File.Exists(store.FilePath), "the settings file the valid write produced is gone");
            Assert.Equal($"sha256:{Oid}", store.Load().FirmwareExpectedSha256);
        }

        // And the absence stays legal. A default that invented an expectation — or a reader who assumed that
        // an empty field meant "no digest exists" rather than "nobody configured one" — would be the
        // circular comparison the fixture's whole layout is written against.
        Assert.Empty(new Pc5Settings { FirmwarePath = "/secure/PS5UPDATE.PUP" }.Problems());
        Assert.False(Pc5Settings.IsExpectedDigestShape(null));
        Assert.False(Pc5Settings.IsExpectedDigestShape("   "));
    }

    [Fact]
    public void InvalidSettingsAreRefusedAtTheBoundary()
    {
        var store = CreateStore();
        var error = Assert.Throws<Pc5Exception>(() => store.Save(new Pc5Settings { GuestMemoryMiB = 4 }));

        Assert.Equal(Pc5ErrorCategory.Configuration, error.Category);
        Assert.False(File.Exists(store.FilePath));
    }

    [Fact]
    public void AHostWithFewerProcessorsThanConfiguredIsReportedNotSilentlyAccepted()
    {
        var settings = new Pc5Settings { GuestProcessors = 1 + (Environment.ProcessorCount * 4) };
        Assert.Contains(settings.Problems(), problem => problem.Contains("guestProcessors", StringComparison.Ordinal));
    }

    [Fact]
    public void MalformedSettingsAreQuarantinedAndRefuseThisStartup()
    {
        Directory.CreateDirectory(directory);
        var original = System.Text.Encoding.UTF8.GetBytes("{ this is not json");
        var settingsPath = Path.Combine(directory, "settings.json");
        var quarantinedPath = settingsPath + ".bad";
        File.WriteAllBytes(settingsPath, original);
        var log = new MemoryLog();

        var store = CreateStore(log);
        var error = Assert.Throws<Pc5Exception>(() => store.Load());

        Assert.Equal(Pc5ErrorCategory.Configuration, error.Category);
        Assert.False(File.Exists(settingsPath), "the malformed source must be moved before a later load can use defaults");
        Assert.Equal(original, File.ReadAllBytes(quarantinedPath));
        Assert.Contains(quarantinedPath, error.NextStep, StringComparison.Ordinal);
        Assert.Contains("failed before defaults could be used", error.NextStep, StringComparison.Ordinal);
        Assert.True(log.Contains("invalid JSON"));
        Assert.True(log.Contains("application startup aborted"));
        Assert.False(log.Contains("defaults used"), "a failed launch must not log that defaults were used");
    }

    [Fact]
    public void WindowsQuarantineMovesTheExactParsedFileWhenTheDestinationIsFree()
    {
        if (!OperatingSystem.IsWindows())
        {
            return;
        }

        Directory.CreateDirectory(directory);
        var settingsPath = Path.Combine(directory, "settings.json");
        var quarantinePath = settingsPath + ".bad";
        var original = System.Text.Encoding.UTF8.GetBytes("{ parsed corrupt bytes");
        File.WriteAllBytes(settingsPath, original);
        using var parsed = new FileStream(settingsPath, FileMode.Open, FileAccess.Read,
            FileShare.Read | FileShare.Delete);
        var quarantine = new WindowsSettingsFileQuarantine();

        var result = quarantine.TryMoveOpenedFile(parsed, settingsPath, quarantinePath);

        Assert.True(result == SettingsQuarantineMoveResult.Moved,
            $"expected Moved, received {result}: {quarantine.LastFailure ?? "no native failure was recorded"}");
        Assert.False(File.Exists(settingsPath));
        var siblings = string.Join(", ", Directory.EnumerateFileSystemEntries(directory).Select(Path.GetFileName));
        Assert.True(File.Exists(quarantinePath), $"the renamed handle was not found at the destination; siblings: {siblings}");
        Assert.Equal(original, File.ReadAllBytes(quarantinePath));
    }

    [Fact]
    public void WindowsQuarantineDoesNotMoveAReplacementInsteadOfTheParsedFile()
    {
        // This race is specific to the Windows sharing/rename contract used by the shipped app. On other
        // hosts the portable core uses the path-based fallback, so this native-handle regression is not run.
        if (!OperatingSystem.IsWindows())
        {
            return;
        }

        Directory.CreateDirectory(directory);
        var settingsPath = Path.Combine(directory, "settings.json");
        var quarantinePath = settingsPath + ".bad";
        File.WriteAllText(settingsPath, "{ parsed corrupt bytes");
        using var parsed = new FileStream(settingsPath, FileMode.Open, FileAccess.Read,
            FileShare.Read | FileShare.Delete);

        // Delete sharing permits the path to be replaced while the parser still holds the original handle.
        // The quarantine helper must compare file ids and refuse to move this new content.
        File.Delete(settingsPath);
        const string replacement = "replacement must stay at settings.json\n";
        File.WriteAllText(settingsPath, replacement);

        var result = new WindowsSettingsFileQuarantine().TryMoveOpenedFile(parsed, settingsPath, quarantinePath);

        Assert.Equal(SettingsQuarantineMoveResult.SourceChanged, result);
        Assert.Equal(replacement, File.ReadAllText(settingsPath));
        Assert.False(File.Exists(quarantinePath));
    }

    [Fact]
    public void WindowsQuarantineRefusesASettingsFileThatIsAReparsePoint()
    {
        if (!OperatingSystem.IsWindows())
        {
            return;
        }

        Directory.CreateDirectory(directory);
        var targetPath = Path.Combine(directory, "settings-target.json");
        var sourcePath = Path.Combine(directory, "settings.json");
        var quarantinePath = sourcePath + ".bad";
        const string targetContents = "{ target bytes remain in place\n";
        File.WriteAllText(targetPath, targetContents);
        File.CreateSymbolicLink(sourcePath, targetPath);
        using var parsed = new FileStream(sourcePath, FileMode.Open, FileAccess.Read,
            FileShare.Read | FileShare.Delete);

        var result = new WindowsSettingsFileQuarantine().TryMoveOpenedFile(parsed, sourcePath, quarantinePath);

        Assert.Equal(SettingsQuarantineMoveResult.SourceChanged, result);
        Assert.Equal(targetContents, File.ReadAllText(sourcePath));
        Assert.Equal(targetContents, File.ReadAllText(targetPath));
        Assert.False(File.Exists(quarantinePath));
    }

    [Fact]
    public void ExistingBadAndNumberedFilesAreNeverOverwrittenWhenCorruptSettingsAreQuarantined()
    {
        Directory.CreateDirectory(directory);
        var settingsPath = Path.Combine(directory, "settings.json");
        var firstQuarantine = settingsPath + ".bad";
        var secondQuarantine = firstQuarantine + ".1";
        var nextQuarantine = firstQuarantine + ".2";
        var malformed = System.Text.Encoding.UTF8.GetBytes("{ second corrupt file");
        var priorEvidence = System.Text.Encoding.UTF8.GetBytes("preserve this earlier quarantine\n");
        var numberedEvidence = System.Text.Encoding.UTF8.GetBytes("preserve the numbered quarantine too\n");
        File.WriteAllBytes(settingsPath, malformed);
        File.WriteAllBytes(firstQuarantine, priorEvidence);
        File.WriteAllBytes(secondQuarantine, numberedEvidence);

        var store = CreateStore();
        var error = Assert.Throws<Pc5Exception>(() => store.Load());

        Assert.Equal(Pc5ErrorCategory.Configuration, error.Category);
        Assert.Equal(priorEvidence, File.ReadAllBytes(firstQuarantine));
        Assert.Equal(numberedEvidence, File.ReadAllBytes(secondQuarantine));
        Assert.Equal(malformed, File.ReadAllBytes(nextQuarantine));
        Assert.False(File.Exists(settingsPath));
        Assert.Contains(nextQuarantine, error.NextStep, StringComparison.Ordinal);
        Assert.Contains("failed before defaults could be used", error.NextStep, StringComparison.Ordinal);
    }

    [Fact]
    public void AnUnreadableSettingsPathDoesNotSilentlyLoadDefaults()
    {
        Directory.CreateDirectory(directory);
        var settingsPath = Path.Combine(directory, "settings.json");
        Directory.CreateDirectory(settingsPath);
        var log = new MemoryLog();
        var store = CreateStore(log);

        var error = Assert.Throws<Pc5Exception>(() => store.Load());

        Assert.Equal(Pc5ErrorCategory.Configuration, error.Category);
        Assert.Contains("could not be read", error.Message, StringComparison.Ordinal);
        Assert.Contains("failed before defaults could be used", error.NextStep, StringComparison.Ordinal);
        Assert.True(log.Contains("application startup aborted"));
        Assert.False(log.Contains("using defaults"), "an unreadable settings path must not be treated as absent");
        Assert.True(Directory.Exists(settingsPath), "the path that could not be read must not be removed");
    }

    [Fact]
    public void ASecondSettingsLoadAfterSuccessfulQuarantineUsesValidatedDefaults()
    {
        Directory.CreateDirectory(directory);
        var settingsPath = Path.Combine(directory, "settings.json");
        File.WriteAllText(settingsPath, "{ this is not json");
        var store = CreateStore();

        var firstLoad = Assert.Throws<Pc5Exception>(() => store.Load());
        Assert.Equal(Pc5ErrorCategory.Configuration, firstLoad.Category);
        Assert.True(File.Exists(settingsPath + ".bad"));
        Assert.False(File.Exists(settingsPath));

        // This is a separate subsequent load after quarantine, not evidence that the failed first app launch recovered.
        var secondLoad = store.Load();
        Assert.Equal("test-backend", secondLoad.Backend);
        Assert.True(secondLoad.IsValid);
        Assert.Equal(Pc5Settings.CurrentVersion, secondLoad.Version);
    }

    [Fact]
    public void ARelativeStorageDirectoryIsRejectedBecauseGuestStorageMustBeIsolated()
    {
        var settings = new Pc5Settings { StorageDirectory = "guest-disks" };
        Assert.Contains(settings.Problems(), problem => problem.Contains("absolute path", StringComparison.Ordinal));
    }

    [Fact]
    public void TheLevelFilterCountsWhatItRefused()
    {
        var path = Path.Combine(directory, "logs", "pc5.log");
        using (var log = new FileLog(path, LogLevel.Warn))
        {
            log.Debug("t.001", "below the filter");
            log.Warn("t.002", "kept");
            log.Error("t.003", "kept too");
            Assert.Equal(1, log.Suppressed);
            Assert.Equal(2, log.Tail().Split('\n').Where(line => line.Length > 0).Count());
        }

        var text = File.ReadAllText(path);
        Assert.Contains("[t.002]", text, StringComparison.Ordinal);
        Assert.DoesNotContain("[t.001]", text, StringComparison.Ordinal);
    }

    [Fact]
    public void EveryLogLineCarriesAnEventId()
    {
        using var log = new FileLog(Path.Combine(directory, "id.log"), LogLevel.Trace);
        Assert.Throws<ArgumentException>(() => log.Write(LogLevel.Info, " ", "no id"));
    }

    [Fact]
    public void AWriteFailureIsToldToTheCallerInsteadOfVanishing()
    {
        // A parent path that exists as a *file* cannot be created as a directory, so the
        // writer really does fail: the test proves the callback fires, not that a path looked odd.
        Directory.CreateDirectory(directory);
        var blocker = Path.Combine(directory, "blocker");
        File.WriteAllText(blocker, "not a directory");
        var reported = new List<string>();
        var path = Path.Combine(blocker, "pc5.log");
        using (var log = new FileLog(path, LogLevel.Info, reported.Add))
        {
            log.Info("t.010", "one line");
        }

        Assert.Single(reported);
        Assert.Contains("log write", reported[0], StringComparison.Ordinal);
    }

    public void Dispose()
    {
        try
        {
            if (Directory.Exists(directory))
            {
                System.IO.Directory.Delete(directory, recursive: true);
            }
        }
        catch (IOException)
        {
            // A leftover temp directory is not a test failure worth hiding.
        }
    }
}

/// <summary>Two seams PC5 must not get wrong: unknown is not false, and a duplicate service is a bug.</summary>
public class CapabilityAndServiceTests
{
    [Fact]
    public async Task UnknownFindingsAreRenderedAsUnknownAndListed()
    {
        var capabilities = await new Pc5.Core.Diagnostics.RuntimeHostProbe().DetectAsync();

        Assert.Contains("unknown", Pc5.Core.Diagnostics.HostCapabilityReport.ToText(capabilities), StringComparison.Ordinal);
        Assert.Contains(capabilities.Unknowns, name => name == "cpu-features");
        Assert.False(capabilities.FullyDetermined);
        Assert.Contains("does not", Pc5.Core.Diagnostics.HostCapabilityReport.ToText(capabilities), StringComparison.Ordinal);
    }

    [Fact]
    public async Task HostCpuidInventoryIsPresentButBoundedToThisProcess()
    {
        var capabilities = await new Pc5.Core.Diagnostics.RuntimeHostProbe().DetectAsync();
        var finding = Assert.Single(capabilities.Findings.Where(item => item.Name == "host-cpuid-identification"));

        Assert.Contains("process-architecture=", finding.Evidence, StringComparison.Ordinal);
        Assert.Contains("host CPUID registers only", finding.NotProven, StringComparison.Ordinal);
        Assert.Contains("generic QEMU profile", finding.NotProven, StringComparison.Ordinal);
        Assert.Contains("genuine PS5 CPU compatibility", finding.NotProven, StringComparison.Ordinal);
        Assert.Contains(capabilities.Unknowns, name => name == "cpu-features");

        var instructionSets = Assert.Single(capabilities.Findings.Where(item => item.Name == "host-instruction-sets"));
        Assert.False(instructionSets.Supported);
        Assert.Contains("not passed through as the guest CPU mask", instructionSets.Meaning, StringComparison.Ordinal);
        Assert.Contains("select a QEMU model separately", instructionSets.Meaning, StringComparison.Ordinal);
        Assert.Contains("guest's CPUID surface", instructionSets.NotProven, StringComparison.Ordinal);
    }

    [Fact]
    public void TheReportNeverClaimsGuestExecution()
    {
        var capabilities = new Pc5.Core.Diagnostics.HostCapabilities
        {
            OsDescription = "Test",
            ProcessArchitecture = "X64",
            LogicalProcessors = 2,
            TotalMemoryMiB = 1024,
            Findings = new[]
            {
                new Pc5.Core.Diagnostics.CapabilityFinding
                {
                    Name = "probe",
                    Supported = false,
                    Evidence = "a unit test",
                    Meaning = "nothing",
                    NotProven = "PS5 execution",
                },
            },
        };

        var text = Pc5.Core.Diagnostics.HostCapabilityReport.ToText(capabilities);
        Assert.Contains("says nothing about whether any", text, StringComparison.Ordinal);
        Assert.Contains("does not   : PS5 execution", text, StringComparison.Ordinal);
        Assert.Contains("\"supported\": false", Pc5.Core.Diagnostics.HostCapabilityReport.ToJson(capabilities).Replace("\r\n", "\n"), StringComparison.Ordinal);
    }

    [Fact]
    public void OneContractHasExactlyOneOwner()
    {
        var registry = new Pc5.Core.Services.ServiceRegistry();
        registry.Register<Pc5.Core.Logging.ILog>(new MemoryLog());

        var duplicate = Assert.Throws<Pc5Exception>(() => registry.Register<Pc5.Core.Logging.ILog>(new MemoryLog()));
        Assert.Equal(Pc5ErrorCategory.Internal, duplicate.Category);
        Assert.True(registry.TryResolve<Pc5.Core.Logging.ILog>(out var found));
        Assert.NotNull(found);
        Assert.False(registry.TryResolve<Pc5.Core.Execution.IExecutionEngine>(out var missing));
        Assert.Null(missing);
        Assert.Throws<Pc5Exception>(() => registry.Resolve<Pc5.Core.Execution.IExecutionEngine>());
    }
}
