using System.Linq;
using System.Runtime.InteropServices;
using Microsoft.Win32;
using Pc5.Core.Diagnostics;
using Pc5.Core.Execution;
using Pc5.Core.Firmware;

namespace Pc5.App.Platform;

/// <summary>
/// The Windows half of host detection: the questions that can only be asked on a Windows
/// host, asked in a way that stays inside its own rights. Each finding says what it does not
/// prove, because a Windows capability list is not PS5 evidence and will never be quoted as
/// such. Everything here degrades to <c>null</c> (unknown) rather than to "no".
/// </summary>
public sealed class WindowsHostProbe : IHostCapabilityProbe
{
    /// <summary>
    /// The package the user configured, if any. Optional because the probe is also constructed by tests
    /// and by the cross-platform path with no settings object in hand; `null` means "nothing was
    /// configured for this process", which the findings below report as themselves rather than as an
    /// absence of firmware.
    /// </summary>
    public WindowsHostProbe(string? firmwarePath = null, string? firmwareExpectedSha256 = null,
        long? firmwareExpectedSizeBytes = null)
    {
        FirmwarePath = firmwarePath;
        FirmwareExpectedSha256 = firmwareExpectedSha256;
        FirmwareExpectedSizeBytes = firmwareExpectedSizeBytes;
    }

    /// <summary>The path this probe will look at, exactly as configured. Never guessed, never defaulted.</summary>
    public string? FirmwarePath { get; }

    /// <summary>
    /// The digest the bytes at <see cref="FirmwarePath"/> are expected to have, exactly as configured. May be
    /// null, and null is the common case: it is the reason the integrity finding has a state named
    /// <c>not_requested</c> instead of always having a verdict.
    /// </summary>
    public string? FirmwareExpectedSha256 { get; }

    /// <summary>The independently configured payload byte count, if present; never inferred from the file.</summary>
    public long? FirmwareExpectedSizeBytes { get; }

    public string Id => "windows-host";

    public async Task<HostCapabilities> DetectAsync(CancellationToken cancellationToken = default)
    {
        var portable = await new RuntimeHostProbe().DetectAsync(cancellationToken).ConfigureAwait(false);
        var findings = new List<CapabilityFinding>(portable.Findings);

        for (var index = 0; index < findings.Count; index++)
        {
            if (findings[index].Name == "virtualization-backend")
            {
                findings[index] = HypervisorSurface();
            }
            else if (findings[index].Name == "genuine-ps5-system-software-input")
            {
                findings[index] = FirmwareInput();
            }
        }

        findings.Add(GraphicsSurface());
        findings.Add(VirtualMachinePlatformRole());
        findings.Add(ContainerStructure());
        findings.Add(ContainerIntegrity());

        return portable with
        {
            Findings = findings,
            ProbedAtUtc = DateTimeOffset.UtcNow,
        };
    }

    /// <summary>
    /// Whether the Windows Hypervisor Platform API surface is present on this host. The
    /// check is that the platform DLL can be loaded, which is weaker than "the hypervisor can
    /// run a guest" and says so: the difference is whether the role is enabled and whether a
    /// guest would be accepted, neither of which a load test establishes.
    /// </summary>
    private static CapabilityFinding HypervisorSurface()
    {
        var loadable = false;
        try
        {
            loadable = NativeLibrary.TryLoad("WinHvPlatform.dll", typeof(WindowsHostProbe).Assembly,
                DllImportSearchPath.SafeDirectories, out var handle);
            if (loadable)
            {
                NativeLibrary.Free(handle);
            }
        }
        catch (Exception exception) when (exception is DllNotFoundException or BadImageFormatException or EntryPointNotFoundException)
        {
            loadable = false;
        }

        return new CapabilityFinding
        {
            Name = "virtualization-backend",
            Supported = loadable,
            Evidence = loadable
                ? "WinHvPlatform.dll loaded from a safe search path"
                : "WinHvPlatform.dll could not be loaded on this host",
            Meaning = loadable
                ? "the Windows Hypervisor Platform API surface exists here"
                : "no Windows hypervisor API surface was found to try",
            NotProven = "that the platform is enabled for this user, that a guest would be accepted, or that any PS5 guest requirement could be satisfied through it",
        };
    }

    /// <summary>Whether the Virtual Machine Platform Windows feature appears to be installed.</summary>
    private static CapabilityFinding VirtualMachinePlatformRole() => new()
    {
        Name = "windows-virtualization-state",
        Supported = null,
        Evidence = "not queried: reading Hyper-V role state needs a privileged query PC5 does not perform",
        Meaning = "unknown on this host by design",
        NotProven = "nothing; this finding exists to keep the absence of a measurement visible",
    };

    /// <summary>
    /// The host display adapter, read from the class key the Plug and Play manager writes. It
    /// is used to describe what PC5 will render onto. It is not a statement about guest-visible
    /// GPU behaviour: presenting a surface in a window is not executing a console GPU's command
    /// stream, and no part of this finding may be read as graphics compatibility.
    /// </summary>
    /// <summary>The PnP class key for display adapters; the GUID is the standard one, not a PC5 choice.</summary>
    private const string DisplayClassKey =
        @"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";

    private static CapabilityFinding GraphicsSurface()
    {
        string? description = null;
        string? classIndex = null;
        try
        {
            using var root = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Default)
                .OpenSubKey(DisplayClassKey);
            // The class subkeys are zero-padded indices, and the finding used to take the first one
            // `GetSubKeyNames()` happened to yield while describing it as "the host's first display adapter"
            // — a claim about order the platform does not make. So the candidate keys are ordered by their
            // numeric value, low first, and the index the description came from is carried into the evidence
            // line: what this row asserts is "class 0000 says X", which a reader can go and check.
            // The keys are fixed-width zero-padded numerals, so ordinal order *is* numeric order and no
            // culture-sensitive parse is needed to get the adapter classes in the order the registry meant.
            var indexes = (root?.GetSubKeyNames() ?? Array.Empty<string>())
                .Where(name => name.Length == 4 && name.All(char.IsDigit))
                .OrderBy(name => name, StringComparer.Ordinal)
                .ToList();
            foreach (var name in indexes)
            {
                using var sub = root!.OpenSubKey(name);
                if (sub?.GetValue("DriverDesc") is string candidate && !string.IsNullOrWhiteSpace(candidate))
                {
                    description = candidate;
                    classIndex = name;
                    break;
                }
            }
        }
        catch (Exception exception) when (exception is UnauthorizedAccessException or IOException)
        {
            description = null;
        }

        return new CapabilityFinding
        {
            Name = "host-display-adapter",
            Supported = description is not null,
            Evidence = description is null
                ? "the display class key yielded no driver description for this session"
                : $"registry class {classIndex} DriverDesc = {description}",
            Meaning = description is null
                ? "unknown"
                : $"the host's display adapter at class {classIndex} reports itself as {description}",
            NotProven = "anything about guest graphics: no RDNA2 command stream was decoded, and a host adapter is not a guest GPU",
        };
    }

    /// <summary>
    /// The input-presence row is deliberately not an integrity comparison. It classifies the configured path
    /// from a bounded prefix without hashing a potentially multi-gigabyte payload; configured digest and size
    /// expectations are reported by the separate container-integrity finding below.
    /// </summary>
    private CapabilityFinding FirmwareInput()
    {
        var report = FirmwareArtifactProbe.DescribePresence(FirmwarePath);
        return new CapabilityFinding
        {
            Name = "genuine-ps5-system-software-input",
            // Presence and a user-supplied expectation do not establish genuine Sony provenance.
            Supported = null,
            Evidence = $"firmware probe status: {report.Status}; path: {report.Path}; "
                + $"detail: {report.Detail ?? "(none)"}; bytes-read={report.ReadBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none"}; "
                + $"file-length={report.FileLengthBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "unknown"}",
            Meaning = report.Status switch
            {
                FirmwareArtifactStatus.Absent => "nothing is configured, or the configured path does not exist",
                FirmwareArtifactStatus.PointerOnly =>
                    "the configured path holds Git LFS pointer text: its payload size is only a declaration, and those payload bytes are not here",
                FirmwareArtifactStatus.Unreadable => "the configured path exists, but a complete read could not be established",
                FirmwareArtifactStatus.PresentUncompared =>
                    "a payload was hashed without a declaration supplied to this row; any configured digest/size expectation is reported separately",
                FirmwareArtifactStatus.PresentHashNotComputed =>
                    "a file is present, but this bounded presence row did not compute a full-file digest; configured comparisons are reported separately",
                FirmwareArtifactStatus.PresentHashDiffers =>
                    "the bytes at the configured path do not have the supplied declaration's SHA-256",
                FirmwareArtifactStatus.PresentSizeDiffers =>
                    "the digest matches the supplied declaration, but the measured byte count differs from its declared payload size",
                FirmwareArtifactStatus.PresentHashMatches =>
                    "the payload's digest and measured byte count match the supplied declaration, and nothing beyond that",
                _ => "unknown",
            },
            NotProven = "that the file is genuine Sony system software, that a configured digest is authenticated, or that any contents could execute",
        };
    }

    /// <summary>
    /// The second, independent question: what does the container itself say? Kept apart from the input
    /// finding on purpose. A payload can be present and hashed while its table is ciphertext, and a
    /// table can be readable while every component inside it remains encrypted; folding the two into one
    /// line is how "verified" starts to mean "runnable".
    /// </summary>
    private CapabilityFinding ContainerStructure()
    {
        var report = PupContainer.Probe(FirmwarePath ?? string.Empty);
        return new CapabilityFinding
        {
            Name = "ps5-container-structure",
            Supported = report.Verdict switch
            {
                PupContainerVerdict.HeaderReadable => true,
                PupContainerVerdict.Absent or PupContainerVerdict.NotAPup or PupContainerVerdict.PointerOnly => null,
                _ => false,
            },
            Evidence = $"container verdict: {report.Verdict}; layouts: " +
                       (report.LayoutsConsistent.Count > 0 ? string.Join(", ", report.LayoutsConsistent) : "(none)") +
                       $"; entropy per byte over the table region: {PupCrossLanguageFormat(report.TableEntropy)}",
            Meaning = report.Detail,
            NotProven = report.NotProven,
        };
    }

    /// <summary>
    /// The third question the app may ask about the configured path: not what the container is, and not
    /// whether it is here, but whether the bytes at the path are the bytes somebody expected.
    /// </summary>
    /// <remarks>
    /// Three findings, three ceilings, on purpose. The input row answers "is the payload here", the
    /// structure row answers "is the table legible", and this row answers "do these bytes hash to what was
    /// declared" — and the last of those is the one a reader most often mistakes for the other two, which
    /// is why the pointer case reports digest and optional size agreement between declarations with its own
    /// ceiling rather than as a verification. The probe's container verdict is passed in rather than recomputed, so the
    /// refusal to call a pointer a payload is the *same* refusal the structure row already made.
    /// </remarks>
    private CapabilityFinding ContainerIntegrity()
    {
        var container = PupContainer.Probe(FirmwarePath ?? string.Empty);
        var integrity = PupContainer.VerifyIntegrity(FirmwarePath ?? string.Empty, FirmwareExpectedSha256, container,
            expectedPayloadBytes: FirmwareExpectedSizeBytes);
        return new CapabilityFinding
        {
            Name = "ps5-container-integrity",
            Supported = integrity.State switch
            {
                PupIntegrityState.Match => true,
                PupIntegrityState.Mismatch => false,

                // Refusal and no-comparison states stay unknown rather than becoming `no`: a pointer file is
                // not a failed payload, and an invalid expectation is not a mismatch. Written out one state at
                // a time rather than as a default, so every state added to the library has to be decided here
                // before the report can print it — the rule `FirmwareInput` follows for its own enum.
                PupIntegrityState.NotRequested => null,
                PupIntegrityState.NotComputed => null,
                PupIntegrityState.NotAPayload => null,
                PupIntegrityState.InvalidExpectation => null,
                PupIntegrityState.Unavailable => null,
                _ => null,
            },
            Evidence = $"state={integrity.State.ToString().ToLowerInvariant()}; "
                + $"subject={(container.Verdict == PupContainerVerdict.PointerOnly ? "pointer-text" : "bytes-at-path")}; "
                + $"expected={(integrity.ExpectedSha256 is null ? "none configured" : integrity.ExpectedSha256)}; "
                + $"computed={(integrity.ComputedSha256 is null ? "not computed" : integrity.ComputedSha256)}; "
                + $"hashed-bytes={(integrity.HashedBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "0")}; "
                + $"size-bytes={(integrity.SizeBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none")}; "
                + $"expected-payload-bytes={(integrity.ExpectedPayloadBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none")}; "
                + $"measured-size-matches={(integrity.MeasuredPayloadSizeMatches is null ? "n/a" : integrity.MeasuredPayloadSizeMatches.Value ? "yes" : "no")}; "
                + $"declared-payload-bytes={(integrity.DeclaredPayloadBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none")}; "
                + $"declared-size-matches={(integrity.DeclaredPayloadSizeMatches is null ? "n/a" : integrity.DeclaredPayloadSizeMatches.Value ? "yes" : "no")}; "
                + $"hash-ceiling-bytes={(integrity.HashCeilingBytes ?? PupContainer.MaxHashBytes).ToString(System.Globalization.CultureInfo.InvariantCulture)}; "
                + $"declared-oid-matches={(integrity.DeclarationAgrees is null ? "n/a" : integrity.DeclarationAgrees.Value ? "yes" : "no")}",
            Meaning = IntegrityMeaning(integrity.State, integrity.Detail),
            NotProven = integrity.Ceiling,
        };
    }

    /// <summary>
    /// What each integrity state means for the user, said before the library's own sentence and not instead
    /// of it. The framing matters because refusal states can look alike in a summary while meaning different
    /// things: nobody supplied an expectation, this build declined to hash, the path holds pointer text, an
    /// expectation is malformed, or the bytes could not be read completely.
    /// </summary>
    private static string IntegrityMeaning(PupIntegrityState state, string detail) =>
        state switch
        {
            PupIntegrityState.Match => $"the bytes at the configured path were hashed and satisfy the configured digest and any expected size: {detail}",
            PupIntegrityState.Mismatch =>
                $"the bytes at the configured path were hashed but do not satisfy every configured digest/size expectation: {detail}",
            PupIntegrityState.NotRequested =>
                $"nothing was configured as the expectation, so nothing was compared: {detail}",
            PupIntegrityState.NotComputed =>
                $"the file is larger than this build hashes, so no digest of it exists here: {detail}",
            PupIntegrityState.NotAPayload =>
                $"the file is a Git LFS pointer, so only its declared digest and optional payload size were compared with expectations: {detail}",
            PupIntegrityState.InvalidExpectation =>
                $"the configured digest/size expectation is invalid or incomplete, so no integrity comparison was made: {detail}",
            PupIntegrityState.Unavailable =>
                $"the expected bytes could not be read completely, so no integrity comparison was made: {detail}",
            _ => $"the reader reached a state the application has no sentence for: {detail}",
        };

    /// <summary>Printed the way the cross-language fixture prints it, so the report and the tests agree.</summary>
    private static string PupCrossLanguageFormat(double entropy) =>
        entropy.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture);
}
