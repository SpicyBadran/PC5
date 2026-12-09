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
///
/// Every byte position in this file is the format's, taken from the El Torito specification and cross-checked
/// against what <c>tools/mkiso.py</c> writes into the image CI boots under genuine OVMF — and against
/// <c>tools/iso_manifest.py</c>, the repository's other reader, which does not import the writer. It used to be
/// taken from the parser instead, and that is worth keeping in the record: a fixture written from the code it
/// tests cannot disagree with it, so the first version of this file put the validation checksum in the key field,
/// left the manufacturer string empty and wrote the load address at 12, and all its cases passed while the reader
/// was wrong about all three. Positions here are therefore expressed through the reader's named offsets where the
/// reader publishes them, and checked against real image bytes by a gate in
/// <c>tests/test_pc5_app_structure.py</c>, so that neither file can be quietly re-derived from the other.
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
        byte SectionHeader = 0,
        byte ValidationId = 1,
        byte PlatformId = 0,
        bool Manufacturer = true,
        byte InitialBootable = 0x88,
        int DeclaredSectors = -1,
        int ExtraDescriptorLba = -1,
        bool TerminateSet = true,
        bool PvdFirst = true,
        bool BigEndianAgrees = true,
        Action<byte[]>? Corrupt = null);

    /// <summary>
    /// The checksum the format asks for: the 16 little-endian words of the validation entry have to sum to zero,
    /// so the word at 28 is whatever cancels the other fifteen. It lives in the fixture rather than being inlined
    /// because three tests need to change an entry and then make it valid again — a platform byte, a manufacturer
    /// string, a key byte — and a fixture that could only write *broken* images would prove nothing about which of
    /// those bytes the reader is actually entitled to refuse.
    /// </summary>
    private static void WriteValidationChecksum(byte[] image, int catalogAt, bool valid = true)
    {
        long sum = 0;
        for (var i = 0; i < 32; i += 2)
        {
            if (i == Iso9660ElToritoProbe.ValidationChecksumOffset)
            {
                continue;
            }
            sum += (uint)(image[catalogAt + i] | (image[catalogAt + i + 1] << 8));
        }
        var checksum = (ushort)((0x10000 - (sum & 0xFFFF)) & 0xFFFF);
        if (!valid)
        {
            checksum ^= 0xFF;
        }
        BinaryPrimitives.WriteUInt16LittleEndian(
            image.AsSpan(catalogAt + Iso9660ElToritoProbe.ValidationChecksumOffset, 2), checksum);
    }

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

                // The validation entry, field for field: identifier at 0, platform at 1, reserved at 2..3,
                // manufacturer ID at 4..27, the checksum word at 28..29 and the fixed key at 30..31. Every one of
                // these positions is the format's own and matches what tools/mkiso.py writes into the image CI
                // boots under genuine OVMF (whose manufacturer string is literally "PC5 Boot Catalog"); an
                // earlier draft of this fixture put the checksum at 30 and left 1..29 zero, because the reader
                // it was written beside asked for that. A fixture that agrees with its own reader proves nothing.
                image[ci] = o.ValidationId;
                image[ci + 1] = o.PlatformId;
                if (o.Manufacturer)
                {
                    Encoding.ASCII.GetBytes("PC5 Boot Catalog").CopyTo(image, ci + 4);
                }
                image[ci + Iso9660ElToritoProbe.ValidationKeyOffset] = Iso9660ElToritoProbe.ValidationKeyFirst;
                image[ci + Iso9660ElToritoProbe.ValidationKeyOffset + 1] = Iso9660ElToritoProbe.ValidationKeySecond;
                WriteValidationChecksum(image, ci, o.ValidChecksum);

                // The initial entry: boot indicator, media type, load segment, system type, sector count at 6 and
                // the load LBA at 8 — not at 12, which is the boot device address, and which is the mistake this
                // file was written around until the format was read again.
                var e = ci + 32;
                image[e] = o.InitialBootable;
                image[e + 1] = o.MediaType;
                BinaryPrimitives.WriteUInt16LittleEndian(image.AsSpan(e + 2, 2), 0x07C0);
                image[e + 4] = 0;
                BinaryPrimitives.WriteUInt16LittleEndian(
                    image.AsSpan(e + Iso9660ElToritoProbe.BootEntrySectorCountOffset, 2), o.SectorCount);
                BinaryPrimitives.WriteUInt32LittleEndian(
                    image.AsSpan(e + Iso9660ElToritoProbe.BootEntryLbaOffset, 4), (uint)o.ImageLbaField);
                if (o.SectionHeader != 0)
                {
                    // A header at the next slot, with the EFI platform byte and one entry behind it, which is the
                    // shape of every hybrid catalog: 0x90 says more sections follow, 0x91 says this is the last.
                    image[e + 32] = o.SectionHeader;
                    image[e + 33] = 0xEF;
                    BinaryPrimitives.WriteUInt16LittleEndian(image.AsSpan(e + 34, 2), 1);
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
        Assert.Equal(0, report.SectionsSeen);
        Assert.Equal(0, report.CatalogPlatformId!.Value);
        Assert.Equal("PC5 Boot Catalog", report.CatalogManufacturer);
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
        Assert.False(entry.CarriesSelectionCriteria);
        Assert.Equal((byte)0, entry.SelectionCriteriaType);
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
    public void AManufacturersIdIsReadOutAndNotRefusedAsGarbage()
    {
        // Bytes 4..27 of the validation entry are the manufacturer ID, and every real image fills them —
        // "PC5 Boot Catalog" here, "Microsoft Corporation" in a Windows installer. The first version of the
        // reader called that range "extension bytes I do not implement" and refused any non-zero one, which is a
        // refusal of the format rather than of a defect, and it is the same error as demanding zeros where the
        // checksum lives: both rules read information as padding.
        var withId = Walk(new Options());
        Assert.Equal(BootStructureStatus.VerifiedStructure, withId.Status);
        Assert.Equal("PC5 Boot Catalog", withId.CatalogManufacturer);

        var without = Walk(new Options(Manufacturer: false));
        Assert.Equal(BootStructureStatus.VerifiedStructure, without.Status);
        Assert.Null(without.CatalogManufacturer);
    }

    [Fact]
    public void ACatalogForAnotherPlatformIsReportedAsThatPlatformAndStillWalked()
    {
        // 0xEF is EFI, and it is what a hybrid image's UEFI section says. A reader that refused a non-x86
        // platform byte would refuse the half of a PC boot this project most wants to understand.
        var report = Walk(new Options(Corrupt: image =>
        {
            var at = (int)(CatalogLba * Sector);
            image[at + 1] = 0xEF;
            WriteValidationChecksum(image, at);
        }));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(0xEF, report.CatalogPlatformId!.Value);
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
    [InlineData((byte)0, "no emulation")]
    [InlineData((byte)1, "1.2 MB floppy")]
    [InlineData((byte)2, "1.44 MB floppy")]
    [InlineData((byte)3, "2.88 MB floppy")]
    [InlineData((byte)4, "hard disk")]
    public void TheFiveMediaTypesTheFormatDefinesAreAllNamedWhatTheFormatNamesThem(byte mediaType, string name)
    {
        // The table is 0 no emulation, 1 = 1.2 MB, 2 = 1.44 MB, 3 = 2.88 MB, 4 = hard disk. This reader had 2 as
        // 2.88 MB and 3 as hard disk, which is not a cosmetic slip: the same index decides what a sector count of
        // zero means (see the two cases below), so the whole-volume reading was being applied to a floppy image.
        var report = Walk(new Options(MediaType: mediaType));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(mediaType, report.InitialEntry!.MediaType);
        Assert.Equal(name, report.InitialEntry!.MediaTypeName);
    }

    [Theory]
    [InlineData((byte)5)]
    [InlineData((byte)7)]
    [InlineData((byte)255)]
    public void AnyOtherMediaTypeIsUnsupportedRatherThanNoEmulation(byte mediaType)
    {
        var report = Walk(new Options(MediaType: mediaType));
        Assert.Equal(BootStructureStatus.UnsupportedMediaType, report.Status);
        Assert.Contains(mediaType.ToString(), report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ABootEntryCarriesNoSignatureAndTheReaderMustNotInventOne()
    {
        // The 0x55 0xAA belongs to the validation entry's key and to nothing else. A boot entry's last four bytes
        // are a selection-criteria type, a vendor key and two reserved bytes, zero in every image read here — so
        // the tail this reader used to demand AA 55 55 AA in is the reason it refused the entries it should have
        // selected. Zeros there are the normal case, and they have to walk.
        var report = Walk(new Options());
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal((byte)0, report.InitialEntry!.SelectionCriteriaType);
        Assert.False(report.InitialEntry!.CarriesSelectionCriteria);
    }

    [Fact]
    public void AConditionalEntryIsCarriedIntoTheReportRatherThanSelectedInSilence()
    {
        var report = Walk(new Options(Corrupt: image =>
        {
            var at = (int)(CatalogLba * Sector) + 32;
            image[at + 28] = 0x01;
            image[at + 29] = 0x02;
        }));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.True(report.InitialEntry!.CarriesSelectionCriteria);
        Assert.Equal((byte)0x01, report.InitialEntry!.SelectionCriteriaType);
        Assert.Equal((byte)0x02, report.InitialEntry!.SelectionKey);
        Assert.Contains("selection criteria", report.InitialEntry!.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void TheLoadAddressIsAtEightAndNotInTheDeviceAddressThatFollowsIt()
    {
        // The whole reason BootEntryLbaOffset exists as a name. Bytes 12..15 of an entry are the boot device
        // address, and they are zero in this repository's own image; a reader that read the load address there
        // reported a boot image at byte 0, inside the system area, and still called the structure verified. The
        // corruption below is exactly that: a number at 12 that must not reach the report.
        var report = Walk(new Options(Corrupt: image =>
        {
            var at = (int)(CatalogLba * Sector) + 32;
            BinaryPrimitives.WriteUInt32LittleEndian(image.AsSpan(at + 12, 4), 0x00FF_F10Eu);
        }));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal((long)ImageLba, report.InitialEntry!.BootImageLba);
        Assert.DoesNotContain("16773390", report.InitialEntry!.ToText(), StringComparison.Ordinal);
    }

    [Theory]
    [InlineData((byte)0x90)]
    [InlineData((byte)0x91)]
    public void EitherSectionHeaderIndicatorIsAHeaderAndNotABrokenEntry(byte indicator)
    {
        // 0x90 says more sections follow and 0x91 says this is the last one. tools/mkiso.py writes 0x91 before its
        // UEFI entry — the image CI boots under genuine OVMF — so a reader that skipped only 0x90 refused the
        // final header of every hybrid catalog it was asked about.
        var report = Walk(new Options(SectionHeader: indicator));
        Assert.Equal(BootStructureStatus.VerifiedStructure, report.Status);
        Assert.Equal(1, report.SectionsSeen);   // a header is not an entry, but it is not a broken entry either
        Assert.Equal(1, report.EntriesSeen);
        Assert.Equal((long)ImageLba, report.InitialEntry!.BootImageLba);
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
        // Written first at entry byte 12, which is the boot device address: the case then proved that the reader
        // refused an overflow in a field it never reads, and went green for a campaign. Aimed at the load LBA it
        // names, `uint.MaxValue` reaches the offset helper, which has to refuse it rather than wrap it into a
        // small positive number and read the wrong sector.
        var report = Walk(new Options(Corrupt: image =>
            BinaryPrimitives.WriteUInt32LittleEndian(
                image.AsSpan((CatalogLba * Sector) + 32 + Iso9660ElToritoProbe.BootEntryLbaOffset, 4),
                uint.MaxValue)));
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
        var report = Walk(new Options(SectorCount: 0, MediaType: Iso9660ElToritoProbe.HardDiskMediaType));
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
        // A mutation sweep over the 32-byte entry. Every byte of it is load-bearing, and not only where the
        // format states a rule: the checksum at 28..29 cancels the other fifteen words, so changing the platform
        // byte or one letter of the manufacturer ID breaks the arithmetic even though neither field is constrained
        // on its own. That is the cheapest way to show the validation is not decoration — and, read the other
        // way, it is why a rule requiring bytes 1..29 to be zero contradicted the checksum rule it sat beside.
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
