using System.Runtime.InteropServices;
using Pc5.Core.Diagnostics;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The JIT-enabled ISA view for this process, checked separately from raw host CPUID and guest CPU requirements.
/// </summary>
/// <remarks>
/// The read itself cannot be pinned to a value: whether AVX2 is enabled belongs to the host, and a test that
/// asserted a particular feature set would be a test of the machine that runs it. What is pinned here is the
/// shape — that the two lists together answer for every class the type says it asks about, that the ceiling
/// is the CPUID sentence rather than another subsystem's caveat, and that the evidence line is stable across
/// calls, because the report prints it and a reader compares two runs on one box. Those are also the three
/// ways a composed string like this one goes wrong in production: a class dropped from both lists, a caveat
/// copied from the neighbour, and a set enumerated in dictionary order.
/// </remarks>
public sealed class HostInstructionSetSurfaceTests
{
    [Fact]
    public void EveryClassTheSurfaceClaimsToQueryIsAccountedForExactlyOnce()
    {
        var report = HostInstructionSetSurface.Read();
        var named = report.EnabledClasses.Concat(report.NotApplicableClasses).ToList();

        // `X86Base` is reported as its own field rather than in either list, so the expectation is the
        // queried set minus that one name.
        var expected = HostInstructionSetSurface.QueriedClasses
            .Where(name => name != "X86Base")
            .OrderBy(name => name, StringComparer.Ordinal)
            .ToList();
        Assert.Equal(expected, named.OrderBy(name => name, StringComparer.Ordinal).ToList());
        Assert.Equal(named.Count, named.Distinct().Count());
    }

    [Fact]
    public void TheCeilingNamesCpuidAndBorrowsNoOtherSubsystemsCaveat()
    {
        Assert.Contains("CPUID", HostInstructionSetSurface.Ceiling, StringComparison.Ordinal);
        Assert.Contains("guest", HostInstructionSetSurface.Ceiling, StringComparison.Ordinal);
        // The sentences below belong to the container reader, and a copy-paste of one of them into a CPU row
        // would leave the report sounding like a firmware finding.
        // `Assert.DoesNotContain(string, string, StringComparison)` is not an overload every xUnit image
        // ships, so a refusal is written as `Assert.False(… Contains …)`: §113's compile lesson applies to
        // assertions as much as to scopes.
        Assert.False(HostInstructionSetSurface.Ceiling.Contains("container", StringComparison.Ordinal));
        Assert.False(HostInstructionSetSurface.Ceiling.Contains("pointer", StringComparison.Ordinal));
    }

    [Fact]
    public void TheEvidenceLineIsTheSameOnTwoReadsOfOneProcess()
    {
        Assert.Equal(HostInstructionSetSurface.Read().EvidenceLine, HostInstructionSetSurface.Read().EvidenceLine);
        var evidence = HostInstructionSetSurface.Read().EvidenceLine;
        foreach (var field in new[] { "runtime ", "X86Base=", "enabled=", "not-applicable-or-refused=", "vector-register-bytes=" })
        {
            Assert.Contains(field, evidence, StringComparison.Ordinal);
        }
    }

    [Fact]
    public void AForeignArchitectureReportsNotApplicableRatherThanThirteenRefusals()
    {
        var report = HostInstructionSetSurface.Read();
        var architecture = RuntimeInformation.ProcessArchitecture;
        var x86 = architecture is Architecture.X64 or Architecture.X86;

        Assert.Equal(x86, report.X86BaseSupported || !x86);
        if (!x86)
        {
            Assert.False(report.X86BaseSupported, "the base class answered on an architecture that does not own it");
            Assert.Contains("Sse2", report.NotApplicableClasses, StringComparer.Ordinal);
            Assert.Contains("Avx2", report.NotApplicableClasses, StringComparer.Ordinal);
        }
        else
        {
            // On the family this host does own, "not applicable" is the ARM half plus whatever the runtime
            // refused; the two are separated in prose by the row's meaning line, not by inventing a third
            // list, so the assertion here is only that an empty enabled set is impossible for an x64 process.
            Assert.Contains("Sse2", report.EnabledClasses.Concat(report.NotApplicableClasses).ToList(),
                            StringComparer.Ordinal);
            Assert.True(report.EnabledClasses.Count >= 1,
                        "an x86-64 process with no enabled classes at all means the probe read nothing");
        }
    }

    [Fact]
    public void TheVectorRegisterWidthIsReportedAsWhatTheRuntimeSaidNotAsACpuProperty()
    {
        var report = HostInstructionSetSurface.Read();
        Assert.InRange(report.VectorRegisterBytes, 0, 64);
        Assert.True(report.VectorRegisterBytes is 0 or 16 or 32 or 64,
                    $"vector width {report.VectorRegisterBytes} is not a register size the runtime reports");
        if (!report.X86BaseSupported && RuntimeInformation.ProcessArchitecture is not (Architecture.X64 or Architecture.X86))
        {
            Assert.Equal(0, report.VectorRegisterBytes);
        }
    }
}
