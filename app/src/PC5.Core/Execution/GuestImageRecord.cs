using System.Globalization;
using System.Text.Json;

namespace Pc5.Core.Execution;

/// <summary>
/// What the guest builder said about the image, read back by whoever is about to run it.
///
/// The rule this type exists to hold: <strong>the application does not invent an image's identity.</strong>
/// <c>tools/guest_image.py</c> writes <c>guest-evidence.json</c> when it builds a guest, and that file is the only
/// input this reader accepts, because it is the only place the digest, the guest kind and the completion line are
/// recorded *before* anything runs. An application that hashed the file itself and then handed the hash to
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
    /// <summary>The kernel file the emulator is pointed at, with the digest and kind the builder recorded.</summary>
    public required GuestImageEvidence Image { get; init; }

    /// <summary>The token the guest writes when it has booted, from the record — never a default from PC5.</summary>
    public required string BootMarker { get; init; }

    /// <summary>The nonce compiled into the payload, so a boot can be attributed to one run of one image.</summary>
    public required string Nonce { get; init; }

    public required string InitrdPath { get; init; }

    public required string KernelCommandLine { get; init; }

    /// <summary>Where the builder told the guest to write. The backend truncates its own serial path before start.</summary>
    public required string SerialLogPath { get; init; }

    public string BuiltAt { get; init; } = string.Empty;

    public string Origin { get; init; } = string.Empty;

    /// <summary>
    /// The command line for the shape this record describes: a kernel and an initramfs loaded directly, one serial
    /// file, no display, no network.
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
        var arguments = new List<string>
        {
            "-machine", "q35",
            "-m", configuration.GuestMemoryMiB.ToString(CultureInfo.InvariantCulture),
            "-smp", configuration.GuestProcessors.ToString(CultureInfo.InvariantCulture),
            "-kernel", Image.Path,
            "-initrd", InitrdPath,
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
    /// <summary>The keys a builder record must carry, with what each one is for.</summary>
    private static readonly (string Path, string Why)[] Required =
    {
        ("experiment", "which experiment built this image, so a reader can find the procedure"),
        ("built_at", "when it was built, so an old image cannot be passed off as this run's"),
        ("marker.prefix", "the completion token the guest writes"),
        ("marker.nonce", "the per-build nonce that makes a boot attributable to one image"),
        ("kernel.bytes", "the size the backend compares before it hashes"),
        ("kernel.sha256", "the digest the backend recomputes and compares"),
        ("kernel.kind", "what is running: a workload, a generic guest, or nothing PC5 may claim"),
        ("initramfs.sha256", "the initramfs that has to be present for the kernel to reach userspace"),
        ("qemu.kernel", "the path the builder expects the emulator to load"),
        ("qemu.initrd", "the initramfs path the builder expects"),
        ("qemu.append", "the kernel command line, including the console the serial log captures"),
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
            document = JsonDocument.Parse(File.ReadAllText(path));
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

            var image = BuildEvidence(root, path);
            if (image is null)
            {
                problems.Add("the kernel path, size and digest do not describe one file: an image the backend "
                             + "cannot verify is an image that must not be started");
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
                    BootMarker = Text(root, "marker.prefix"),
                    Nonce = Text(root, "marker.nonce"),
                    InitrdPath = Text(root, "qemu.initrd"),
                    KernelCommandLine = Text(root, "qemu.append"),
                    SerialLogPath = Text(root, "qemu.serial"),
                    BuiltAt = Text(root, "built_at"),
                    Origin = Text(root, "kernel.origin"),
                },
            };
        }
    }

    private static GuestImageLoadResult Refused(string path, IReadOnlyList<string> problems) =>
        new() { Path = path, Problems = problems };

    /// <summary>
    /// The image the backend will verify: the builder's kernel path, size and digest, with the kind it declared.
    /// A bad size or a digest that is not 64 hex is refused rather than repaired, because the backend's
    /// comparison is the check that matters and a placeholder written here would decide that check in advance.
    /// </summary>
    private static GuestImageEvidence? BuildEvidence(JsonElement root, string recordPath)
    {
        var path = Text(root, "qemu.kernel");
        var sizeText = Text(root, "kernel.bytes");
        var digest = Text(root, "kernel.sha256");
        if (path.Length == 0
            || !long.TryParse(sizeText, NumberStyles.None, CultureInfo.InvariantCulture, out var bytes)
            || bytes <= 0
            || digest.Length != 64
            || !IsHex(digest))
        {
            return null;
        }

        return new GuestImageEvidence
        {
            Path = path,
            Sha256 = digest.ToLowerInvariant(),
            SizeBytes = bytes,
            Kind = KindOf(Text(root, "kernel.kind")),
            Origin = $"declared by the record at {recordPath}",
        };
    }

    /// <summary>
    /// Hex, spelled out. <c>Uri.IsHexDigit</c> and <c>char.IsHexString</c> both exist and both accept a string
    /// that is not a digest; the only thing worth refusing here is a value that cannot be one at all — a
    /// truncated paste, a filename, an object where a hex digit was expected.
    /// </summary>
    private static bool IsHex(string value) =>
        value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f' or >= 'A' and <= 'F');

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
