using System.Globalization;
using System.Text;
using System.Text.Json;

namespace Pc5.Core.Execution;

/// <summary>
/// What the guest builder said about the image, read back by whoever is about to run it.
///
/// The rule this type exists to hold: <strong>the application does not invent an image's identity.</strong>
/// <c>tools/guest_image.py</c> writes <c>guest-evidence.json</c> when it builds a guest, and that file is the only
/// input this reader accepts, because it is the only place the kernel and initramfs digests, guest kind and exact
/// nonce-bound completion line are recorded *before* anything runs. An application that hashed the file itself and then handed the hash to
/// <see cref="EmulatedGuestBackend"/> would be verifying a value it had just produced: the check would always
/// pass, and the backend's digest comparison — which is what caught a staged kernel that disagreed with its own
/// record (§75 of <c>docs/TEST_RESULTS.md</c>) — would have been reduced to a tautology.
///
/// So the order of trust is: the builder records, this reader refuses anything not recorded, the backend
/// re-hashes what the record describes, and only then does a process start. Each of those three can fail, and
/// each failure names itself.
///
/// What this type cannot do is prove provenance. A hand-written file with the same keys and a matching digest
/// reads the same, because a digest binds bytes to a record and nothing binds a record to a builder. That link
/// belongs to the CI job that writes both in one workspace, and it is stated in
/// <see cref="GuestImageLoadResult.NotClaimed"/> rather than pretended away here.
/// </summary>
public sealed record GuestImageRecord
{
    /// <summary>The reproducible generic profile currently exercised by EXP-BG; not a PS5 hardware model.</summary>
    public const string QemuMachineProfile = "q35";

    public const string QemuAccelerationProfile = "tcg";

    public const string QemuCpuModelProfile = "EPYC-Rome";

    /// <summary>The kernel file the emulator is pointed at, with the digest and kind the builder recorded.</summary>
    public required GuestImageEvidence Image { get; init; }

    /// <summary>The token the guest writes when it has booted, from the record — never a default from PC5.</summary>
    public required string BootMarker { get; init; }

    /// <summary>The nonce compiled into the payload, so a boot can be attributed to one run of one image.</summary>
    public required string Nonce { get; init; }

    /// <summary>The builder's exact completion prefix, including this nonce and the boot-id field name.</summary>
    public required string ExpectedBootLine { get; init; }

    /// <summary>The compressed initramfs the kernel loads, with the builder's size and digest.</summary>
    public required GuestFileEvidence Initramfs { get; init; }

    public required string KernelCommandLine { get; init; }

    /// <summary>Where the builder told the guest to write. The backend truncates its own serial path before start.</summary>
    public required string SerialLogPath { get; init; }

    /// <summary>The QEMU machine profile explicitly selected by the image builder.</summary>
    public required string QemuMachine { get; init; }

    /// <summary>The accelerator explicitly selected for a reproducible software-emulation run.</summary>
    public required string QemuAcceleration { get; init; }

    /// <summary>The CPU model exposed to the guest; it is not inferred from host CPUID.</summary>
    public required string QemuCpuModel { get; init; }

    public string BuiltAt { get; init; } = string.Empty;

    public string Origin { get; init; } = string.Empty;

    /// <summary>
    /// The command line for the shape this record describes: a kernel and an initramfs loaded directly, the
    /// recorded QEMU machine, accelerator and CPU model, one serial file, no display and no network.
    ///
    /// It is spelled here rather than left to <see cref="EmulatedGuestOptions.DefaultArguments"/> because the two
    /// are deliberately different QEMU shapes: the options' default mounts the image as a <c>-cdrom</c> beside a
    /// pflash firmware volume, which is the firmware gate's shape, while a builder record loads
    /// <c>-kernel</c>/<c>-initrd</c> and carries its own <c>-append</c>. Picking the wrong one would boot nothing
    /// while still looking like an emulator invocation, so the shape travels with the record that names it. The
    /// serial path is a parameter and not a field read here, because the file the backend truncates and reads is
    /// the one in <see cref="EmulatedGuestOptions"/>: two places that could disagree are how a boot log goes
    /// missing while a guest is running.
    /// </summary>
    public IReadOnlyList<string> BuildArguments(
        ExecutionConfiguration configuration,
        string serialLogPath,
        bool monitorOnStdin)
    {
        // QEMU resolves a relative path against *its own* working directory, and `ProcessGuestLauncher.Start`
        // deliberately starts it in the directory holding the serial log — not in the directory this process read
        // the record from. So a builder record written from a relative `--out` handed the emulator a path to a
        // file the reader had verified seconds earlier somewhere else, and the run died with QEMU's own sentence
        // while every digest check had passed: both twins of hosted run 46552859422 printed `qemu: could not open
        // kernel file 'build\guest\guest-kernel': No such file or directory`, which is what nineteen red launches
        // and one instrumented notice finally turned up. Nothing here is invented and nothing is widened: the
        // resolution applied is the one this process already used for the bytes it compared, written into the
        // argument so the file the emulator is told to load and the file whose digest was checked cannot be two
        // files, whatever directory either of them is started from.
        var kernelPath = Path.GetFullPath(Image.Path);
        var initrdPath = Path.GetFullPath(Initramfs.Path);

        var arguments = new List<string>
        {
            "-machine", QemuMachine,
            "-accel", QemuAcceleration,
            "-cpu", QemuCpuModel,
            "-m", configuration.GuestMemoryMiB.ToString(CultureInfo.InvariantCulture),
            "-smp", configuration.GuestProcessors.ToString(CultureInfo.InvariantCulture),
            "-kernel", kernelPath,
            "-initrd", initrdPath,
            "-append", KernelCommandLine,
            "-serial", $"file:{serialLogPath}",
            "-display", "none",
            "-nic", "none",
            "-no-reboot",
        };
        if (monitorOnStdin)
        {
            arguments.Add("-monitor");
            arguments.Add("stdio");
        }

        return arguments;
    }
}

/// <summary>
/// One attempt to read a builder record: either the record, or every reason it was refused.
///
/// Problems are a list and not a first exception because a person holding an image built by hand is usually
/// fixing three omissions at once, and being told one per run is how that afternoon goes.
/// </summary>
public sealed record GuestImageLoadResult
{
    public GuestImageRecord? Record { get; init; }

    public IReadOnlyList<string> Problems { get; init; } = Array.Empty<string>();

    public string Path { get; init; } = string.Empty;

    /// <summary>True only when a record was read whole. A partial read is a refusal, not a record with gaps.</summary>
    public bool Succeeded => Record is not null && Problems.Count == 0;

    /// <summary>What this read does not establish, in the file's own words.</summary>
    public static IReadOnlyList<string> NotClaimed { get; } = new[]
    {
        "the record's existence is not proof that tools/guest_image.py wrote it: a digest binds bytes to a record, "
        + "and no reader can bind a record to a builder",
        "a readable record is not a booted guest; nothing here started a process",
        "no PS5 material is described by this file, and a record naming one is refused by kind",
    };
}

/// <summary>Reads a builder's <c>guest-evidence.json</c>.</summary>
public static class GuestImageRecordReader
{
    private static readonly UTF8Encoding StrictUtf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    private static readonly byte[] Utf8Bom = { 0xEF, 0xBB, 0xBF };

    /// <summary>The keys a builder record must carry, with what each one is for.</summary>
    private static readonly (string Path, string Why)[] Required =
    {
        ("experiment", "which experiment built this image, so a reader can find the procedure"),
        ("built_at", "when it was built, so an old image cannot be passed off as this run's"),
        ("marker.prefix", "the completion token the guest writes"),
        ("marker.nonce", "the per-build nonce that makes a boot attributable to one image"),
        ("marker.expected_line", "the exact completion prefix with this nonce and the guest boot-id field"),
        ("kernel.path", "the file the builder hashed; it must agree with the QEMU load path"),
        ("kernel.bytes", "the size the backend compares before it hashes"),
        ("kernel.sha256", "the digest the backend recomputes and compares"),
        ("kernel.kind", "what is running: a workload, a generic guest, or nothing PC5 may claim"),
        ("initramfs.path", "the initramfs file the builder hashed"),
        ("initramfs.bytes", "the size the backend compares before it hashes the initramfs"),
        ("initramfs.sha256", "the digest the backend recomputes and compares for the initramfs"),
        ("qemu.kernel", "the path the builder expects the emulator to load"),
        ("qemu.initrd", "the initramfs path the builder expects; it must name the hashed file"),
        ("qemu.append", "the kernel command line, including the console the serial log captures"),
        ("qemu.machine", "the QEMU machine type selected for this generic guest run"),
        ("qemu.accel", "the QEMU accelerator selected rather than inferred from the host"),
        ("qemu.cpu", "the virtual CPU model exposed to the guest, not the host CPU inventory"),
        ("qemu.serial", "where the guest's own output was told to go"),
    };

    /// <summary>
    /// Load a record, or return every reason it could not be loaded. This never throws on content: a malformed,
    /// truncated or hostile file is a refusal with a reason, because the caller is a user-facing application and
    /// "unparsable" and "unsupported" are different answers for the person reading the window.
    /// </summary>
    /// <summary>The refusal for an unset `guestImageRecord`, hoisted because a constant array argument is what
    /// CA1861 reports and because the sentence is the same on every call.</summary>
    private static readonly string[] NoRecordNamed =
    {
        "no image record was named: set guestImageRecord to the guest-evidence.json a build wrote",
    };

    public static GuestImageLoadResult TryLoad(string path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return Refused(path, NoRecordNamed);
        }

        if (!File.Exists(path))
        {
            return Refused(path, new[] { $"no record exists at {path}: build the image first" });
        }

        JsonDocument document;
        try
        {
            var recordBytes = ReadBoundedRecordBytes(path);
            if (recordBytes is null)
            {
                return Refused(path, new[]
                {
                    $"the record at {path} exceeds {ExecutionInputLimits.GuestRecordMaxBytes} bytes; "
                    + "guest-evidence.json must remain a small metadata record, not an unbounded input",
                });
            }

            var jsonBytes = recordBytes.AsSpan();
            if (jsonBytes.StartsWith(Utf8Bom))
            {
                jsonBytes = jsonBytes[Utf8Bom.Length..];
            }

            document = JsonDocument.Parse(StrictUtf8.GetString(jsonBytes));
        }
        catch (DecoderFallbackException exception)
        {
            return Refused(path, new[]
            {
                $"the record at {path} is not valid UTF-8 at byte offset {exception.Index}; "
                + "guest-evidence.json must use UTF-8 rather than replacement-decoded or legacy text",
            });
        }
        catch (JsonException exception)
        {
            return Refused(path, new[] { $"the record at {path} is not JSON: {exception.Message}" });
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            return Refused(path, new[] { $"the record at {path} could not be read: {exception.Message}" });
        }

        using (document)
        {
            var root = document.RootElement;
            var problems = new List<string>();
            foreach (var (dotted, why) in Required)
            {
                if (string.IsNullOrWhiteSpace(Text(root, dotted)))
                {
                    problems.Add($"`{dotted}` is missing: {why}");
                }
            }

            // Which half of the image could not be checked is the difference a person editing a record by hand
            // needs, and the run that proved it needed it is `937d48b3d`: two of this reader's own cases failed
            // because a fixture quoted a digest as raw JSON, and the one sentence covering a bad size, a bad
            // digest and a missing path could not tell the three apart. The general reason stays as a floor, so a
            // refusal never arrives with nothing to say.
            var beforeImage = problems.Count;
            var image = BuildEvidence(root, path, problems);
            if (image is null && problems.Count == beforeImage)
            {
                problems.Add("the kernel path, size and digest do not describe one file: an image the backend "
                             + "cannot verify is an image that must not be started");
            }

            var beforeInitramfs = problems.Count;
            var initramfs = BuildInitramfsEvidence(root, problems);
            if (initramfs is null && problems.Count == beforeInitramfs)
            {
                problems.Add("the initramfs path, size and digest do not describe one file: an initramfs the "
                             + "backend cannot verify is an input it must not pass to QEMU");
            }

            var marker = Text(root, "marker.prefix");
            var nonce = Text(root, "marker.nonce");
            var expectedLine = Text(root, "marker.expected_line");
            if (marker.Length > 0 && !IsProtocolToken(marker))
            {
                problems.Add("`marker.prefix` must be a single ASCII token before it can be matched on the serial "
                             + "line");
            }

            if (nonce.Length > 0 && (nonce.Length != 16 || !IsLowerHex(nonce)))
            {
                problems.Add("`marker.nonce` must be the builder's 16-lowercase-hex launch nonce; a different "
                             + "shape cannot be bound to the completion line");
            }

            if (marker.Length > 0 && nonce.Length > 0
                && !string.Equals(expectedLine, $"{marker} nonce={nonce} bootid=", StringComparison.Ordinal))
            {
                problems.Add("`marker.expected_line` does not exactly bind `marker.prefix` and `marker.nonce` "
                             + "through the `bootid=` field; a different or partial line is refused");
            }

            var qemuMachine = Text(root, "qemu.machine");
            var qemuAcceleration = Text(root, "qemu.accel");
            var qemuCpuModel = Text(root, "qemu.cpu");
            if (!string.Equals(qemuMachine, GuestImageRecord.QemuMachineProfile, StringComparison.Ordinal))
            {
                problems.Add($"`qemu.machine` must be the supported generic profile `{GuestImageRecord.QemuMachineProfile}`");
            }

            if (!string.Equals(qemuAcceleration, GuestImageRecord.QemuAccelerationProfile, StringComparison.Ordinal))
            {
                problems.Add($"`qemu.accel` must be `{GuestImageRecord.QemuAccelerationProfile}` so this experiment uses explicit software emulation");
            }

            if (!string.Equals(qemuCpuModel, GuestImageRecord.QemuCpuModelProfile, StringComparison.Ordinal))
            {
                problems.Add($"`qemu.cpu` must be the selected generic model `{GuestImageRecord.QemuCpuModelProfile}`; it is not inferred from host CPUID");
            }

            var kind = KindOf(Text(root, "kernel.kind"));
            if (kind is GuestKind.Ps5Component or GuestKind.Ps5SystemSoftware)
            {
                // Refused here, before an emulator is named at all. The backend's own refusal is about
                // capability; this one is about the file: a record that claims Sony material came from somewhere
                // this project's rules do not reach, and the answer is not to try it.
                problems.Add($"`kernel.kind` is `{Text(root, "kernel.kind")}`: PC5 cannot run PS5 material and "
                             + "will not try; see docs/research/PS5_SYSTEM_SOFTWARE_MAP.md §6");
            }

            if (problems.Count > 0)
            {
                return Refused(path, problems);
            }

            return new GuestImageLoadResult
            {
                Path = path,
                Record = new GuestImageRecord
                {
                    Image = image!,
                    BootMarker = marker,
                    Nonce = nonce,
                    ExpectedBootLine = expectedLine,
                    Initramfs = initramfs!,
                    KernelCommandLine = Text(root, "qemu.append"),
                    SerialLogPath = Text(root, "qemu.serial"),
                    QemuMachine = qemuMachine,
                    QemuAcceleration = qemuAcceleration,
                    QemuCpuModel = qemuCpuModel,
                    BuiltAt = Text(root, "built_at"),
                    Origin = OriginOf(root, path),
                },
            };
        }
    }

    private static GuestImageLoadResult Refused(string path, IReadOnlyList<string> problems) =>
        new() { Path = path, Problems = problems };

    /// <summary>Read at most the record limit plus one byte, so a file that grows during the size check is bounded too.</summary>
    private static byte[]? ReadBoundedRecordBytes(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        if (stream.Length > ExecutionInputLimits.GuestRecordMaxBytes)
        {
            return null;
        }

        using var content = new MemoryStream(
            capacity: (int)Math.Min(stream.Length, ExecutionInputLimits.GuestRecordMaxBytes));
        var buffer = new byte[32 * 1024];
        while (content.Length <= ExecutionInputLimits.GuestRecordMaxBytes)
        {
            var remainingIncludingProbe = ExecutionInputLimits.GuestRecordMaxBytes + 1 - (int)content.Length;
            var read = stream.Read(buffer, 0, Math.Min(buffer.Length, remainingIncludingProbe));
            if (read == 0)
            {
                break;
            }

            if (content.Length + read > ExecutionInputLimits.GuestRecordMaxBytes)
            {
                return null;
            }

            content.Write(buffer, 0, read);
        }

        return content.ToArray();
    }

    /// <summary>
    /// The image the backend will verify: the builder's kernel path, size and digest, with the kind it declared.
    /// A bad size or a digest that is not 64 hex is refused rather than repaired, because the backend's
    /// comparison is the check that matters and a placeholder written here would decide that check in advance.
    /// </summary>
    private static GuestImageEvidence? BuildEvidence(JsonElement root, string recordPath, List<string> problems)
    {
        var artifactPath = Text(root, "kernel.path");
        var path = Text(root, "qemu.kernel");
        var sizeText = Text(root, "kernel.bytes");
        var digest = Text(root, "kernel.sha256");
        if (!long.TryParse(sizeText, NumberStyles.None, CultureInfo.InvariantCulture, out var bytes) || bytes <= 0)
        {
            problems.Add($"`kernel.bytes` is `{Clamp(sizeText)}`: the size has to be a positive integer, because "
                          + "the backend compares it before it hashes a single byte, and a file it cannot compare "
                          + "is a file it must not open");
            return null;
        }

        if (digest.Length != 64 || !IsHex(digest))
        {
            problems.Add($"`kernel.sha256` is `{Clamp(digest)}`: a digest is 64 hexadecimal characters, and PC5 "
                          + "will not fill one in for a record that lacks it — a value invented here would decide "
                          + "the backend's comparison in advance, which is the same thing as deleting the check");
            return null;
        }

        if (artifactPath.Length > 0 && path.Length > 0 && !SamePath(artifactPath, path))
        {
            problems.Add("`kernel.path` and `qemu.kernel` do not resolve to the same file, so the digest in the "
                         + "record cannot be applied to the path the emulator will load");
            return null;
        }

        if (artifactPath.Length == 0 || path.Length == 0)
        {
            // Both paths are required, and their relationship is load-bearing: the builder's identity and the
            // emulator's argument must describe one file. The required pass already named any empty path.
            return null;
        }

        return new GuestImageEvidence
        {
            Path = path,
            Sha256 = digest.ToLowerInvariant(),
            SizeBytes = bytes,
            Kind = KindOf(Text(root, "kernel.kind")),
            // The builder's own sentence about where the bytes came from, when it wrote one, because this is the
            // string that reaches the window's claim line and the backend's log: "the host distribution's kernel,
            // copied by tools/guest_image.py, not PS5 material" is a fact about an image that no path is. With no
            // `kernel.origin` the fallback names the record it read and stops — inventing a provenance for a
            // kernel this project did not build is the same error as inventing its digest.
            Origin = OriginOf(root, recordPath),
        };
    }

    /// <summary>
    /// The compressed initramfs the record says the kernel will load. Both the builder's artifact path and QEMU's
    /// argument must resolve to the same file, and the record must carry a positive size and a full SHA-256; no
    /// value is inferred from bytes the application is about to execute.
    /// </summary>
    private static GuestFileEvidence? BuildInitramfsEvidence(JsonElement root, List<string> problems)
    {
        var imagePath = Text(root, "initramfs.path");
        var qemuPath = Text(root, "qemu.initrd");
        var sizeText = Text(root, "initramfs.bytes");
        var digest = Text(root, "initramfs.sha256");
        var valid = true;

        if (!long.TryParse(sizeText, NumberStyles.None, CultureInfo.InvariantCulture, out var bytes) || bytes <= 0)
        {
            problems.Add($"`initramfs.bytes` is `{Clamp(sizeText)}`: the size has to be a positive integer before "
                          + "the backend opens or passes the archive to QEMU");
            valid = false;
            bytes = 0;
        }

        if (digest.Length != 64 || !IsHex(digest))
        {
            problems.Add($"`initramfs.sha256` is `{Clamp(digest)}`: the initramfs digest must be 64 hexadecimal "
                          + "characters; PC5 will not calculate an expected digest from the file it is meant to check");
            valid = false;
        }

        if (imagePath.Length > 0 && qemuPath.Length > 0 && !SamePath(imagePath, qemuPath))
        {
            problems.Add("`initramfs.path` and `qemu.initrd` do not resolve to the same file, so the digest in "
                         + "the record cannot be applied to the path the emulator will load");
            valid = false;
        }

        if (!valid || imagePath.Length == 0 || qemuPath.Length == 0)
        {
            return null;
        }

        return new GuestFileEvidence
        {
            Path = qemuPath,
            SizeBytes = bytes,
            Sha256 = digest.ToLowerInvariant(),
        };
    }

    private static bool SamePath(string first, string second)
    {
        try
        {
            var comparison = OperatingSystem.IsWindows()
                ? StringComparison.OrdinalIgnoreCase
                : StringComparison.Ordinal;
            return string.Equals(Path.GetFullPath(first), Path.GetFullPath(second), comparison);
        }
        catch (Exception exception) when (
            exception is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return false;
        }
    }

    private static bool IsProtocolToken(string value) => value.Length > 0 && value.All(character =>
        character is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '-' or '_');

    /// <summary>
    /// Where the bytes came from, in the builder's words, or a sentence about the record when it wrote none.
    ///
    /// One helper because the record and the image must not answer this question differently: the window's claim
    /// line and `GuestSessionRecord`'s `origin` field read the image's, and a reader comparing the two would
    /// otherwise find a path in one place and a sentence in the other for the same kernel.
    /// </summary>
    private static string OriginOf(JsonElement root, string recordPath)
    {
        var declared = Text(root, "kernel.origin");
        return declared.Length > 0 ? declared : $"declared by the record at {recordPath}";
    }

    /// <summary>A value quoted back at the person who has to edit it, shortened so that a 4 KB paste cannot turn
    /// a one-line refusal into a wall of text.</summary>
    private static string Clamp(string value) => value.Length <= 24 ? value : value[..24] + "…";

    /// <summary>
    /// Hex, spelled out. <c>Uri.IsHexDigit</c> and <c>char.IsHexString</c> both exist and both accept a string
    /// that is not a digest; the only thing worth refusing here is a value that cannot be one at all — a
    /// truncated paste, a filename, an object where a hex digit was expected.
    /// </summary>
    private static bool IsHex(string value) =>
        value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f' or >= 'A' and <= 'F');

    private static bool IsLowerHex(string value) =>
        value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');

    private static GuestKind KindOf(string text) => text
        .Trim().ToLowerInvariant().Replace("_", string.Empty).Replace(" ", string.Empty) switch
    {
        "genericguest" => GuestKind.GenericGuest,
        "testworkload" => GuestKind.TestWorkload,
        "ps5component" => GuestKind.Ps5Component,
        "ps5systemsoftware" => GuestKind.Ps5SystemSoftware,
        _ => GuestKind.None,
    };

    private static string Text(JsonElement root, string dotted) =>
        TryValue(root, dotted, out var value) ? value : string.Empty;

    /// <summary>Walk a dotted path, reading a string, a number or a bool as text.</summary>
    private static bool TryValue(JsonElement root, string dotted, out string value)
    {
        value = string.Empty;
        var current = root;
        foreach (var segment in dotted.Split('.'))
        {
            if (current.ValueKind != JsonValueKind.Object || !current.TryGetProperty(segment, out var next))
            {
                return false;
            }

            current = next;
        }

        value = current.ValueKind switch
        {
            JsonValueKind.String => current.GetString() ?? string.Empty,
            JsonValueKind.Number => current.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            _ => string.Empty,
        };
        return value.Length > 0;
    }
}
