using System.Buffers.Binary;
using System.Text;
using Pc5.Core.Storage;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The read-only ISO 9660 / El Torito walk, tested against synthetic images built here byte by byte.
///
/// Nothing in this file downloads, mounts, boots or reads anything proprietary: every fixture is a
/// <see cref="MemoryStream"/> or a temporary file whose bytes the test wrote. That is the point. The
/// structures being checked are arithmetic — an identifier at a fixed offset, a checksum that has to make
/// 16-bit words cancel, a load address that has to fit inside the file — so a fixture can be authoritative
/// about them, and a real PS5 image is not needed to prove that the reader can tell a valid layout from a
/// corrupted one. What no fixture here can prove is recorded in the reader's own sentence: a verified El
/// Torito entry is a structure, not a bootloader, not a kernel, and not PS5 anything.
///
/// The layout the fixtures use, in sectors: 0-15 system area, 16 primary volume descriptor, 17 El Torito
/// boot record, 18 set terminator, 19 boot catalog, 20 onward the boot image.
/// </summary>
public sealed class Iso9660ElToritoTests : IDisposable
{
    private const int Sector = 2048;
    private const int PvdLba = 16;
    private const int BrvdLba = 17;
    private const int TerminatorLba = 18;
    private const int CatalogLba = 19;
    private const int ImageLba = 20;

    private readonly string directory = Path.Combine(Path.GetTempPath(), "pc5-iso-" + Guid.NewGuid().ToString("N"));

    private sealed record Options(
        int TotalSectors = 40,
        // long, not int: the fixture that hands the walk an LBA past the end of the file passes 9999, and a
        // narrower field type is what the hosted compile caught here that no local check could (CS1503).
        long CatalogLbaField = CatalogLba,
        int ImageLbaField = ImageLba,
        ushort SectorCount = 4,
        byte MediaType = 0,
        bool BootRecord = true,
        bool Catalog = true,
        bool ValidChecksum = true,
        byte ValidationId = 1,
        bool EntrySignature = true,
        byte InitialBootable = 0x88,
        int DeclaredSectors = -1,
        int ExtraDescriptorLba = -1,
        bool TerminateSet = true,
        bool PvdFirst = true,
        bool BigEndianAgrees = true,
        Action<byte[]>? Corrupt = null);

    private static byte[] Build(Options o)
    {
        var image = new byte[o.TotalSectors * Sector]; // int arithmetic: 40 sectors is 81,920 bytes
        var declared = (uint)(o.DeclaredSectors < 0 ? o.TotalSectors : o.DeclaredSectors);

        void Descriptor(long lba, byte type)
        {
            if (lba * Sector + Sector > image.Length)
            {
                return;
            }
            var at = (int)(lba * Sector);
            image[at] = type;
            Encoding.ASCII.GetBytes("CD001").CopyTo(image, at + 1);
            image[at + 6] = 1;
        }

        Descriptor(PvdLba, o.PvdFirst ? (byte)1 : (byte)2);
        BinaryPrimitives.WriteUInt32LittleEndian(image.AsSpan(PvdLba * Sector + 80, 4), declared);
        BinaryPrimitives.WriteUInt32BigEndian(
            image.AsSpan(PvdLba * Sector + 84, 4), o.BigEndianAgrees ? declared : declared + 1);

        if (o.BootRecord)
        {
            Descriptor(BrvdLba, 0);
            Encoding.ASCII.GetBytes("EL TORITO SPECIFICATION").CopyTo(image, (BrvdLba * Sector) + 7);
            BinaryPrimitives.WriteUInt32LittleEndian(
                image.AsSpan(BrvdLba * Sector + Iso9660ElToritoProbe.BootCatalogLbaOffset, 4),
                (uint)o.CatalogLbaField);
        }
        if (o.TerminateSet)
        {
            // A terminator is a descriptor: it carries the standard identifier and version alongside its type
            // byte, and a fixture that wrote only the byte would make the reader look wrong.
            Descriptor(TerminatorLba, Iso9660ElToritoProbe.TerminatorType);
        }
        if (o.ExtraDescriptorLba >= 0)
        {
            Descriptor(o.ExtraDescriptorLba, 1);
        }

        if (o.Catalog)
        {
            var c = o.CatalogLbaField * Sector;   // long multiplication, narrowed once, below, where it is bounded
            if (c + Sector <= image.Length)
            {
                var ci = (int)c;
                image[ci] = o.ValidationId;
                long sum = 0;
                for (var i = 0; i < 30; i += 2)
                {
                    sum += BinaryPrimitives.ReadUInt16LittleEndian(image.AsSpan(ci + i, 2));
                }
                var key = (ushort)((0x10000 - (sum & 0xFFFF)) & 0xFFFF);
                if (!o.ValidChecksum)
                {
                    key ^= 0xFF;
                }
                BinaryPrimitives.WriteUInt16LittleEndian(image.AsSpan(ci + 30, 2), key);

                var e = ci + 32;
                image[e] = o.InitialBootable;
                image[e + 1] = o.MediaType;
                BinaryPrimitives.WriteUInt16LittleEndian(image.AsSpan(e + 2, 2), 0x07C0);
                BinaryPrimitives.WriteUInt16LittleEndian(image.AsSpan(e + 6, 2), o.SectorCount);
                BinaryPrimitives.WriteUInt32LittleEndian(image.AsSpan(e + 12, 4), (uint)o.ImageLbaField);
                if (o.EntrySignature)
                {
                    image[e + 28] = 0xAA;
                    image[e + 29] = 0x55;
                    image[e + 30] = 0x55;
                    image[e + 31] = 0xAA;
                }
            }
        }

        var from = (long)o.ImageLbaField * Sector;
        var span = Math.Max((long)o.SectorCount * 512, 512);
        var until = Math.Min((long)image.Length, from + span);
        for (var i = from; i < until; i++)
        {
            image[(int)i] = 0xCD;
        }

        o.Corrupt?.Invoke(image);
        return image;
    }

    private static IsoBootStructureReport Walk(Options o)
    {
        var image = Build(o);
        return Iso9660ElToritoProbe.Probe(new MemoryStream(image), image.LongLength);
    }

    private string WriteTemp(byte[] bytes, string name)
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, name);
        File.WriteAllBytes(path, bytes);
        return path;
    }

    [Fact]
    public void AWellFormedImageYieldsTheInitialEntryAndNothingBeyondIt()
    {
        var report = Walk(new Options());

        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.True(report.StructureVerified);
        Assert.Equal(3, report.DescriptorsRead);
        Assert.Equal((long)CatalogLba, report.BootCatalogLba!.Value);
        Assert.Equal(1, report.EntriesSeen);
        Assert.True(report.DeclaredSizeAgrees);

        var entry = report.InitialEntry;
        Assert.NotNull(entry);
        Assert.True(entry!.Bootable);
        Assert.Equal((byte)0, entry.MediaType);
        Assert.Equal("no emulation", entry.MediaTypeName);
        Assert.Equal((ushort)0x07C0, entry.LoadSegment);
        Assert.Equal((ushort)4, entry.SectorCount);
        Assert.Equal((long)ImageLba, entry.BootImageLba);
        Assert.Equal(2048L, entry.ImageBytes);
        Assert.Equal((long)(ImageLba * Sector), entry.ImageOffset);
        Assert.False(entry.SectorCountIsImplicit);
    }

    [Fact]
    public void TheReportSentenceNamesItsLimitInTheSameBreathAsItsFinding()
    {
        var text = Walk(new Options()).ToText();
        Assert.Contains("structure verified", text, StringComparison.Ordinal);
        Assert.Contains("does not say", text, StringComparison.Ordinal);
        Assert.Contains("PS5", text, StringComparison.Ordinal);
        Assert.Contains("bootloader", text, StringComparison.Ordinal);
        Assert.DoesNotContain("bootable on", text, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("installation ready", text, StringComparison.OrdinalIgnoreCase);
    }

    [Theory]
    // The expectations are literals on purpose — an assertion computed the same way as the code under test proves
    // nothing — which is exactly why they have to be *checked* literals. This head's first hosted run found
    // `4294967295 × 2048` typed as 8796092874752, a digit transposition that no amount of brace counting or
    // control-flow porting can see; the correct product is 8796093020160, and
    // `Iso9660ElToritoGateTests.test_the_lba_products_in_the_fixture_are_multiplications_and_not_typing`
    // recomputes each pair here from then on.
    [InlineData(0L, 0L)]
    [InlineData(16L, 32768L)]
    [InlineData(20L, 40960L)]
    [InlineData(4294967295L, 8796093020160L)]
    public void LbaToOffsetIsSectorSizeMultiplicationAndNothingElse(long lba, long expected)
    {
        Assert.True(Iso9660ElToritoProbe.TryByteOffset(lba, Sector, out var offset, out var error));
        Assert.Null(error);
        Assert.Equal(expected, offset);
    }

    [Theory]
    [InlineData(long.MaxValue)]
    [InlineData(long.MaxValue - 1)]
    [InlineData(-1L)]
    public void AnOffsetThatWouldWrapIsRefusedRatherThanComputed(long lba)
    {
        Assert.False(Iso9660ElToritoProbe.TryByteOffset(lba, Sector, out var offset, out var error));
        Assert.Equal(0L, offset);
        Assert.False(string.IsNullOrWhiteSpace(error));
    }

    [Fact]
    public void ASectorSizeOfZeroIsARefusalAndNotADivisionByNothing()
    {
        Assert.False(Iso9660ElToritoProbe.TryByteOffset(1, 0, out _, out var error));
        Assert.Contains("sector size", error, StringComparison.Ordinal);
    }

    [Fact]
    public void AFileWhoseFirstDescriptorLacksTheIdentifierIsNotAnIsoImage()
    {
        var report = Walk(new Options(Corrupt: image => image[(PvdLba * Sector) + 1] = (byte)'X'));
        Assert.Equal(BootStructureStatus.NotIso9660Image, report.Status);
    }

    [Fact]
    public void ADescriptorSetThatDoesNotBeginWithThePrimaryVolumeDescriptorIsRefused()
    {
        Assert.Equal(BootStructureStatus.InvalidVolumeDescriptor, Walk(new Options(PvdFirst: false)).Status);
    }

    [Fact]
    public void ADescriptorFollowingTheTerminatorIsRefused()
    {
        // The walk looks at the one sector that follows the set, which is where the format puts the next
        // descriptor; the catalog is therefore placed two sectors later in this fixture.
        var report = Walk(new Options(ExtraDescriptorLba: 19, CatalogLbaField: 21, ImageLbaField: 24));
        Assert.Equal(BootStructureStatus.InvalidVolumeDescriptor, report.Status);
        Assert.Contains("follows the terminator", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void AnUnterminatedDescriptorSetEndsAtTheCapInsteadOfAtATimeout()
    {
        var report = Walk(new Options(
            TotalSectors: 200,
            TerminateSet: false,
            Corrupt: image =>
            {
                // Every sector from the terminator's slot onward claims to be another descriptor.
                for (var lba = TerminatorLba; lba < TerminatorLba + 120; lba++)
                {
                    image[lba * Sector] = 2;
                    Encoding.ASCII.GetBytes("CD001").CopyTo(image, (lba * Sector) + 1);
                    image[(lba * Sector) + 6] = 1;
                }
            }));

        Assert.Equal(BootStructureStatus.TruncatedImage, report.Status);
        Assert.Equal(Iso9660ElToritoProbe.MaxStructures, report.DescriptorsRead);
    }

    [Fact]
    public void ADescriptorThatContradictsItsOwnEndiannessIsRefused()
    {
        Assert.Equal(BootStructureStatus.InvalidVolumeDescriptor, Walk(new Options(BigEndianAgrees: false)).Status);
    }

    [Fact]
    public void AnImageWithoutABootRecordSaysSoRatherThanGuessingACatalog()
    {
        var report = Walk(new Options(BootRecord: false));
        Assert.Equal(BootStructureStatus.BootRecordAbsent, report.Status);
        Assert.Null(report.BootCatalogLba);
    }

    [Fact]
    public void ATypeZeroDescriptorThatIsNotElToritoIsNotTreatedAsOne()
    {
        var report = Walk(new Options(Corrupt: image => image[(BrvdLba * Sector) + 7] = (byte)'N'));
        Assert.Equal(BootStructureStatus.InvalidBootRecord, report.Status);
        Assert.Contains("boot system", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ACatalogPointedIntoTheSystemAreaIsRefused()
    {
        Assert.Equal(BootStructureStatus.InvalidBootRecord, Walk(new Options(CatalogLbaField: 0)).Status);
    }

    [Theory]
    [InlineData(9999L)]
    [InlineData(40L)]
    public void ACatalogOutsideTheSuppliedBytesIsAbsentRatherThanRead(long catalogLba)
    {
        var report = Walk(new Options(CatalogLbaField: catalogLba));
        Assert.Equal(BootStructureStatus.CatalogAbsent, report.Status);
        Assert.True(report.SuppliedBytes > 0);
    }

    [Fact]
    public void AHugeCatalogAddressIsAbsentAndNotWrapped()
    {
        var report = Walk(new Options(Corrupt: image =>
            BinaryPrimitives.WriteUInt32LittleEndian(
                image.AsSpan((BrvdLba * Sector) + Iso9660ElToritoProbe.BootCatalogLbaOffset, 4), uint.MaxValue)));

        Assert.Equal(BootStructureStatus.CatalogAbsent, report.Status);
    }

    [Fact]
    public void AnAllZeroCatalogFailsTheValidationEntry()
    {
        Assert.Equal(BootStructureStatus.InvalidValidationEntry, Walk(new Options(Catalog: false)).Status);
    }

    [Theory]
    [InlineData((byte)0)]
    [InlineData((byte)0x90)]
    [InlineData((byte)0x02)]
    public void AValidationEntryThatDoesNotOpenWithOneIsRefused(byte id)
    {
        Assert.Equal(BootStructureStatus.InvalidValidationEntry, Walk(new Options(ValidationId: id)).Status);
    }

    [Fact]
    public void AChecksumThatDoesNotCancelTheWordsIsRefused()
    {
        Assert.Equal(BootStructureStatus.InvalidValidationEntry, Walk(new Options(ValidChecksum: false)).Status);
    }

    [Fact]
    public void AnExtensionByteTheReaderDoesNotImplementIsRefusedRatherThanIgnored()
    {
        var report = Walk(new Options(Corrupt: image => image[(CatalogLba * Sector) + 1] = 1));
        Assert.Equal(BootStructureStatus.InvalidCatalog, report.Status);
        Assert.Contains("extension byte", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void AValidationEntryWithNoBootEntryBehindItIsNotACatalog()
    {
        var report = Walk(new Options(Corrupt: image =>
        {
            for (var i = 32; i < 64; i++)
            {
                image[(CatalogLba * Sector) + i] = 0;
            }
        }));
        Assert.Equal(BootStructureStatus.InvalidCatalog, report.Status);
    }

    [Theory]
    [InlineData((byte)0x77)]
    [InlineData((byte)0x01)]
    [InlineData((byte)0xFF)]
    public void AnInitialEntryThatDoesNotSayWhetherItIsBootableIsRefused(byte bootable)
    {
        Assert.Equal(BootStructureStatus.InvalidBootEntry, Walk(new Options(InitialBootable: bootable)).Status);
    }

    [Theory]
    [InlineData((byte)0)]
    [InlineData((byte)1)]
    [InlineData((byte)2)]
    [InlineData((byte)3)]
    public void TheFourMediaTypesTheFormatDefinesAreAllInterpreted(byte mediaType)
    {
        var report = Walk(new Options(MediaType: mediaType));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(mediaType, report.InitialEntry!.MediaType);
    }

    [Theory]
    [InlineData((byte)4)]
    [InlineData((byte)7)]
    [InlineData((byte)255)]
    public void AnyOtherMediaTypeIsUnsupportedRatherThanNoEmulation(byte mediaType)
    {
        var report = Walk(new Options(MediaType: mediaType));
        Assert.Equal(BootStructureStatus.UnsupportedMediaType, report.Status);
        Assert.Contains(mediaType.ToString(), report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void AnEntryWithoutTheRequiredSignatureBytesIsRefused()
    {
        var report = Walk(new Options(EntrySignature: false));
        Assert.Equal(BootStructureStatus.InvalidBootEntry, report.Status);
        Assert.Contains("signature", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ADeclaredBootImageThatOverrunsTheFileIsOutOfBounds()
    {
        var report = Walk(new Options(SectorCount: 4000));
        Assert.Equal(BootStructureStatus.BootImageOutOfBounds, report.Status);
        Assert.Contains("ends at", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ALoadAddressPastTheFileIsOutOfBoundsRatherThanANegativeRead()
    {
        Assert.Equal(
            BootStructureStatus.BootImageOutOfBounds,
            Walk(new Options(ImageLbaField: 100000)).Status);
    }

    [Fact]
    public void AMaximumLoadAddressIsOutOfBoundsAndNotWrappedAround()
    {
        var report = Walk(new Options(Corrupt: image =>
            BinaryPrimitives.WriteUInt32LittleEndian(
                image.AsSpan((CatalogLba * Sector) + 32 + 12, 4), uint.MaxValue)));
        Assert.Equal(BootStructureStatus.BootImageOutOfBounds, report.Status);
    }

    [Fact]
    public void AZeroSectorCountWithoutEmulationMeansOnePseudoBlock()
    {
        var report = Walk(new Options(SectorCount: 0));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.True(report.InitialEntry!.SectorCountIsImplicit);
        Assert.Equal(512L, report.InitialEntry!.ImageBytes);
    }

    [Fact]
    public void AZeroSectorCountOnADiskMeansTheRestOfTheVolume()
    {
        var report = Walk(new Options(SectorCount: 0, MediaType: 3));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(report.SuppliedBytes - (ImageLba * Sector), report.InitialEntry!.ImageBytes);
        Assert.True(report.InitialEntry!.ImageBytes > 0);
    }

    [Fact]
    public void AnImageSmallerThanItDeclaresIsRecordedAndNotAssumedWhole()
    {
        var report = Walk(new Options(DeclaredSectors: 999));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(999L, report.VolumeSectors!.Value);
        Assert.False(report.DeclaredSizeAgrees);
    }

    [Theory]
    [InlineData(1)]
    [InlineData(PvdLba * Sector)]
    [InlineData((PvdLba * Sector) + 1)]
    [InlineData((BrvdLba * Sector) + 1)]
    [InlineData((CatalogLba * Sector) + 31)]
    [InlineData((CatalogLba * Sector) + 63)]
    public void EveryTruncationIsACutShortAndNeverAPartialVerdict(int keep)
    {
        var image = Build(new Options());
        var trimmed = new byte[keep];
        Array.Copy(image, trimmed, keep);

        var report = Iso9660ElToritoProbe.Probe(new MemoryStream(trimmed), trimmed.LongLength);
        Assert.NotEqual(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal((long)keep, report.SuppliedBytes);
    }

    [Fact]
    public void EveryByteOfTheValidationEntryCarriesWeightAgainstAFalseVerdict()
    {
        // A mutation sweep over the 32-byte entry: the identifier byte, the extension and the two checksum
        // bytes are all load-bearing, so no single-byte change may leave the walk reporting a verified
        // structure. This is the cheapest way to show the validation is not decoration.
        var untouched = Build(new Options());
        var surviving = new List<int>();
        for (var i = 0; i < 32; i++)
        {
            var image = (byte[])untouched.Clone();
            image[(CatalogLba * Sector) + i] ^= 0x01;
            var report = Iso9660ElToritoProbe.Probe(new MemoryStream(image), image.LongLength);
            if (report.Status == BootStructureStatus.VerifiedStructure)
            {
                surviving.Add(i);
            }
        }
        Assert.Empty(surviving);
    }

    [Fact]
    public void TheFileAndStreamEntryPointsAgreeOnTheSameBytes()
    {
        var image = Build(new Options());
        var path = WriteTemp(image, "same-bytes.iso");

        var fromFile = Iso9660ElToritoProbe.Probe(path);
        var fromStream = Iso9660ElToritoProbe.Probe(new MemoryStream(image), image.LongLength);

        Assert.Equal(fromStream.Status, fromFile.Status);
        Assert.Equal(fromStream.InitialEntry, fromFile.InitialEntry);
        Assert.Equal(image.LongLength, fromFile.SuppliedBytes);
        Assert.Equal(path, fromFile.Path);
    }

    [Fact]
    public void TheWalkWritesNothingToTheImageItReads()
    {
        var image = Build(new Options());
        var path = WriteTemp(image, "read-only.iso");
        var before = File.ReadAllBytes(path);

        _ = Iso9660ElToritoProbe.Probe(path);

        Assert.Equal(before, File.ReadAllBytes(path));
    }

    [Fact]
    public void AbsentInputsAreNamedAndNotWalked()
    {
        Assert.Equal(BootStructureStatus.NotConfigured, Iso9660ElToritoProbe.Probe((string?)null).Status);
        Assert.Equal(BootStructureStatus.NotConfigured, Iso9660ElToritoProbe.Probe("   ").Status);
        Assert.Equal(
            BootStructureStatus.ImageAbsent,
            Iso9660ElToritoProbe.Probe(Path.Combine(directory, "deleted.iso")).Status);
    }

    [Fact]
    public void AnIntakeThatDidNotVerifyNeverReachesTheStructureWalk()
    {
        var image = Build(new Options());
        // A perfectly good ISO, refused by the intake because its identity names PS5 system software: the
        // refusal has to outrank the structure, or the walk becomes a way to read what was refused.
        var payload = WriteTemp(image, "ps5-system-software.iso");
        var descriptor = Path.Combine(directory, "refused.pc5-intake");
        File.WriteAllText(descriptor, string.Join('\n',
            SystemImageDescriptor.SchemaLine,
            "identity ps5-system-software",
            "payload " + payload,
            "sha256 " + new string('0', 64),
            "bytes " + image.LongLength,
            string.Empty));

        var intake = SystemImageIntake.Evaluate(descriptor);
        Assert.Equal(SystemImageStatus.RefusedSource, intake.Status);

        var report = Iso9660ElToritoProbe.FromVerifiedIntake(intake);
        Assert.Equal(BootStructureStatus.IntakeNotVerified, report.Status);
        Assert.Null(report.BeforeSha256);
        Assert.Null(report.InitialEntry);
    }

    [Fact]
    public void APointerOnlyCandidateIsNotWalkedEither()
    {
        var pointer = Encoding.ASCII.GetBytes(
            "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb\nsize 1423697408\n");
        var payload = WriteTemp(pointer, "PLACEHOLDER.iso");
        var descriptor = Path.Combine(directory, "pointer.pc5-intake");
        File.WriteAllText(descriptor, string.Join('\n',
            SystemImageDescriptor.SchemaLine,
            "identity placeholder",
            "payload " + payload,
            "sha256 " + Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(pointer)).ToLowerInvariant(),
            "bytes " + pointer.Length,
            string.Empty));

        var intake = SystemImageIntake.Evaluate(descriptor);
        Assert.Equal(SystemImageStatus.PointerOnly, intake.Status);
        Assert.Equal(
            BootStructureStatus.IntakeNotVerified,
            Iso9660ElToritoProbe.FromVerifiedIntake(intake).Status);
    }

    [Fact]
    public void AVerifiedIntakeCarriesItsDigestsThroughTheWalk()
    {
        var image = Build(new Options());
        var payload = WriteTemp(image, "verified.iso");
        var sha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(image)).ToLowerInvariant();
        var descriptor = Path.Combine(directory, "verified.pc5-intake");
        File.WriteAllText(descriptor, string.Join('\n',
            SystemImageDescriptor.SchemaLine,
            "identity synthetic-iso",
            "payload " + payload,
            "sha256 " + sha,
            "bytes " + image.LongLength,
            string.Empty));

        var report = Iso9660ElToritoProbe.FromVerifiedIntake(SystemImageIntake.Evaluate(descriptor));

        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(sha, report.BeforeSha256);
        Assert.Equal(sha, report.AfterSha256);
    }

    [Fact]
    public void ADigestThatDisagreesAfterTheWalkDestroysTheVerdict()
    {
        var walked = Iso9660ElToritoProbe.Probe(new MemoryStream(Build(new Options())), 40 * Sector);
        Assert.Equal(BootStructureStatus.VerifiedStructure, walked.Status);

        var stable = Iso9660ElToritoProbe.AttachIntakeDigests(walked, "x.iso", new string('a', 64), new string('a', 64), 81920);
        Assert.Equal(BootStructureStatus.VerifiedStructure, stable.Status);

        var moved = Iso9660ElToritoProbe.AttachIntakeDigests(walked, "x.iso", new string('a', 64), new string('b', 64), 81921);
        Assert.Equal(BootStructureStatus.ImageChangedDuringRead, moved.Status);
        Assert.Contains("81921", moved.Detail, StringComparison.Ordinal);
    }

    public void Dispose()
    {
        try
        {
            if (Directory.Exists(directory))
            {
                Directory.Delete(directory, true);
            }
        }
        catch (IOException)
        {
            // A temp directory that will not go away is a leak on a test host, not a product defect.
        }
    }
}
