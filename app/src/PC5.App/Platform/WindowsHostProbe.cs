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
    public WindowsHostProbe(string? firmwarePath = null)
    {
        FirmwarePath = firmwarePath;
    }

    /// <summary>The path this probe will look at, exactly as configured. Never guessed, never defaulted.</summary>
    public string? FirmwarePath { get; }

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
    private static CapabilityFinding GraphicsSurface()
    {
        string? description = null;
        try
        {
            using var root = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Default)
                .OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}");
            foreach (var name in root?.GetSubKeyNames() ?? Array.Empty<string>())
            {
                if (!name.StartsWith("0", StringComparison.Ordinal))
                {
                    continue;
                }

                using var sub = root!.OpenSubKey(name);
                if (sub?.GetValue("DriverDesc") is string candidate && !string.IsNullOrWhiteSpace(candidate))
                {
                    description = candidate;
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
                : $"registry DriverDesc = {description}",
            Meaning = description is null
                ? "unknown"
                : $"the host's first display adapter reports itself as {description}",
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

    /// <summary>Printed the way the cross-language fixture prints it, so the report and the tests agree.</summary>
    private static string PupCrossLanguageFormat(double entropy) =>
        entropy.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture);
}
