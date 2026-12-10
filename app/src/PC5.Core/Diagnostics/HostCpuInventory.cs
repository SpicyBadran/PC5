using System.Buffers.Binary;
using System.Runtime.InteropServices;
using System.Runtime.Intrinsics;
using System.Runtime.Intrinsics.X86;
using System.Text;

namespace Pc5.Core.Diagnostics;

/// <summary>
/// Reads a bounded inventory of the host process's own CPUID registers. This is a host
/// observation only: it does not configure, emulate, or certify a guest CPU.
/// </summary>
public static class HostCpuInventory
{
    /// <summary>The explicit limit on what this measurement can establish.</summary>
    public const string Ceiling =
        "host CPUID registers only; the generic QEMU profile is selected separately, and this inventory neither "
        + "observes its guest CPUID nor establishes genuine PS5 CPU compatibility";

    /// <summary>
    /// Read only leaves whose maximum is advertised by the immediately preceding root leaf.
    /// On non-x86 processes the result is unavailable rather than a set of fabricated zeroes.
    /// </summary>
    public static HostCpuInventoryReport Read()
    {
        var architecture = RuntimeInformation.ProcessArchitecture;
        if (architecture is not (Architecture.X86 or Architecture.X64))
        {
            return Unavailable(architecture.ToString(), "the process architecture is not x86/x64");
        }

        if (!X86Base.IsSupported)
        {
            return Unavailable(architecture.ToString(), "the runtime does not expose the CPUID instruction to this process");
        }

        return Read(architecture, cpuidSupported: true, static (leaf, subleaf) =>
        {
            var registers = X86Base.CpuId(unchecked((int)leaf), unchecked((int)subleaf));
            return new CpuidRegisters(
                unchecked((uint)Vector128.GetElement<int>(registers, 0)),
                unchecked((uint)Vector128.GetElement<int>(registers, 1)),
                unchecked((uint)Vector128.GetElement<int>(registers, 2)),
                unchecked((uint)Vector128.GetElement<int>(registers, 3)));
        });
    }

    internal static HostCpuInventoryReport Read(
        Architecture architecture,
        bool cpuidSupported,
        Func<uint, uint, CpuidRegisters> cpuid)
    {
        ArgumentNullException.ThrowIfNull(cpuid);
        if (architecture is not (Architecture.X86 or Architecture.X64))
        {
            return Unavailable(architecture.ToString(), "the process architecture is not x86/x64");
        }

        if (!cpuidSupported)
        {
            return Unavailable(architecture.ToString(), "the runtime does not expose the CPUID instruction to this process");
        }

        var basicRoot = cpuid(0, 0);
        var maximumBasicLeaf = basicRoot.Eax;
        var vendorId = DecodeVendor(basicRoot);
        CpuidRegisters? leaf1 = maximumBasicLeaf >= 1 ? cpuid(1, 0) : null;
        CpuidRegisters? leaf7 = maximumBasicLeaf >= 7 ? cpuid(7, 0) : null;

        var extendedRoot = cpuid(0x80000000, 0);
        var maximumExtendedLeaf = extendedRoot.Eax >= 0x80000000 ? extendedRoot.Eax : 0;
        CpuidRegisters? extendedLeaf1 = maximumExtendedLeaf >= 0x80000001 ? cpuid(0x80000001, 0) : null;
        var brand = maximumExtendedLeaf >= 0x80000004
            ? DecodeBrand(cpuid)
            : null;

        var evidence = new StringBuilder()
            .Append("process-architecture=").Append(architecture)
            .Append("; CPUID=available")
            .Append("; vendor-id=").Append(Quote(vendorId))
            .Append("; brand=").Append(brand is null ? "not-reported" : Quote(brand))
            .Append("; max-basic-leaf=").Append(Hex(maximumBasicLeaf))
            .Append("; leaf1=").Append(Format(leaf1))
            .Append("; leaf7.0=").Append(Format(leaf7))
            .Append("; max-extended-leaf=").Append(Hex(maximumExtendedLeaf))
            .Append("; leaf80000001=").Append(Format(extendedLeaf1))
            .Append("; limit=host-only-not-a-guest-or-compatibility-result")
            .ToString();

        return new HostCpuInventoryReport
        {
            Available = true,
            Architecture = architecture.ToString(),
            VendorId = vendorId,
            Brand = brand,
            MaximumBasicLeaf = maximumBasicLeaf,
            MaximumExtendedLeaf = maximumExtendedLeaf,
            Leaf1Registers = leaf1 is { } basicFeatures ? Format(basicFeatures) : null,
            Leaf7Subleaf0Registers = leaf7 is { } structuredFeatures ? Format(structuredFeatures) : null,
            ExtendedLeaf80000001Registers = extendedLeaf1 is { } extendedFeatures ? Format(extendedFeatures) : null,
            EvidenceLine = evidence,
            Ceiling = Ceiling,
        };
    }

    private static HostCpuInventoryReport Unavailable(string architecture, string reason) => new()
    {
        Available = false,
        Architecture = architecture,
        VendorId = null,
        Brand = null,
        MaximumBasicLeaf = null,
        MaximumExtendedLeaf = null,
        Leaf1Registers = null,
        Leaf7Subleaf0Registers = null,
        ExtendedLeaf80000001Registers = null,
        EvidenceLine = $"process-architecture={architecture}; CPUID inventory unavailable: {reason}",
        Ceiling = Ceiling,
    };

    private static string DecodeVendor(CpuidRegisters registers)
    {
        Span<byte> bytes = stackalloc byte[12];
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(0, 4), registers.Ebx);
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(4, 4), registers.Edx);
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(8, 4), registers.Ecx);
        return SanitizeAscii(bytes);
    }

    private static string? DecodeBrand(Func<uint, uint, CpuidRegisters> cpuid)
    {
        Span<byte> bytes = stackalloc byte[48];
        for (var leafOffset = 0; leafOffset < 3; leafOffset++)
        {
            var registers = cpuid(0x80000002u + (uint)leafOffset, 0);
            var offset = leafOffset * 16;
            BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(offset, 4), registers.Eax);
            BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(offset + 4, 4), registers.Ebx);
            BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(offset + 8, 4), registers.Ecx);
            BinaryPrimitives.WriteUInt32LittleEndian(bytes.Slice(offset + 12, 4), registers.Edx);
        }

        var brand = SanitizeAscii(bytes).Trim();
        return brand.Length == 0 ? null : brand;
    }

    private static string SanitizeAscii(ReadOnlySpan<byte> bytes)
    {
        var chars = new char[bytes.Length];
        for (var index = 0; index < bytes.Length; index++)
        {
            var value = bytes[index];
            chars[index] = value is >= 0x20 and <= 0x7e ? (char)value : ' ';
        }

        return new string(chars);
    }

    private static string Quote(string value) =>
        '"' + value.Replace("\\", "\\\\", StringComparison.Ordinal)
            .Replace("\"", "\\\"", StringComparison.Ordinal) + '"';

    private static string? Format(CpuidRegisters? registers) =>
        registers is { } value ? Format(value) : "not-reported";

    private static string Format(CpuidRegisters registers) =>
        $"EAX={Hex(registers.Eax)},EBX={Hex(registers.Ebx)},ECX={Hex(registers.Ecx)},EDX={Hex(registers.Edx)}";

    private static string Hex(uint value) => $"0x{value:X8}";
}

internal readonly record struct CpuidRegisters(uint Eax, uint Ebx, uint Ecx, uint Edx);

/// <summary>A single host-only CPUID inventory, with an explicit compatibility ceiling.</summary>
public sealed record HostCpuInventoryReport
{
    public required bool Available { get; init; }
    public required string Architecture { get; init; }
    public required string? VendorId { get; init; }
    public required string? Brand { get; init; }
    public required uint? MaximumBasicLeaf { get; init; }
    public required uint? MaximumExtendedLeaf { get; init; }
    public required string? Leaf1Registers { get; init; }
    public required string? Leaf7Subleaf0Registers { get; init; }
    public required string? ExtendedLeaf80000001Registers { get; init; }
    public required string EvidenceLine { get; init; }
    public required string Ceiling { get; init; }
}
