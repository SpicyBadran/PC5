using System.Buffers.Binary;
using System.Runtime.InteropServices;
using System.Text;
using Pc5.Core.Diagnostics;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class HostCpuInventoryTests
{
    [Fact]
    public void ActualReadIsHostScopedBoundedAndNeverClaimsPs5Compatibility()
    {
        var report = HostCpuInventory.Read();

        Assert.Equal(RuntimeInformation.ProcessArchitecture.ToString(), report.Architecture);
        Assert.Equal(HostCpuInventory.Ceiling, report.Ceiling);
        Assert.Contains("host CPUID registers only", report.Ceiling, StringComparison.Ordinal);
        Assert.Contains("generic QEMU profile", report.Ceiling, StringComparison.Ordinal);
        Assert.Contains("guest CPUID", report.Ceiling, StringComparison.Ordinal);
        Assert.Contains("genuine PS5 CPU compatibility", report.Ceiling, StringComparison.Ordinal);
        if (report.Available)
        {
            Assert.Contains("host-only-not-a-guest-or-compatibility-result", report.EvidenceLine, StringComparison.Ordinal);
            Assert.True(report.Architecture is "X86" or "X64");
            Assert.NotNull(report.VendorId);
            Assert.Equal(12, report.VendorId!.Length);
            Assert.NotNull(report.MaximumBasicLeaf);
            Assert.NotNull(report.MaximumExtendedLeaf);
            Assert.Contains("max-basic-leaf=0x", report.EvidenceLine, StringComparison.Ordinal);
        }
        else
        {
            Assert.Null(report.VendorId);
            Assert.Null(report.Brand);
            Assert.Null(report.Leaf1Registers);
            Assert.Contains("unavailable", report.EvidenceLine, StringComparison.Ordinal);
        }
    }

    [Fact]
    public void ReadsVendorAndOnlyTheBasicAndExtendedLeavesAdvertisedByTheirRoots()
    {
        var calls = new List<(uint Leaf, uint Subleaf)>();
        var report = HostCpuInventory.Read(Architecture.X64, cpuidSupported: true, (leaf, subleaf) =>
        {
            calls.Add((leaf, subleaf));
            if (leaf == 0)
            {
                return new CpuidRegisters(7, Pack4("Auth"), Pack4("cAMD"), Pack4("enti"));
            }
            if (leaf == 1)
            {
                return new CpuidRegisters(0x00100f82, 0x11223344, 0x55667788, 0x99aabbcc);
            }
            if (leaf == 7 && subleaf == 0)
            {
                return new CpuidRegisters(0, 0x01020304, 0x11121314, 0x21222324);
            }
            if (leaf == 0x80000000)
            {
                return new CpuidRegisters(0x80000004, 0, 0, 0);
            }
            if (leaf == 0x80000001)
            {
                return new CpuidRegisters(0, 0, 0x31415926, 0x27182818);
            }
            if (leaf is >= 0x80000002 and <= 0x80000004)
            {
                return BrandLeaf(leaf);
            }

            throw new InvalidOperationException($"The probe read an unadvertised CPUID leaf 0x{leaf:X8}");
        });

        Assert.True(report.Available);
        Assert.Equal("AuthenticAMD", report.VendorId);
        Assert.Equal("Synthetic test CPU", report.Brand);
        Assert.Equal(7u, report.MaximumBasicLeaf);
        Assert.Equal(0x80000004u, report.MaximumExtendedLeaf);
        Assert.Contains("EAX=0x00100F82", report.Leaf1Registers, StringComparison.Ordinal);
        Assert.Contains("EBX=0x01020304", report.Leaf7Subleaf0Registers, StringComparison.Ordinal);
        Assert.Contains("ECX=0x31415926", report.ExtendedLeaf80000001Registers, StringComparison.Ordinal);
        Assert.Contains((0u, 0u), calls);
        Assert.Contains((1u, 0u), calls);
        Assert.Contains((7u, 0u), calls);
        Assert.Contains((0x80000000u, 0u), calls);
        Assert.Contains((0x80000001u, 0u), calls);
        Assert.Contains((0x80000002u, 0u), calls);
        Assert.Contains((0x80000003u, 0u), calls);
        Assert.Contains((0x80000004u, 0u), calls);
    }

    [Fact]
    public void AZeroMaximumLeafDoesNotCauseFeatureLeavesToBeRead()
    {
        var calls = new List<uint>();
        var report = HostCpuInventory.Read(Architecture.X86, cpuidSupported: true, (leaf, _) =>
        {
            calls.Add(leaf);
            return leaf == 0
                ? new CpuidRegisters(0, 0, 0, 0)
                : leaf == 0x80000000
                    ? new CpuidRegisters(0x80000000, 0, 0, 0)
                    : throw new InvalidOperationException($"Unexpected leaf 0x{leaf:X8}");
        });

        Assert.True(report.Available);
        Assert.Null(report.Leaf1Registers);
        Assert.Null(report.Leaf7Subleaf0Registers);
        Assert.Null(report.ExtendedLeaf80000001Registers);
        Assert.Null(report.Brand);
        Assert.DoesNotContain(1u, calls);
        Assert.DoesNotContain(7u, calls);
        Assert.DoesNotContain(0x80000001u, calls);
        Assert.Equal(2, calls.Count);
    }

    [Fact]
    public void NonX86OrUnavailableCpuidProducesNoFabricatedRegisterValues()
    {
        var calls = 0;
        var nonX86 = HostCpuInventory.Read(Architecture.Arm64, cpuidSupported: true, (_, _) =>
        {
            calls++;
            throw new InvalidOperationException("A non-x86 host must not be queried");
        });
        var unavailable = HostCpuInventory.Read(Architecture.X64, cpuidSupported: false, (_, _) =>
        {
            calls++;
            throw new InvalidOperationException("An unavailable CPUID surface must not be queried");
        });

        Assert.False(nonX86.Available);
        Assert.False(unavailable.Available);
        Assert.Null(nonX86.MaximumBasicLeaf);
        Assert.Null(unavailable.MaximumExtendedLeaf);
        Assert.Equal(0, calls);
    }

    private static CpuidRegisters BrandLeaf(uint leaf)
    {
        var brand = Encoding.ASCII.GetBytes("Synthetic test CPU".PadRight(48));
        var offset = checked((int)(leaf - 0x80000002u) * 16);
        return new CpuidRegisters(
            BinaryPrimitives.ReadUInt32LittleEndian(brand.AsSpan(offset, 4)),
            BinaryPrimitives.ReadUInt32LittleEndian(brand.AsSpan(offset + 4, 4)),
            BinaryPrimitives.ReadUInt32LittleEndian(brand.AsSpan(offset + 8, 4)),
            BinaryPrimitives.ReadUInt32LittleEndian(brand.AsSpan(offset + 12, 4)));
    }

    private static uint Pack4(string value)
    {
        Assert.Equal(4, value.Length);
        return (uint)value[0]
               | ((uint)value[1] << 8)
               | ((uint)value[2] << 16)
               | ((uint)value[3] << 24);
    }
}
