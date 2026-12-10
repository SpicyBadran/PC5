using Pc5.Core.Lifecycle;

namespace Pc5.Core.Execution;

/// <summary>
/// What a piece of evidence proves, as PC5 grades it. This ladder is the project's
/// defence against its own most likely failure: reporting infrastructure progress as
/// genuine guest execution.
/// </summary>
public enum EvidenceLevel
{
    /// <summary>E0 - research and design only. Proves understanding, nothing else.</summary>
    Research,

    /// <summary>E1 - the Windows application builds. Proves the host application exists.</summary>
    ApplicationBuilds,

    /// <summary>E2 - a generic guest boots. Proves the execution infrastructure works.</summary>
    GenericGuest,

    /// <summary>E3 - a PS5-related component is identified and validated. Compatibility progress.</summary>
    IdentifiedComponent,

    /// <summary>E4 - authorised PS5 system-software components execute. Partial genuine execution.</summary>
    GenuineComponents,

    /// <summary>E5 - the genuine PS5 operating system boots. The core objective.</summary>
    GenuineOsBoots,

    /// <summary>E6 - the genuine guest operates inside PC5 with validated devices and services.</summary>
    IntegratedGuest,
}

/// <summary>What is actually running under a backend. The distinction is not cosmetic.</summary>
public enum GuestKind
{
    /// <summary>Nothing is running.</summary>
    None,

    /// <summary>A PC5-authored workload, used to exercise the lifecycle. Never a PS5 claim.</summary>
    TestWorkload,

    /// <summary>A general-purpose guest OS, e.g. a stock Linux or Windows image.</summary>
    GenericGuest,

    /// <summary>A component identified as PS5 system software, run in isolation.</summary>
    Ps5Component,

    /// <summary>The genuine PS5 operating system, as a guest.</summary>
    Ps5SystemSoftware,
}

/// <summary>How a caller asks for a lifecycle to be configured.</summary>
public sealed record ExecutionConfiguration
{
    public required string BackendId { get; init; }
    public int GuestMemoryMiB { get; init; } = 512;
    public int GuestProcessors { get; init; } = 2;
    public string? StorageDirectory { get; init; }
    public string? FirmwarePath { get; init; }

    /// <summary>
    /// Explicit QEMU guest platform for record-backed kernel/initramfs launches. These are guest-model inputs,
    /// not measurements of the host CPU and not a statement about the genuine PS5's unpublished requirements.
    /// The backend checks that the final argument vector carries these exact values before process creation.
    /// </summary>
    public string? GuestMachine { get; init; }

    public string? GuestAcceleration { get; init; }

    public string? GuestCpuModel { get; init; }

    /// <summary>
    /// What will actually run, identified by content. A backend with no image has nothing to boot,
    /// and it says so rather than running its own process and calling that a guest.
    /// </summary>
    public GuestImageEvidence? GuestImage { get; init; }

    /// <summary>
    /// The initramfs the emulator will load, when the launch is described by a guest-image record. Its size and
    /// digest are independently recorded and checked by the backend; the kernel image alone is not the complete
    /// executable input to a <c>-kernel</c>/<c>-initrd</c> launch.
    /// </summary>
    public GuestFileEvidence? GuestInitramfs { get; init; }

    /// <summary>
    /// The exact record-derived marker prefix through <c>bootid=</c>, including this launch's nonce. When set, the
    /// backend requires that exact prefix followed by one canonical UUID boot id; a different nonce, bare marker,
    /// prefix collision, missing boot id or extra suffix is not a completion. Null preserves the generic whole-word
    /// marker contract for non-record test/workload configurations.
    /// </summary>
    public string? ExpectedBootLine { get; init; }

    /// <summary>The line the guest must write for the lifecycle to be called a boot. It is a caller
    /// input because only the guest knows its own completion; nothing in PC5 invents a default.
    /// When <see cref="ExpectedBootLine"/> is supplied, this remains the prefix named by that same record and the
    /// launch-bound format is enforced instead of the generic whole-word rule. See
    /// <see cref="EmulatedGuestBackend"/>, and run 141641674685 for what containment cost.</summary>
    public string? BootMarker { get; init; }

    /// <summary>How long the backend waits for that line before it calls the attempt a failure. A
    /// timeout is a measurement of the guest, so it is declared here and enforced in the backend.</summary>
    public TimeSpan BootTimeout { get; init; } = TimeSpan.FromMinutes(3);

    /// <summary>Free text naming the workload, so a log can be read years later.</summary>
    public string Label { get; init; } = "unlabelled";
}

/// <summary>What a backend says about itself at a moment in time.</summary>
public sealed record ExecutionStatus
{
    public required ExecutionState State { get; init; }
    public required GuestKind Guest { get; init; }
    public required EvidenceLevel Level { get; init; }
    public required string BackendId { get; init; }
    public string Detail { get; init; } = string.Empty;
    public DateTimeOffset AtUtc { get; init; } = DateTimeOffset.UtcNow;

    /// <summary>
    /// The claim this status is allowed to support, and nothing wider. A generic VM at E2
    /// cannot be described as PS5 execution, and the string the application prints says so.
    /// </summary>
    public string AllowableClaim() => Level switch
    {
        EvidenceLevel.Research => "design only; nothing has run",
        EvidenceLevel.ApplicationBuilds => "the PC5 application exists; no guest has been started",
        EvidenceLevel.GenericGuest => $"a generic guest ran under {BackendId}; this is not PS5 execution",
        EvidenceLevel.IdentifiedComponent => "a component was identified; it has not been shown to be a booting OS",
        EvidenceLevel.GenuineComponents => "authorised PS5 components executed; the operating system did not necessarily boot",
        EvidenceLevel.GenuineOsBoots => "the genuine PS5 operating system booted",
        EvidenceLevel.IntegratedGuest => "the genuine guest operates inside PC5 with devices and services validated",
        _ => "uncategorised evidence; treat as unproven",
    };
}

/// <summary>
/// The seam between the PC5 application and whatever executes a guest.
///
/// Deliberately narrow: the application may drive a lifecycle and read status, and nothing
/// else. Anything that would let a backend assert "PS5 running" without evidence is absent
/// by design.
/// </summary>
public interface IExecutionEngine
{
    string Id { get; }

    /// <summary>Human-facing name, printed in the UI. It must not overstate what runs.</summary>
    string DisplayName { get; }

    /// <summary>The highest evidence level this backend can produce, declared up front.</summary>
    EvidenceLevel MaximumEvidenceLevel { get; }

    Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default);

    Task InitializeAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken = default);

    Task StartAsync(CancellationToken cancellationToken = default);

    Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default);

    Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default);

    Task StopAsync(CancellationToken cancellationToken = default);

    Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default);
}

/// <summary>An opaque token for a pause, so a resume cannot be issued blindly.</summary>
public readonly record struct PauseHandle(Guid Id);

/// <summary>Whether this host can run this backend at all, with the reason.</summary>
public sealed record HostSupportResult(bool Supported, string Reason, EvidenceLevel Ceiling);

/// <summary>A file the emulator will load as part of a guest launch, bound to the bytes its record describes.</summary>
public sealed record GuestFileEvidence
{
    public required string Path { get; init; }

    public required long SizeBytes { get; init; }

    /// <summary>Lower-case hex, computed by the builder before the application opens the file.</summary>
    public required string Sha256 { get; init; }
}

/// <summary>
/// The artifact a guest backend was handed, recorded by content rather than by filename.
///
/// `Kind` belongs to the evidence and not to the caller's mood: it is the difference between a
/// PC5-authored workload and a generic guest, and therefore the difference between E1 and E2.
/// </summary>
public sealed record GuestImageEvidence
{
    public required string Path { get; init; }

    /// <summary>Lower-case hex, computed from the bytes that are about to run.</summary>
    public required string Sha256 { get; init; }

    public required long SizeBytes { get; init; }

    public required GuestKind Kind { get; init; }

    /// <summary>Where it came from, in the preparer's words: a distribution, a build target, an
    /// owner-supplied path. A checksum a reader cannot trace is a claim with the serial number filed off.</summary>
    public string Origin { get; init; } = string.Empty;
}

/// <summary>
/// The only thing that turns "a process was started" into "a guest reached its boot point": a line
/// the guest wrote, in the stream the guest owns. It is a record about an observation, so a boolean
/// cannot stand in for it anywhere in this tree.
/// </summary>
public sealed record GuestCompletionEvidence
{
    public required string Marker { get; init; }

    /// <summary>The whole line as it was read, not the marker alone: the tail is what a reader audits.</summary>
    public required string ObservedLine { get; init; }

    public required DateTimeOffset AtUtc { get; init; }

    /// <summary>Which guest stream it arrived on, verbatim: `serial`, `console`, `qmp-event`.</summary>
    public string Source { get; init; } = "serial";
}
