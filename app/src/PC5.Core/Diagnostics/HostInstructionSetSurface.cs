using System.Runtime.InteropServices;

namespace Pc5.Core.Diagnostics;

/// <summary>
/// What this process's own runtime will say about the instruction sets it has enabled — the only CPU
/// measurement PC5 can take without a native helper, and therefore the only one whose provenance a reviewer
/// can check on any host.
/// </summary>
/// <remarks>
/// <para>
/// The class exists because <c>docs/architecture/PS5_BOOT_DEPENDENCIES.json</c> claims the host "reports the
/// x86-64 long mode and the flags PC5's own guest needs", and until now nothing in the shipped application
/// queried a flag: the report had <c>architecture-x64</c>, which is a process-bitness check, and a
/// <c>cpu-features</c> row whose evidence line said <em>not queried</em>. A map line that describes a
/// measurement no code performs is worse than a map line that admits a gap, so the measurement was written
/// rather than the claim deleted.
/// </para>
/// <para>
/// What is queried here is <see cref="System.Runtime.Intrinsics"/>: the JIT's own answer to "may this
/// process compile code that uses AVX2". That is a property of the runtime, the OS and the CPU together, and
/// it says nothing about a guest. The distinction is not a hedge — there is no <c>CPUID</c> instruction
/// surface in .NET, and PC5 has no filter to inspect, so the guest-visible leaf values stay exactly as
/// unestablished after this call as before it. The row is <c>false</c>, not <c>unknown</c>, for exactly that
/// reason: what a guest would read from <c>CPUID</c> is not merely unmeasured here, it is something PC5 has
/// no mechanism to provide.
/// </para>
/// <para>
/// Every member below is guarded by <see cref="System.Runtime.Intrinsics.X86.X86Base.IsSupported"/> before
/// any x86 class is touched, and the ARM classes are touched only when the process architecture says ARM.
/// The types exist on every platform .NET ships, so this is caution about the read rather than about the
/// compile: an unguarded read on a runtime built for another instruction set returns false rather than
/// throwing, and a probe that throws inside a capability report would replace one honest sentence with an
/// exception in a log nobody reads.
/// </para>
/// </remarks>
public static class HostInstructionSetSurface
{
    /// <summary>The classes the runtime was asked about, in the order the report prints them.</summary>
    public static readonly IReadOnlyList<string> QueriedClasses = new[]
    {
        "X86Base", "Sse2", "Sse4.2", "Popcnt", "Aes", "Avx", "Avx2", "Bmi1", "Bmi2", "Avx512BW",
        "AdvSimd", "ArmAes",
    };

    /// <summary>The ceiling on everything this type reports. One string, so the app, the tests and the
    /// boot map cannot each carry their own version of it.</summary>
    public const string Ceiling =
        "what a guest would read from CPUID: PC5 exposes no CPUID surface to model, filter or compare, so "
        + "these flags describe the process this report was written in and not any virtual CPU";

    /// <summary>
    /// The snapshot, taken now. Cheap (eight static property reads) and side-effect free, so it may be called
    /// from a capability probe on every launch.
    /// </summary>
    public static HostInstructionSetReport Read()
    {
        // The *process* architecture, not the operating system's: an x64 process running under emulation on
        // ARM64 (and the reverse) is the case where the two disagree, and the runtime's own ISA decisions
        // follow the process. Reporting the machine's family here would be a claim about hardware the report
        // cannot execute on.
        var architecture = RuntimeInformation.ProcessArchitecture;
        var x86 = architecture is Architecture.X64 or Architecture.X86;
        var arm = architecture is Architecture.Arm or Architecture.Arm64;

        // Every read is conditioned on the family being the one that owns the class. `IsSupported` on a
        // foreign family is defined to be false, and the conditionals here exist so that the *report* can
        // say "not applicable to this architecture" instead of reporting thirteen falses that a reader would
        // tally into "this host has no AVX2", which is a claim about an instruction set it never tested.
        var enabled = new List<string>();
        var skipped = new List<string>();
        var x86BaseSupported = false;
        var vectorRegisterBytes = 0;

        if (x86)
        {
            x86BaseSupported = System.Runtime.Intrinsics.X86.X86Base.IsSupported;
            if (x86BaseSupported)
            {
                Add(enabled, skipped, "Sse2", System.Runtime.Intrinsics.X86.Sse2.IsSupported);
                Add(enabled, skipped, "Sse4.2", System.Runtime.Intrinsics.X86.Sse42.IsSupported);
                Add(enabled, skipped, "Popcnt", System.Runtime.Intrinsics.X86.Popcnt.IsSupported);
                Add(enabled, skipped, "Aes", System.Runtime.Intrinsics.X86.Aes.IsSupported);
                Add(enabled, skipped, "Avx", System.Runtime.Intrinsics.X86.Avx.IsSupported);
                Add(enabled, skipped, "Avx2", System.Runtime.Intrinsics.X86.Avx2.IsSupported);
                Add(enabled, skipped, "Bmi1", System.Runtime.Intrinsics.X86.Bmi1.IsSupported);
                Add(enabled, skipped, "Bmi2", System.Runtime.Intrinsics.X86.Bmi2.IsSupported);
                Add(enabled, skipped, "Avx512BW", System.Runtime.Intrinsics.X86.Avx512BW.IsSupported);

                // The widest register is derived from the classes the read above already settled, not from
                // `Vector128`/`Vector256`/`Vector512`: run `46717066851` printed `CS0117: 'Vector256' does
                // not contain a definition for 'IsSupported'` four times over, because those static classes
                // expose `IsHardwareAccelerated` and `Count`, and `IsSupported` belongs to the ISA classes.
                // Deriving it here also means the number and the list can never disagree, which two separate
                // probes of the same runtime could.
                vectorRegisterBytes = 0;
                if (enabled.Contains("Sse2"))
                {
                    vectorRegisterBytes = 16;
                }

                if (enabled.Contains("Avx2"))
                {
                    vectorRegisterBytes = 32;
                }

                if (enabled.Contains("Avx512BW"))
                {
                    vectorRegisterBytes = 64;
                }

                // The ARM classes are not "refused" on an x86 host — they are not this family's classes at
                // all, and the report keeps them in the same list as the refusals only so that the two lists
                // together always cover the eleven names in `QueriedClasses`. A reader who counted
                // "supported + refused" and expected thirteen on an x86 box would otherwise conclude the
                // probe had been cut short.
                skipped.Add("AdvSimd");
                skipped.Add("ArmAes");
            }
            else
            {
                foreach (var name in new[] { "Sse2", "Sse4.2", "Popcnt", "Aes", "Avx", "Avx2", "Bmi1", "Bmi2",
                                              "Avx512BW" })
                {
                    skipped.Add(name);
                }

                skipped.Add("AdvSimd");
                skipped.Add("ArmAes");
            }
        }
        else if (arm)
        {
            Add(enabled, skipped, "AdvSimd", System.Runtime.Intrinsics.Arm.AdvSimd.IsSupported);
            Add(enabled, skipped, "ArmAes", System.Runtime.Intrinsics.Arm.Aes.IsSupported);
            if (enabled.Contains("AdvSimd"))
            {
                vectorRegisterBytes = 16;
            }

            foreach (var name in new[] { "Sse2", "Sse4.2", "Popcnt", "Aes", "Avx", "Avx2", "Bmi1", "Bmi2",
                                          "Avx512BW" })
            {
                skipped.Add(name);
            }
        }
        else
        {
            foreach (var name in QueriedClasses)
            {
                if (name != "X86Base")
                {
                    skipped.Add(name);
                }
            }
        }

        enabled.Sort(StringComparer.Ordinal);
        skipped.Sort(StringComparer.Ordinal);
        return new HostInstructionSetReport
        {
            Architecture = architecture.ToString(),
            X86BaseSupported = x86BaseSupported,
            EnabledClasses = enabled,
            NotApplicableClasses = skipped,
            VectorRegisterBytes = vectorRegisterBytes,
            Ceiling = Ceiling,
        };
    }

    private static void Add(List<string> enabled, List<string> skipped, string name, bool isSupported)
    {
        if (isSupported)
        {
            enabled.Add(name);
        }
        else
        {
            skipped.Add(name);
        }
    }
}

/// <summary>
/// One read of <see cref="HostInstructionSetSurface"/>. A record rather than a set of strings, because the
/// capability finding has to be able to say which classes were *not tested* and a joined line cannot.
/// </summary>
public sealed record HostInstructionSetReport
{
    /// <summary><see cref="RuntimeInformation.ProcessArchitecture"/>, as the runtime names it.</summary>
    public required string Architecture { get; init; }

    /// <summary>Whether the runtime reports the x86-64 base class as available to this process.</summary>
    public required bool X86BaseSupported { get; init; }

    /// <summary>Classes the runtime says this process may use. Sorted, so two runs on one host agree.</summary>
    public required IReadOnlyList<string> EnabledClasses { get; init; }

    /// <summary>Classes tested and refused, plus every class this architecture does not own.</summary>
    public required IReadOnlyList<string> NotApplicableClasses { get; init; }

    /// <summary>The widest vector register the runtime reports, in bytes; 0 when none was applicable.</summary>
    public required int VectorRegisterBytes { get; init; }

    /// <summary>What the whole record does not establish. Never empty, never a placeholder.</summary>
    public required string Ceiling { get; init; }

    /// <summary>The one-line form the capability report prints as evidence.</summary>
    public string EvidenceLine =>
        $"runtime {Architecture}; X86Base={X86BaseSupported.ToString().ToLowerInvariant()}; "
        + $"enabled={(EnabledClasses.Count == 0 ? "(none)" : string.Join(",", EnabledClasses))}; "
        + $"not-applicable-or-refused={(NotApplicableClasses.Count == 0 ? "(none)" : string.Join(",", NotApplicableClasses))}; "
        + $"vector-register-bytes={VectorRegisterBytes}";
}
