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
    public WindowsHostProbe(string? firmwarePath = null, string? firmwareExpectedSha256 = null)
    {
        FirmwarePath = firmwarePath;
        FirmwareExpectedSha256 = firmwareExpectedSha256;
    }

    /// <summary>The path this probe will look at, exactly as configured. Never guessed, never defaulted.</summary>
    public string? FirmwarePath { get; }

    /// <summary>
    /// The digest the bytes at <see cref="FirmwarePath"/> are expected to have, exactly as configured. May be
    /// null, and null is the common case: it is the reason the integrity finding has a state named
    /// <c>not_requested</c> instead of always having a verdict.
    /// </summary>
    public string? FirmwareExpectedSha256 { get; }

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
    /// Whether the *input* is here, in the only sense this host can measure: identity against the object
    /// the repository's pointer declares. Nothing in this finding is about the input's contents, and the
    /// meaning line is now composed from the measurement instead of asserting a constant, because a
    /// report that said "nothing configured" while a 1.4 GB package sat at the configured path was not
    /// cautious, it was wrong.
    /// </summary>
    private CapabilityFinding FirmwareInput()
    {
        var report = FirmwareArtifactProbe.Describe(FirmwarePath);
        return new CapabilityFinding
        {
            Name = "genuine-ps5-system-software-input",
            Supported = report.Status == FirmwareArtifactStatus.PresentHashMatches ? true : null,
            Evidence = $"firmware probe status: {report.Status}; path: {report.Path ?? "(none)"}",
            Meaning = report.Status switch
            {
                FirmwareArtifactStatus.Absent => "nothing is configured, or the configured path does not exist",
                FirmwareArtifactStatus.PointerOnly =>
                    "the tracked path holds a Git LFS pointer: a payload of that size is declared, and is not here",
                FirmwareArtifactStatus.Unreadable => "a payload exists and could not be read by this process",
                FirmwareArtifactStatus.PresentUncompared =>
                    "a payload was read and hashed, with nothing declared to compare it against",
                FirmwareArtifactStatus.PresentHashDiffers =>
                    "the bytes at the configured path are not the object the repository declares: an unrelated file",
                FirmwareArtifactStatus.PresentHashMatches =>
                    "the payload the repository declares is present, byte for byte, and nothing beyond that",
                _ => "unknown",
            },
            NotProven = "that any such package is obtainable lawfully, or that its contents could execute",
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
    /// is why the pointer case is reported as an agreement between two strings with its own ceiling rather
    /// than as a verification. The probe's container verdict is passed in rather than recomputed, so the
    /// refusal to call a pointer a payload is the *same* refusal the structure row already made.
    /// </remarks>
    private CapabilityFinding ContainerIntegrity()
    {
        var container = PupContainer.Probe(FirmwarePath ?? string.Empty);
        var integrity = PupContainer.VerifyIntegrity(FirmwarePath ?? string.Empty, FirmwareExpectedSha256, container);
        return new CapabilityFinding
        {
            Name = "ps5-container-integrity",
            Supported = integrity.State switch
            {
                PupIntegrityState.Match => true,
                PupIntegrityState.Mismatch => false,

                // `not_requested`, `not_computed` and `not_a_payload` are all "this host has not compared the
                // bytes", and rendering any of them as `no` would be a claim in the other direction: a
                // pointer file is not a failed payload, it is a payload nobody has. Written out one state at
                // a time rather than as a default, so a sixth state added to the library has to be decided
                // here before the report can print it — the rule `FirmwareInput` follows for its own enum.
                PupIntegrityState.NotRequested => null,
                PupIntegrityState.NotComputed => null,
                PupIntegrityState.NotAPayload => null,
                _ => null,
            },
            Evidence = $"state={integrity.State.ToString().ToLowerInvariant()}; "
                + $"subject={(container.Verdict == PupContainerVerdict.PointerOnly ? "pointer-text" : "bytes-at-path")}; "
                + $"expected={(integrity.ExpectedSha256 is null ? "none configured" : integrity.ExpectedSha256)}; "
                + $"computed={(integrity.ComputedSha256 is null ? "not computed" : integrity.ComputedSha256)}; "
                + $"hashed-bytes={(integrity.HashedBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "0")}; "
                + $"size-bytes={(integrity.SizeBytes?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none")}; "
                + $"hash-ceiling-bytes={(integrity.HashCeilingBytes ?? PupContainer.MaxHashBytes).ToString(System.Globalization.CultureInfo.InvariantCulture)}; "
                + $"declaration-agrees={(integrity.DeclarationAgrees is null ? "n/a" : integrity.DeclarationAgrees.Value ? "yes" : "no")}",
            Meaning = IntegrityMeaning(integrity.State, integrity.Detail),
            NotProven = integrity.Ceiling,
        };
    }

    /// <summary>
    /// What each integrity state means for the user, said before the library's own sentence and not instead
    /// of it. The framing matters per state because the three "no comparison happened" states look alike in a
    /// summary and mean different things to a person holding a file: nobody expected anything, this build
    /// declined to hash it, and the file is a pointer whose payload is elsewhere.
    /// </summary>
    private static string IntegrityMeaning(PupIntegrityState state, string detail) =>
        state switch
        {
            PupIntegrityState.Match => $"the bytes at the configured path were hashed and equal the expectation: {detail}",
            PupIntegrityState.Mismatch =>
                $"the bytes at the configured path were hashed and are not the expected ones: {detail}",
            PupIntegrityState.NotRequested =>
                $"nothing was configured as the expectation, so nothing was compared: {detail}",
            PupIntegrityState.NotComputed =>
                $"the file is larger than this build hashes, so no digest of it exists here: {detail}",
            PupIntegrityState.NotAPayload =>
                $"the file is a Git LFS pointer, so the only two things compared were strings: {detail}",
            _ => $"the reader reached a state the application has no sentence for: {detail}",
        };

    /// <summary>Printed the way the cross-language fixture prints it, so the report and the tests agree.</summary>
    private static string PupCrossLanguageFormat(double entropy) =>
        entropy.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture);
}
