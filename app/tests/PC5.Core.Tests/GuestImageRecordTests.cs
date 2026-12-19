using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Configuration;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// EXP-BG, the application's half: reading the builder's record, and refusing everything that is not one.
///
/// These are the rules that keep <c>PC5.exe</c> from starting a process it cannot name, and they are the ones a
/// reader can check without a QEMU install or a guest image: an image's identity arrives from a file the builder
/// wrote, and a file that is missing, unreadable, incomplete or PS5-shaped ends in a refusal that says which.
/// The records below are built by hand in the shape <c>tools/guest_image.py</c> emits, so a change to that tool's
/// output shows up here as a red case rather than as a guest that silently stopped being verifiable.
/// </summary>
public sealed class GuestImageRecordTests : IDisposable
{
    private const string Marker = "PC5-GUEST-BOOT-COMPLETE";
    private readonly string directory;

    public GuestImageRecordTests()
    {
        directory = Path.Combine(Path.GetTempPath(), "pc5-guest-record-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
    }

    public void Dispose()
    {
        try
        {
            Directory.Delete(directory, recursive: true);
        }
        catch (IOException)
        {
            // A leftover temp directory is not a test failure, and this suite must not depend on deleting it.
        }
    }

    [Fact]
    public void ABuilderRecordLoadsIntoAnImageAMarkerAndACommandLine()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord());
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
        var read = loaded.Record!;

        Assert.Equal(Marker, read.BootMarker);
        Assert.Equal("0123456789abcdef", read.Nonce);
        Assert.Equal(Marker + " nonce=0123456789abcdef bootid=", read.ExpectedBootLine);
        Assert.Equal(GuestKind.GenericGuest, read.Image.Kind);
        Assert.Equal(new FileInfo(read.Initramfs.Path).Length, read.Initramfs.SizeBytes);
        Assert.Equal(Sha256(read.Initramfs.Path), read.Initramfs.Sha256);
        // The digest and size come out of the record and nowhere else, because the backend's comparison is only a
        // check if the value it compares was not produced by the same hand that is about to run the file.
        Assert.Matches("^[0-9a-f]{64}$", read.Image.Sha256);
        Assert.True(read.Image.SizeBytes > 0);
        // What the builder said about the bytes survives into the object the backend logs and the window prints;
        // the record's path is only ever a fallback, and it has its own case below. An `Origin` synthesised here
        // would be this file claiming to know where a kernel came from, which is the same class of overstatement
        // as hashing it here and calling the backend's comparison a check.
        Assert.Contains("the xunit fixture itself", read.Image.Origin, StringComparison.Ordinal);
    }

    [Fact]
    public void TheApplicationLaunchPlanCarriesTheRecordInitramfsAndExactMarkerLineIntoTheBackend()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord());
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
        var record = loaded.Record!;
        var plan = new GuestLaunchPlan
        {
            Record = record,
            Options = new EmulatedGuestOptions
            {
                Executable = "qemu-system-x86_64",
                SerialLogPath = Path.Combine(directory, "pc5-serial.log"),
            },
            SerialLogPath = Path.Combine(directory, "pc5-serial.log"),
        };

        var configuration = plan.ConfigurationFor(new Pc5Settings());

        Assert.Equal(record.ExpectedBootLine, configuration.ExpectedBootLine);
        Assert.Equal(record.BootMarker, configuration.BootMarker);
        Assert.Equal(record.Initramfs, configuration.GuestInitramfs);
    }

    [Fact]
    public void TheArgumentsFollowTheRecordAndNotTheCdromShapeTheOptionsDefaultTo()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord());
        var arguments = loaded.Record!.BuildArguments(
            new ExecutionConfiguration
            {
                BackendId = "qemu-generic-guest",
                GuestMemoryMiB = 256,
                GuestProcessors = 2,
            },
            Path.Combine(directory, "chosen-serial.log"),
            monitorOnStdin: true);
        var line = string.Join(" ", arguments);

        Assert.Contains("-kernel ", line, StringComparison.Ordinal);
        Assert.Contains("-initrd ", line, StringComparison.Ordinal);
        Assert.Contains("-append ", line, StringComparison.Ordinal);
        Assert.Contains("-serial file:" + Path.Combine(directory, "chosen-serial.log"), line, StringComparison.Ordinal);
        Assert.Contains("-monitor stdio", line, StringComparison.Ordinal);
        Assert.DoesNotContain("-cdrom", line, StringComparison.Ordinal);
        Assert.DoesNotContain("pflash", line, StringComparison.Ordinal);
        // Exactly one `-serial`, and it points at the path the *caller* passed. A second one, or a default read
        // from the record, would put a guest's output somewhere the reader never looks — which is how a boot
        // happens and is reported as a hang.
        Assert.Single(arguments.Where(argument => argument.StartsWith("-serial", StringComparison.Ordinal)));
    }

    [Fact]
    public void ProductionRecordCompositionUsesKernelAndInitramfsArgumentsAndOmitsConfiguredFirmwarePath()
    {
        var recordPath = WriteRecord();
        var settings = new Pc5Settings
        {
            Backend = GuestEngineFactory.BackendId,
            GuestImageRecord = recordPath,
            // A configuration value, not a real firmware input. The record-backed command line must not
            // silently turn this path into a pflash device or imply the record contains firmware.
            FirmwarePath = Path.Combine(directory, "synthetic-firmware-path-only"),
        };
        var (engine, plan, load) = GuestEngineFactory.Compose(
            new MemoryLog(), settings, new ExecutionStateMachine());

        Assert.IsType<EmulatedGuestBackend>(engine);
        Assert.Equal(EvidenceLevel.GenericGuest, engine.MaximumEvidenceLevel);
        Assert.True(load!.Succeeded, string.Join("; ", load.Problems));
        Assert.NotNull(plan);

        var configuration = plan!.ConfigurationFor(settings);
        Assert.Equal(settings.FirmwarePath, configuration.FirmwarePath);
        var arguments = plan.Options.ArgumentsFor(configuration).ToArray();
        var kernelIndex = Array.IndexOf(arguments, "-kernel");
        var initrdIndex = Array.IndexOf(arguments, "-initrd");
        Assert.True(kernelIndex >= 0);
        Assert.True(initrdIndex >= 0);
        Assert.Equal(Path.GetFullPath(load.Record!.Image.Path), arguments[kernelIndex + 1]);
        Assert.Equal(Path.GetFullPath(load.Record.Initramfs.Path), arguments[initrdIndex + 1]);
        Assert.Contains("-append", arguments);
        Assert.DoesNotContain("-cdrom", arguments);
        Assert.DoesNotContain("-drive", arguments);
        Assert.DoesNotContain(arguments, argument => argument.Contains("pflash", StringComparison.OrdinalIgnoreCase));
        Assert.DoesNotContain(arguments, argument => argument.Contains(settings.FirmwarePath!, StringComparison.Ordinal));
    }

    [Fact]
    public void DefaultQemuArgumentBuilderHasASeparateRawPflashAndCdromShape()
    {
        var firmwarePath = Path.Combine(directory, "synthetic-firmware-path-only");
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord());
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
        var configuration = new ExecutionConfiguration
        {
            BackendId = "qemu-firmware-gate",
            FirmwarePath = firmwarePath,
            GuestImage = loaded.Record!.Image,
        };

        var arguments = new EmulatedGuestOptions
        {
            Executable = "qemu-system-x86_64",
            SerialLogPath = Path.Combine(directory, "default-serial.log"),
        }.ArgumentsFor(configuration).ToArray();

        Assert.Contains("-drive", arguments);
        Assert.Contains($"if=pflash,format=raw,readonly=on,file={firmwarePath}", arguments);
        Assert.Contains("-cdrom", arguments);
        Assert.DoesNotContain("-kernel", arguments);
        Assert.DoesNotContain("-initrd", arguments);
    }

    [Fact]
    public void ARecordWithRelativePathsStillHandsTheEmulatorAbsoluteOnes()
    {
        // Every record this file used to write carried an absolute path, which is precisely why the defect it now
        // holds survived twenty-one hosted attempts. `tools/guest_image.py` records the `--out` it was handed and
        // CI hands it a relative one, so the argv carried `build\guest\guest-kernel` into a process started from
        // the serial log's directory rather than the workspace; both twins of hosted run 46552859422 printed
        // QEMU's own verdict about a file the reader had verified seconds earlier — `could not open kernel file
        // 'build\guest\guest-kernel': No such file or directory` — while every digest check in the run had passed.
        // An argument the emulator must resolve for itself is not an argument, so the path is named outright.
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord(
            kernelOverride: Path.Combine("from-the-cwd", "guest-kernel"),
            initrdOverride: Path.Combine("from-the-cwd", "guest-initramfs.cpio.gz")));
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));

        var arguments = loaded.Record!.BuildArguments(
            new ExecutionConfiguration
            {
                BackendId = "qemu-generic-guest",
                GuestMemoryMiB = 256,
                GuestProcessors = 2,
            },
            Path.Combine(directory, "chosen-serial.log"),
            monitorOnStdin: true).ToArray();

        var kernel = arguments[Array.IndexOf(arguments, "-kernel") + 1];
        var initrd = arguments[Array.IndexOf(arguments, "-initrd") + 1];
        Assert.True(Path.IsPathRooted(kernel), $"`-kernel {kernel}` would be resolved by QEMU, not by PC5");
        Assert.True(Path.IsPathRooted(initrd), $"`-initrd {initrd}` would be resolved by QEMU, not by PC5");
        Assert.Equal(Path.GetFullPath(Path.Combine("from-the-cwd", "guest-kernel")), kernel);
        Assert.EndsWith(Path.Combine("from-the-cwd", "guest-initramfs.cpio.gz"), initrd, StringComparison.Ordinal);
        // The serial destination is the one path PC5 opens with its own hands, so it stays exactly as the caller
        // named it. Rewriting it here would put the reader's file and the emulator's file under different rules,
        // which is the disagreement this case exists to end rather than to widen.
        Assert.Contains("-serial file:" + Path.Combine(directory, "chosen-serial.log"),
                        string.Join(" ", arguments), StringComparison.Ordinal);
    }

    [Fact]
    public void AGuestImageRecordExactlyAtItsByteLimitIsReadable()
    {
        var path = WriteRecord();
        var json = File.ReadAllText(path);
        var bytes = Encoding.UTF8.GetByteCount(json);
        var padding = ExecutionInputLimits.GuestRecordMaxBytes - bytes;
        Assert.True(padding >= 0);
        File.WriteAllText(path, json + new string(' ', padding), new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        Assert.Equal(ExecutionInputLimits.GuestRecordMaxBytes, new FileInfo(path).Length);

        var loaded = GuestImageRecordReader.TryLoad(path);

        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
    }

    [Fact]
    public void AGuestImageRecordOneByteOverItsLimitIsRefusedBeforeParsing()
    {
        var path = WriteRecord();
        var json = File.ReadAllText(path);
        var bytes = Encoding.UTF8.GetByteCount(json);
        var padding = ExecutionInputLimits.GuestRecordMaxBytes - bytes + 1;
        Assert.True(padding >= 0);
        File.WriteAllText(path, json + new string(' ', padding), new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        Assert.Equal(ExecutionInputLimits.GuestRecordMaxBytes + 1L, new FileInfo(path).Length);

        var loaded = GuestImageRecordReader.TryLoad(path);

        Assert.False(loaded.Succeeded);
        Assert.Null(loaded.Record);
        Assert.Contains(loaded.Problems,
            problem => problem.Contains($"exceeds {ExecutionInputLimits.GuestRecordMaxBytes} bytes", StringComparison.Ordinal));
    }

    [Fact]
    public void AUtf8BomIsAcceptedButInvalidUtf8IsRefusedAsAnEncodingError()
    {
        var bomPath = WriteRecord();
        var bom = Encoding.UTF8.GetPreamble();
        var json = File.ReadAllBytes(bomPath);
        File.WriteAllBytes(bomPath, bom.Concat(json).ToArray());

        var bomRecord = GuestImageRecordReader.TryLoad(bomPath);
        Assert.True(bomRecord.Succeeded, string.Join("; ", bomRecord.Problems));

        var invalidPath = WriteRecord();
        var invalidBytes = File.ReadAllBytes(invalidPath);
        var timestamp = Encoding.UTF8.GetBytes("2026-11-29T00:00:00Z");
        var timestampOffset = invalidBytes.AsSpan().IndexOf(timestamp);
        Assert.True(timestampOffset >= 0, "the fixture's built_at value must be present before corruption");
        invalidBytes[timestampOffset + 5] = 0xFF;
        File.WriteAllBytes(invalidPath, invalidBytes);

        var invalidRecord = GuestImageRecordReader.TryLoad(invalidPath);
        Assert.False(invalidRecord.Succeeded);
        Assert.Null(invalidRecord.Record);
        Assert.Contains(invalidRecord.Problems,
            problem => problem.Contains("not valid UTF-8", StringComparison.Ordinal));
        Assert.DoesNotContain(invalidRecord.Problems,
            problem => problem.Contains("not JSON", StringComparison.Ordinal));
    }

    [Fact]
    public void ARecordMissingAnyHalfOfItsIdentityIsRefusedByName()
    {
        foreach (var missing in new[]
                 {
                     "marker.nonce", "marker.expected_line", "kernel.path", "kernel.sha256", "initramfs.path",
                     "initramfs.bytes", "initramfs.sha256", "qemu.initrd", "qemu.append", "built_at",
                 })
        {
            var loaded = GuestImageRecordReader.TryLoad(WriteRecord(without: missing));
            Assert.False(loaded.Succeeded, $"{missing} was removed and the record still loaded");
            Assert.Contains(loaded.Problems, problem => problem.Contains(missing, StringComparison.Ordinal));
        }
    }

    [Fact]
    public void ASizeOrDigestThatCannotBeCheckedIsRefusedRatherThanRepaired()
    {
        // Both cases are the shape of a hand-edited record: a truncated paste where a hex digest should be, or a
        // size copied from a different file. Filling either in would make the backend's verification pass in
        // advance, which is the same thing as deleting the check.
        // The truncated paste has to be *valid JSON with a bad value*: the first version of this case passed
        // `abc123` unquoted, which is not a malformed digest but a malformed file, and the reader answered with
        // its parse refusal — a right verdict reached for the wrong reason, which hosted run `937d48b3d` caught
        // and this comment keeps from coming back.
        var truncated = GuestImageRecordReader.TryLoad(WriteRecord(sha256: "\"abc123\""));
        Assert.False(truncated.Succeeded);
        // A refusal hands back no image, so there is nothing a caller could start by accident. Spelled with the
        // one-argument overload: `Assert.Null` has no message form, and a run that stopped at "Failure" with no
        // line under it is what inventing one buys you.
        Assert.Null(truncated.Record);
        Assert.Contains(truncated.Problems,
            problem => problem.Contains("`kernel.sha256`", StringComparison.Ordinal)
                       && problem.Contains("abc123", StringComparison.Ordinal));

        var wrongSize = GuestImageRecordReader.TryLoad(WriteRecord(sizeOverride: "\"not-a-number\""));
        Assert.False(wrongSize.Succeeded);
        Assert.Contains(wrongSize.Problems,
            problem => problem.Contains("`kernel.bytes`", StringComparison.Ordinal)
                       && problem.Contains("not-a-number", StringComparison.Ordinal));
    }

    [Fact]
    public void AnUppercaseNonceIsRefusedInsteadOfBeingRewrittenAtRuntime()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord(nonceOverride: "ABCDEF0123456789"));

        Assert.False(loaded.Succeeded);
        Assert.Null(loaded.Record);
        Assert.Contains(loaded.Problems,
            problem => problem.Contains("marker.nonce", StringComparison.Ordinal)
                       && problem.Contains("lowercase", StringComparison.Ordinal));
    }

    [Fact]
    public void AnInitramfsDigestOrSizeThatCannotBeCheckedIsRefused()
    {
        var truncatedDigest = GuestImageRecordReader.TryLoad(
            WriteRecord(initrdSha256: "\"xyz\""));
        Assert.False(truncatedDigest.Succeeded);
        Assert.Null(truncatedDigest.Record);
        Assert.Contains(truncatedDigest.Problems,
            problem => problem.Contains("`initramfs.sha256`", StringComparison.Ordinal)
                       && problem.Contains("xyz", StringComparison.Ordinal));

        var wrongSize = GuestImageRecordReader.TryLoad(
            WriteRecord(initrdSizeOverride: "\"not-a-number\""));
        Assert.False(wrongSize.Succeeded);
        Assert.Contains(wrongSize.Problems,
            problem => problem.Contains("`initramfs.bytes`", StringComparison.Ordinal)
                       && problem.Contains("not-a-number", StringComparison.Ordinal));

        var wrongLine = GuestImageRecordReader.TryLoad(
            WriteRecord(expectedLineOverride: Quote(Marker + " nonce=fedcba9876543210 bootid=")));
        Assert.False(wrongLine.Succeeded);
        Assert.Contains(wrongLine.Problems,
            problem => problem.Contains("marker.expected_line", StringComparison.Ordinal));
    }

    [Fact]
    public void QemuCannotBePointedAtAFileOtherThanTheHashedKernel()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord(
            qemuKernelOverride: Path.Combine(directory, "another-kernel")));

        Assert.False(loaded.Succeeded);
        Assert.Null(loaded.Record);
        Assert.Contains(loaded.Problems,
            problem => problem.Contains("kernel.path", StringComparison.Ordinal)
                       && problem.Contains("qemu.kernel", StringComparison.Ordinal));
    }

    [Fact]
    public void QemuCannotBePointedAtAFileOtherThanTheHashedInitramfs()
    {
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord(
            qemuInitrdOverride: Path.Combine(directory, "another-initramfs.cpio.gz")));

        Assert.False(loaded.Succeeded);
        Assert.Null(loaded.Record);
        Assert.Contains(loaded.Problems,
            problem => problem.Contains("initramfs.path", StringComparison.Ordinal)
                       && problem.Contains("qemu.initrd", StringComparison.Ordinal));
    }

    [Fact]
    public void AnOriginThatIsNotRecordedNamesTheRecordAndNotAProvenance()
    {
        // `kernel.origin` is deliberately not one of the required keys: a builder that wrote no sentence about
        // where its bytes came from still has a loadable record. What the reader may do is name the file it read;
        // what it may not do is supply a provenance, because the origin string is printed in the window's claim
        // line and in the backend's status detail, and "where did this kernel come from" is not a question this
        // file can answer by defaulting.
        var path = WriteRecord(without: "kernel.origin");
        var loaded = GuestImageRecordReader.TryLoad(path);
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
        var origin = loaded.Record!.Image.Origin;
        Assert.Contains(Path.GetFileName(path), origin, StringComparison.Ordinal);
        Assert.DoesNotContain("xunit fixture", origin, StringComparison.Ordinal);
        // Spelled as an equality rather than a prefix: the fallback is a whole sentence about the file this
        // reader opened, and "starts with" would let a second clause arrive unnoticed.
        Assert.Equal($"declared by the record at {path}", origin);
    }

    [Fact]
    public void ARecordNamingPs5MaterialIsRefusedBeforeAnEmulatorIsNamed()
    {
        var refused = GuestImageRecordReader.TryLoad(WriteRecord(kind: "\"Ps5SystemSoftware\""));
        Assert.False(refused.Succeeded);
        Assert.Contains(refused.Problems, problem => problem.Contains("will not try", StringComparison.Ordinal));
        // The refusal is the whole output: no image and no marker, so there is no path by which a caller could
        // reach a start with a PS5-shaped image this reader had to have refused first.
        Assert.Null(refused.Record);
    }

    [Fact]
    public void AnAbsentUnreadableOrUnparsableFileGivesThreeDifferentSentences()
    {
        Assert.Contains("no record exists",
            GuestImageRecordReader.TryLoad(Path.Combine(directory, "not-here.json")).Problems.Single(),
            StringComparison.Ordinal);
        Assert.Contains("is not JSON",
            GuestImageRecordReader.TryLoad(WriteRaw("{ \"experiment\": ")).Problems.Single(),
            StringComparison.Ordinal);
        Assert.Contains("no image record was named",
            GuestImageRecordReader.TryLoad(string.Empty).Problems.Single(), StringComparison.Ordinal);
        // Every refusal still says what it does not establish, so a caller that prints the problems cannot print
        // a claim in the same breath.
        Assert.NotEmpty(GuestImageLoadResult.NotClaimed);
    }

    [Fact]
    public void ARecordCarriesThePairTheBackendComparesAndEditsNeitherHalf()
    {
        // The digest in the record belongs to the file at `qemu.kernel`. Pointing that path at a different file is
        // the substitution this type exists to make visible: the reader's job stops at handing over the pair
        // unchanged, and the *backend* is what notices. Both halves of that division are asserted here rather
        // than trusted, because a reader that "helpfully" re-hashed the file would make the check always pass.
        var loaded = GuestImageRecordReader.TryLoad(WriteRecord());
        Assert.True(loaded.Succeeded, string.Join("; ", loaded.Problems));
        Assert.Equal(Sha256(loaded.Record!.Image.Path), loaded.Record.Image.Sha256);

        var other = Path.Combine(directory, "someone-elses-kernel");
        File.WriteAllBytes(other, Encoding.UTF8.GetBytes("a different file entirely\n"));
        Assert.NotEqual(loaded.Record.Image.Sha256, Sha256(other));
    }

    // ---------------------------------------------------------------- fixtures

    private string WriteRaw(string text)
    {
        var path = Path.Combine(directory, "record-" + Guid.NewGuid().ToString("N") + ".json");
        File.WriteAllText(path, text);
        return path;
    }

    /// <summary>
    /// A record in the shape <c>tools/guest_image.py</c> writes: nested sections, not flat dotted keys. A fixture
    /// that wrote <c>"kernel.sha256"</c> as one flat key would keep passing if the reader ever stopped walking
    /// paths, which is precisely the failure worth having a case for.
    /// </summary>
    private string WriteRecord(
        string? without = null,
        string? sha256 = null,
        string? kind = null,
        string? sizeOverride = null,
        string? kernelOverride = null,
        string? qemuKernelOverride = null,
        string? initrdOverride = null,
        string? qemuInitrdOverride = null,
        string? initrdSha256 = null,
        string? initrdSizeOverride = null,
        string? expectedLineOverride = null,
        string? nonceOverride = null)
    {
        var nonce = nonceOverride ?? "0123456789abcdef";
        var kernel = Path.Combine(directory, "vmlinuz-7.0.0-generic");
        var recordedKernelPath = kernelOverride ?? kernel;
        var qemuKernelPath = qemuKernelOverride ?? recordedKernelPath;
        File.WriteAllBytes(kernel, Encoding.UTF8.GetBytes("a stand-in kernel body, hashed exactly as it is\n"));
        var digest = sha256 ?? ("\"" + Sha256(kernel) + "\"");
        var size = sizeOverride ?? new FileInfo(kernel).Length.ToString(System.Globalization.CultureInfo.InvariantCulture);
        var initramfs = Path.Combine(directory, "guest-initramfs.cpio.gz");
        File.WriteAllBytes(initramfs, Encoding.UTF8.GetBytes("a stand-in initramfs body, hashed exactly as it is\n"));
        var initramfsPath = initrdOverride ?? initramfs;
        var qemuInitramfsPath = qemuInitrdOverride ?? initramfsPath;
        var initramfsDigest = initrdSha256 ?? Quote(Sha256(initramfs));
        var initramfsSize = initrdSizeOverride
            ?? new FileInfo(initramfs).Length.ToString(System.Globalization.CultureInfo.InvariantCulture);

        var members = new List<(string Dotted, string Json)>
        {
            ("experiment", "\"EXP-BG\""),
            ("built_at", "\"2026-11-29T00:00:00Z\""),
            ("marker.prefix", Quote(Marker)),
            ("marker.nonce", Quote(nonce)),
            ("marker.expected_line", expectedLineOverride ?? Quote(Marker + " nonce=" + nonce + " bootid=")),
            ("kernel.path", Quote(recordedKernelPath)),
            ("kernel.bytes", size),
            ("kernel.sha256", digest),
            ("kernel.kind", kind ?? "\"GenericGuest\""),
            ("kernel.origin", "\"the xunit fixture itself\""),
            ("initramfs.path", Quote(initramfsPath)),
            ("initramfs.bytes", initramfsSize),
            ("initramfs.sha256", initramfsDigest),
            ("qemu.kernel", Quote(qemuKernelPath)),
            ("qemu.initrd", Quote(qemuInitramfsPath)),
            ("qemu.append", "\"console=ttyS0 8250.nr_uarts=1 panic=-1 rdinit=/init\""),
            ("qemu.serial", Quote(Path.Combine(directory, "serial.log"))),
        };
        if (without is not null)
        {
            members.RemoveAll(member => member.Dotted == without);
        }

        // Group the flat list back into the nested document so dropping one member leaves the rest of its
        // section intact, which is what a truncated edit of a real record looks like.
        var bySection = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        foreach (var (dotted, json) in members)
        {
            var dot = dotted.IndexOf('.');
            var section = dot < 0 ? string.Empty : dotted[..dot];
            var name = dot < 0 ? dotted : dotted[(dot + 1)..];
            if (!bySection.TryGetValue(section, out var bucket))
            {
                bucket = new List<string>();
                bySection[section] = bucket;
            }

            bucket.Add("\"" + name + "\": " + json);
        }

        var pieces = new List<string>();
        foreach (var (section, bucket) in bySection)
        {
            var inner = string.Join(",", bucket);
            pieces.Add(section.Length == 0 ? inner : "\"" + section + "\": {" + inner + "}");
        }

        return WriteRaw("{" + string.Join(",", pieces) + "}");
    }

    /// <summary>A JSON string literal for a Windows path, with the backslashes the format requires.</summary>
    private static string Quote(string path) =>
        "\"" + path.Replace("\\", "\\\\") + "\"";

    private static string Sha256(string path) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
}
