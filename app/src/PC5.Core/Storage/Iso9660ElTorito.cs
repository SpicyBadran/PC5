using System.Buffers.Binary;
using System.Globalization;

namespace Pc5.Core.Storage;

/// <summary>
/// What a read-only walk over an ISO 9660 image can honestly say about the El Torito boot structures it found.
///
/// This is the structural half of `M27`: before PC5 can prepare, verify or roll back a boot image it has to be
/// able to locate one, and today the repository has no way to answer "is there a boot catalog in this file, and
/// what does it point at" without either trusting a name or reading the whole image into memory. Every status
/// below is the result of comparing bytes at fixed offsets against the length actually supplied — including the
/// length the image declares for itself, which is the difference between a file that parses and a file that is
/// whole.
///
/// What none of them says, and what the record will keep repeating until it is dull: a verified El Torito entry
/// is a *structure*. It is not a bootloader, not a kernel, not an operating system, not bootable on this or any
/// other machine, and not PS5 anything. This class never executes an image, never writes one, and never follows a
/// path that a descriptor invented — <see cref="Pc5.Core.Firmware.LfsPointer"/> and
/// <see cref="SystemImageIntake"/> stay the only routes by which a file is chosen at all.
/// </summary>
public enum BootStructureStatus
{
    /// <summary>No path was given, so there is nothing to walk and nothing to refuse.</summary>
    NotConfigured,

    /// <summary>The path named no file, or the file vanished while it was being measured.</summary>
    ImageAbsent,

    /// <summary>The sector at the volume descriptor set does not open with the standard identifier.</summary>
    NotIso9660Image,

    /// <summary>A descriptor in the set is malformed, out of order, or the set never terminates.</summary>
    InvalidVolumeDescriptor,

    /// <summary>The descriptor set holds no type-0 El Torito boot record volume descriptor.</summary>
    BootRecordAbsent,

    /// <summary>A type-0 descriptor is present but is not an El Torito boot record, or points at no catalog.</summary>
    InvalidBootRecord,

    /// <summary>The boot catalog is missing, unreadable, or lies outside the bytes supplied.</summary>
    CatalogAbsent,

    /// <summary>The catalog's validation entry is well-formed but the catalog around it is not supported.</summary>
    InvalidCatalog,

    /// <summary>The 32-byte validation entry fails its identifier byte or its 16-bit checksum rule.</summary>
    InvalidValidationEntry,

    /// <summary>The initial boot entry is not a boot entry: its flags or its signature bytes are wrong.</summary>
    InvalidBootEntry,

    /// <summary>The entry names a media type this reader will not interpret.</summary>
    UnsupportedMediaType,

    /// <summary>The entry's load address or its declared size reaches past the end of the supplied image.</summary>
    BootImageOutOfBounds,

    /// <summary>The image ends inside a structure this walk had begun to read.</summary>
    TruncatedImage,

    /// <summary>
    /// Asked through the intake, but the intake did not verify — so no bytes were opened. The refusal in
    /// <see cref="SystemImageStatus.RefusedSource"/> and every other unverified status outranks structure.
    /// </summary>
    IntakeNotVerified,

    /// <summary>The candidate hashed differently after the walk than before it: the file is not stable.</summary>
    ImageChangedDuringRead,

    /// <summary>The descriptors, the catalog, the validation entry and the initial boot entry all agree.</summary>
    VerifiedStructure,
}

/// <summary>
/// The initial entry of a boot catalog, as recorded by the image. Sizes are in bytes and offsets in bytes from
/// the start of the supplied image, both derived through <see cref="Iso9660ElToritoProbe.TryByteOffset"/>, so a
/// descriptor claiming the maximum 32-bit LBA is reported as out of bounds rather than wrapped around.
/// </summary>
public sealed record ElToritoBootEntry(
    int EntryIndex,
    bool Bootable,
    byte MediaType,
    ushort LoadSegment,
    byte SystemType,
    ushort SectorCount,
    long BootImageLba,
    long ImageBytes,
    long ImageOffset,
    bool SectorCountIsImplicit,
    byte SelectionCriteriaType,
    byte SelectionKey)
{
    /// <summary>
    /// Whether the entry's tail asks for a match before it is selected. The format's selection criteria are two
    /// bytes — a criteria type at 28 and a vendor key at 29 — and not a signature; every image examined here
    /// leaves them zero, which is what "always select this entry" looks like. They are carried rather than
    /// enforced so that a conditional entry is visible instead of being either trusted or refused silently.
    /// </summary>
    public bool CarriesSelectionCriteria => SelectionCriteriaType != 0 || SelectionKey != 0;

    /// <summary>
    /// The media type in the words the specification uses, never in the words of an emulation claim. The
    /// numbering is the format's own: 2 is 1.44 MB and 3 is 2.88 MB, and hard disk emulation is 4. A first
    /// version of this reader skipped 1.44 MB and called 3 "hard disk", which is worth recording because a label
    /// one row off reads as fluency about an image the reader never understood — and because the same off-by-one
    /// then decides what a sector count of zero means, as <see cref="Iso9660ElToritoProbe.HardDiskMediaType"/>
    /// explains.
    /// </summary>
    public string MediaTypeName => MediaType switch
    {
        0 => "no emulation",
        1 => "1.2 MB floppy",
        2 => "1.44 MB floppy",
        3 => "2.88 MB floppy",
        4 => "hard disk",
        _ => "unrecognised",
    };

    public string ToText()
    {
        var count = SectorCountIsImplicit
            ? "sector count 0, read as " + ImageBytes.ToString(CultureInfo.InvariantCulture) + " bytes"
            : SectorCount.ToString(CultureInfo.InvariantCulture) + " x 512-byte sectors = "
              + ImageBytes.ToString(CultureInfo.InvariantCulture) + " bytes";
        return "entry " + EntryIndex.ToString(CultureInfo.InvariantCulture)
            + ": bootable=" + (Bootable ? "yes" : "no")
            + ", media=" + MediaType.ToString(CultureInfo.InvariantCulture) + " (" + MediaTypeName + ")"
            + ", load segment=0x" + LoadSegment.ToString("X4", CultureInfo.InvariantCulture)
            + ", system type=" + SystemType.ToString(CultureInfo.InvariantCulture)
            + ", " + count
            + ", load LBA=" + BootImageLba.ToString(CultureInfo.InvariantCulture)
            + " (byte offset " + ImageOffset.ToString(CultureInfo.InvariantCulture) + ")"
            + (CarriesSelectionCriteria
                ? ", selection criteria 0x" + SelectionCriteriaType.ToString("X2", CultureInfo.InvariantCulture)
                  + " / key 0x" + SelectionKey.ToString("X2", CultureInfo.InvariantCulture)
                  + ", which the format asks to be matched before this entry is selected"
                : ", unconditional");
    }
}

/// <summary>
/// One read-only walk, with the numbers a reader needs in order to disagree with it. Like
/// <see cref="SystemImageReport"/>, the sentence is derived from the fields so that no caller can print a
/// stronger claim than the walk supports.
/// </summary>
public sealed record IsoBootStructureReport
{
    public BootStructureStatus Status { get; init; }
    public string? Detail { get; init; }
    public string? Path { get; init; }
    public long SuppliedBytes { get; init; }
    public int DescriptorsRead { get; init; }
    public long? VolumeSectors { get; init; }
    public long? BootCatalogLba { get; init; }
    public ElToritoBootEntry? InitialEntry { get; init; }
    public int EntriesSeen { get; init; }

    /// <summary>How many section headers the catalog carried, at which slot, under either indicator.</summary>
    public int SectionsSeen { get; init; }

    /// <summary>The validation entry's platform byte, reported and never used to refuse: 0xEF is EFI.</summary>
    public int? CatalogPlatformId { get; init; }

    /// <summary>The manufacturer ID string the catalog carries, when it carries one.</summary>
    public string? CatalogManufacturer { get; init; }
    public string? BeforeSha256 { get; init; }
    public string? AfterSha256 { get; init; }

    /// <summary>True only for a walk that read every structure and found them all consistent.</summary>
    public bool StructureVerified => Status == BootStructureStatus.VerifiedStructure;

    /// <summary>Whether the image is at least as large as it declares. Never assumed.</summary>
    public bool DeclaredSizeAgrees
    {
        get
        {
            if (VolumeSectors is not { } sectors)
            {
                return false;
            }
            return Iso9660ElToritoProbe.TryByteOffset(sectors, Iso9660ElToritoProbe.SectorSize, out var end, out _)
                && end <= SuppliedBytes;
        }
    }

    public string ToText()
    {
        var head = Status switch
        {
            BootStructureStatus.NotConfigured => "no image path was given, so nothing was read",
            BootStructureStatus.ImageAbsent => $"no image at {Path ?? "(no path)"}",
            BootStructureStatus.NotIso9660Image =>
                $"the sector at LBA {Iso9660ElToritoProbe.DescriptorSetLba} does not open with "
                + Iso9660ElToritoProbe.VolumeSpaceIdentifier,
            BootStructureStatus.InvalidVolumeDescriptor => $"volume descriptor set is not usable: {Detail}",
            BootStructureStatus.BootRecordAbsent =>
                $"{DescriptorsRead} descriptor(s) read and none of them is an El Torito boot record",
            BootStructureStatus.InvalidBootRecord => $"the El Torito boot record is not usable: {Detail}",
            BootStructureStatus.CatalogAbsent => $"the boot catalog could not be read: {Detail}",
            BootStructureStatus.InvalidCatalog => $"the boot catalog is not one this reader supports: {Detail}",
            BootStructureStatus.InvalidValidationEntry => $"the catalog validation entry refused: {Detail}",
            BootStructureStatus.InvalidBootEntry => $"the initial boot entry refused: {Detail}",
            BootStructureStatus.UnsupportedMediaType => $"the boot entry names an unsupported media type: {Detail}",
            BootStructureStatus.BootImageOutOfBounds =>
                $"the boot image the entry points at does not fit the supplied file: {Detail}",
            BootStructureStatus.TruncatedImage => $"the image ends before the structure does: {Detail}",
            BootStructureStatus.IntakeNotVerified =>
                $"the intake did not verify ({Detail}), so no byte of the candidate was opened",
            BootStructureStatus.ImageChangedDuringRead =>
                $"the candidate hashed {BeforeSha256} before the walk and {AfterSha256} after it",
            BootStructureStatus.VerifiedStructure =>
                $"structure verified: {DescriptorsRead} descriptor(s), catalog at LBA "
                + BootCatalogLba?.ToString(CultureInfo.InvariantCulture) + ", "
                + EntriesSeen.ToString(CultureInfo.InvariantCulture) + " entr(y/ies), "
                + SectionsSeen.ToString(CultureInfo.InvariantCulture) + " section header(s), platform "
                + CatalogPlatformId?.ToString("X2", CultureInfo.InvariantCulture) + ", manufacturer "
                + (CatalogManufacturer ?? "(none)") + ". "
                + (InitialEntry?.ToText() ?? "no initial entry"),
            _ => $"status {Status}",
        };
        return head + " — what this says: the volume descriptor set, the boot catalog and the entry it points at "
            + "were read and compared against the " + SuppliedBytes.ToString(CultureInfo.InvariantCulture)
            + " bytes supplied. What it does not say: that the image is bootable, that the boot file is a "
            + "bootloader, a kernel, an operating system or a PS5 anything, or that anything was written, "
            + "mounted, copied or executed";
    }
}

/// <summary>
/// The walk itself: bounded, seek-only, and incapable of writing. Reads are one 2048-byte sector at a time and
/// the number of structures trusted is capped, so a hostile image cannot make this allocate in proportion to
/// what it claims.
/// </summary>
public static class Iso9660ElToritoProbe
{
    /// <summary>The sector size ISO 9660 fixes, and the only unit any offset in this file is computed in.</summary>
    public const int SectorSize = 2048;

    /// <summary>Where the volume descriptor set starts: after the 32 KB of the system area.</summary>
    public const long DescriptorSetLba = 16;

    /// <summary>The 1-byte type of the primary volume descriptor, which must be the first one read.</summary>
    public const byte PrimaryDescriptorType = 1;

    /// <summary>The 1-byte type carrying the El Torito boot record.</summary>
    public const byte BootRecordType = 0;

    /// <summary>The type that ends the descriptor set.</summary>
    public const byte TerminatorType = 255;

    /// <summary>The 5-byte identifier every volume descriptor must carry at offset 1.</summary>
    public const string VolumeSpaceIdentifier = "CD001";

    /// <summary>The 23-byte identifier an El Torito boot record carries at offset 7.</summary>
    public const string ElToritoSystemIdentifier = "EL TORITO SPECIFICATION";

    /// <summary>Offset of the boot catalog's LBA inside a boot record, and of the volume space size inside a PVD.</summary>
    public const int BootCatalogLbaOffset = 71;

    public const int VolumeSpaceSizeLEOffset = 80;

    /// <summary>
    /// The 4-byte load LBA inside a boot entry. The boot device address follows it at 12, and reading the load
    /// address from there — which the first version of this reader did — yields 0 for the images this repository
    /// writes, because their device field is empty: the walk then reports a boot image at byte 0, inside the
    /// system area, and still calls the structure verified. A number no test could catch, because the fixture
    /// wrote the LBA at 12 as well.
    /// </summary>
    public const int BootEntryLbaOffset = 8;

    /// <summary>How many 512-byte virtual sectors the entry claims, at 6, before the load address.</summary>
    public const int BootEntrySectorCountOffset = 6;

    /// <summary>
    /// The validation entry's checksum word, at 28, and the key the format fixes at 30 and 31. Both live inside
    /// the range the first version of this reader required to be zero, which is why no conforming image could
    /// pass: an image whose checksum cancels the words has a non-zero byte 28 by definition.
    /// </summary>
    public const int ValidationChecksumOffset = 28;

    public const int ValidationKeyOffset = 30;

    public const byte ValidationKeyFirst = 0x55;

    public const byte ValidationKeySecond = 0xAA;

    /// <summary>The catalog's validation-entry identifier byte.</summary>
    public const byte ValidationEntryId = 0x01;

    /// <summary>0x90 opens a section and 0x91 opens the last one; both are headers and neither is a boot entry.</summary>
    public const byte SectionHeaderId = 0x90;

    /// <summary>
    /// The other section-header indicator. A reader that skips only 0x90 refuses the final section header of every
    /// hybrid image — including the one <c>tools/mkiso.py</c> writes and CI boots under genuine OVMF, whose
    /// UEFI section opens with 0x91 and an EFI platform byte of 0xEF.
    /// </summary>
    public const byte LastSectionHeaderId = 0x91;
    public const byte BootableFlag = 0x88;
    /// <summary>
    /// Hard disk emulation, and the one media type for which a sector count of zero means "to the end of the
    /// volume" rather than "one 512-byte pseudo-block". This reader once had hard disk at 3, which is 2.88 MB
    /// floppy — so the whole-volume reading was applied to a floppy image and the count-0 floppy rule to a hard
    /// disk, and the type it refused outright was 4, the one GRUB writes.
    /// </summary>
    public const byte HardDiskMediaType = 4;

    /// <summary>
    /// How many structures the walk will trust before refusing. A 4 GB image legitimately holds far more than
    /// this; the cap is here so that a file that repeats a descriptor forever costs 64 reads and not a timeout.
    /// </summary>
    public const int MaxStructures = 64;

    /// <summary>
    /// LBA to byte offset, refusing to wrap: the answer is false when the product would not fit in a long, and
    /// the caller reports the position as out of bounds rather than reading from a negative offset.
    /// </summary>
    public static bool TryByteOffset(long lba, int sectorSize, out long offset, out string? error)
    {
        offset = 0;
        error = null;
        if (sectorSize <= 0)
        {
            error = $"the sector size must be positive, not {sectorSize}";
            return false;
        }
        if (lba < 0)
        {
            error = $"LBA {lba} is negative, which no descriptor is allowed to say";
            return false;
        }
        if (lba > long.MaxValue / sectorSize)
        {
            error = $"LBA {lba} x {sectorSize} bytes would overflow a 64-bit offset";
            return false;
        }
        offset = lba * sectorSize;
        return true;
    }

    /// <summary>Walk the file at <paramref name="path"/>, read-only. Never throws on a malformed image.</summary>
    public static IsoBootStructureReport Probe(string? path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return new IsoBootStructureReport { Status = BootStructureStatus.NotConfigured };
        }
        if (!File.Exists(path))
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.ImageAbsent,
                Path = path,
                Detail = "the path named no file",
            };
        }

        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            var report = Probe(stream, stream.Length);
            return report with { Path = path };
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.ImageAbsent,
                Path = path,
                Detail = $"the file could not be opened for reading: {e.GetType().Name}",
            };
        }
    }

    /// <summary>
    /// The walk. Split from <see cref="Probe(string?)"/> so that a test can hand it a stream it built byte by
    /// byte, and so that the same code answers for a file on disk and for a fixture in memory — two readings
    /// that must not drift.
    /// </summary>
    public static IsoBootStructureReport Probe(Stream stream, long length)
    {
        if (stream is null)
        {
            return new IsoBootStructureReport { Status = BootStructureStatus.NotConfigured, Detail = "no stream" };
        }
        if (!stream.CanSeek)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.NotIso9660Image,
                Detail = "the walk needs a seekable stream; an unseekable one cannot be bounded against a length",
                SuppliedBytes = length < 0 ? 0 : length,
            };
        }
        if (length < 0)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.TruncatedImage,
                Detail = "the caller supplied a negative length",
                SuppliedBytes = 0,
            };
        }

        var supplied = length;
        if (!TryByteOffset(DescriptorSetLba, SectorSize, out var start, out var startError))
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.InvalidVolumeDescriptor,
                SuppliedBytes = supplied,
                Detail = startError,
            };
        }
        if (supplied < start + SectorSize)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.TruncatedImage,
                SuppliedBytes = supplied,
                Detail = $"the system area alone needs {(DescriptorSetLba + 1) * SectorSize} bytes",
            };
        }

        long? catalogLba = null;
        long? volumeSectors = null;
        int read = 0;
        var terminated = false;
        // Only an explicit terminator invites the question "what comes next?". A block of zeros ends the set as
        // far as any reader is concerned, and probing past *that* would call a hole in a sparse image a lie
        // about ordering - which is exactly what run 46582405426's lesson about the first matching path warns.
        var explicitTerminator = false;
        for (var i = 0; i < MaxStructures; i++)
        {
            var pos = start + ((long)i * SectorSize);
            if (pos + SectorSize > supplied)
            {
                return Fail(BootStructureStatus.TruncatedImage, supplied, read,
                    $"the set reaches LBA {pos / SectorSize} and the image ends at {supplied} bytes");
            }
            var sector = ReadSector(stream, pos);
            if (sector is null)
            {
                return Fail(BootStructureStatus.TruncatedImage, supplied, read, "a descriptor sector could not be read");
            }

            read++;
            var type = sector[0];
            if (IsAllZero(sector))
            {
                // An all-zero block ends the set in practice as surely as a 255 does, and is not a defect.
                terminated = true;
                break;
            }
            var identifier = System.Text.Encoding.ASCII.GetString(sector, 1, 5);
            if (identifier != VolumeSpaceIdentifier)
            {
                return Fail(read == 1 ? BootStructureStatus.NotIso9660Image : BootStructureStatus.InvalidVolumeDescriptor,
                    supplied, read, $"a descriptor at LBA {pos / SectorSize} identifies itself as '{identifier}'");
            }
            if (sector[6] != 1)
            {
                return Fail(BootStructureStatus.InvalidVolumeDescriptor, supplied, read,
                    $"descriptor version is {sector[6]}, and this reader knows only version 1");
            }
            if (type == TerminatorType)
            {
                terminated = true;
                explicitTerminator = true;
                break;
            }
            if (read == 1 && type != PrimaryDescriptorType)
            {
                return Fail(BootStructureStatus.InvalidVolumeDescriptor, supplied, read,
                    $"the first descriptor is type {type}; the primary volume descriptor has to come first");
            }

            if (type == PrimaryDescriptorType && volumeSectors is null)
            {
                var le = BinaryPrimitives.ReadUInt32LittleEndian(sector.AsSpan(VolumeSpaceSizeLEOffset, 4));
                var be = BinaryPrimitives.ReadUInt32BigEndian(sector.AsSpan(VolumeSpaceSizeLEOffset + 4, 4));
                if (le != be)
                {
                    return Fail(BootStructureStatus.InvalidVolumeDescriptor, supplied, read,
                        $"the volume space size disagrees with itself: {le} little-endian, {be} big-endian");
                }
                volumeSectors = le;
            }
            else if (type == BootRecordType)
            {
                var systemId = System.Text.Encoding.ASCII.GetString(sector, 7, ElToritoSystemIdentifier.Length);
                if (systemId != ElToritoSystemIdentifier)
                {
                    return Fail(BootStructureStatus.InvalidBootRecord, supplied, read,
                        $"a type-0 descriptor identifies its boot system as '{systemId}', not "
                        + $"'{ElToritoSystemIdentifier}'");
                }
                // The 9 bytes after the identifier are reserved. Real images put zeros there and the
                // specification's examples put spaces, so either is accepted and anything else is refused: a
                // rule demanding one of the two would reject valid images over a formatting habit. A Python
                // twin of this walk caught the over-strict version before any hosted run had to.
                var padding = System.Text.Encoding.ASCII.GetString(sector, 7 + ElToritoSystemIdentifier.Length, 9);
                if (padding.Trim(' ', '\0') != string.Empty)
                {
                    return Fail(BootStructureStatus.InvalidBootRecord, supplied, read,
                        "the reserved bytes after the El Torito identifier hold neither the zeros nor the "
                        + "spaces the format allows");
                }
                catalogLba = BinaryPrimitives.ReadUInt32LittleEndian(sector.AsSpan(BootCatalogLbaOffset, 4));
            }
            else if (type != 2 && type != 6)
            {
                return Fail(BootStructureStatus.InvalidVolumeDescriptor, supplied, read,
                    $"descriptor type {type} is not one this reader knows");
            }
        }

        if (!terminated)
        {
            return Fail(BootStructureStatus.TruncatedImage, supplied, read,
                $"no terminator appeared in the {MaxStructures} descriptors this walk is willing to read");
        }

        // A descriptor after the terminator is not a curiosity; it is the set being lied about.
        var afterPos = start + ((long)read * SectorSize);
        if (explicitTerminator && afterPos + SectorSize <= supplied)
        {
            var extra = ReadSector(stream, afterPos);
            if (extra is not null && !IsAllZero(extra)
                && System.Text.Encoding.ASCII.GetString(extra, 1, 5) == VolumeSpaceIdentifier)
            {
                return Fail(BootStructureStatus.InvalidVolumeDescriptor, supplied, read,
                    $"a descriptor follows the terminator at LBA {afterPos / SectorSize}");
            }
        }

        if (catalogLba is null)
        {
            return Fail(BootStructureStatus.BootRecordAbsent, supplied, read,
                "the descriptor set carries no El Torito boot record", volumeSectors);
        }
        if (catalogLba == 0)
        {
            return Fail(BootStructureStatus.InvalidBootRecord, supplied, read,
                "the boot record points its catalog at LBA 0, inside the system area", volumeSectors);
        }
        if (!TryByteOffset(catalogLba.Value, SectorSize, out var catalogPos, out var catalogError))
        {
            return Fail(BootStructureStatus.CatalogAbsent, supplied, read, catalogError!, volumeSectors);
        }
        if (catalogPos + SectorSize > supplied)
        {
            return Fail(BootStructureStatus.CatalogAbsent, supplied, read,
                $"the catalog at LBA {catalogLba} needs bytes to {(catalogPos + SectorSize)} and the image is "
                + $"{supplied} bytes long", volumeSectors);
        }

        var catalog = ReadSector(stream, catalogPos);
        if (catalog is null)
        {
            return Fail(BootStructureStatus.CatalogAbsent, supplied, read, "the catalog sector could not be read",
                volumeSectors);
        }
        return ReadCatalog(catalog, catalogLba.Value, catalogPos, supplied, read, volumeSectors);
    }

    private static IsoBootStructureReport ReadCatalog(
        byte[] catalog,
        long catalogLba,
        long catalogPos,
        long supplied,
        int read,
        long? volumeSectors)
    {
        if (catalog[0] != ValidationEntryId)
        {
            return Fail(BootStructureStatus.InvalidValidationEntry, supplied, read,
                $"the catalog's first byte is 0x{catalog[0]:X2}, not the 0x01 a validation entry starts with",
                volumeSectors, catalogLba);
        }
        // Bytes 1..27 of a validation entry are not padding, and requiring them to be zero — which this reader
        // did until the repository's own image was held against it — refuses every conforming one: byte 1 is the
        // platform (0 x86, 1 PowerPC, 2 Mac, 0xEF EFI), 2..3 are reserved, and 4..27 are the manufacturer ID
        // string that `tools/mkiso.py` fills with "PC5 Boot Catalog" and a Windows image fills with
        // "Microsoft Corporation". The checksum this entry is judged by also lives inside that range, at 28, so a
        // rule demanding zeros there contradicts the arithmetic on the next line: an image cannot both cancel its
        // words and leave the byte zero. What the format fixes is one pair of bytes, so that pair is what gets
        // refused, and the fields that only carry information are read out and reported instead of being ignored.
        if (catalog[ValidationKeyOffset] != ValidationKeyFirst
            || catalog[ValidationKeyOffset + 1] != ValidationKeySecond)
        {
            return Fail(BootStructureStatus.InvalidValidationEntry, supplied, read,
                $"the validation entry's key bytes at {ValidationKeyOffset} and {ValidationKeyOffset + 1} are "
                + $"0x{catalog[ValidationKeyOffset]:X2} 0x{catalog[ValidationKeyOffset + 1]:X2}, not the "
                + $"0x{ValidationKeyFirst:X2} 0x{ValidationKeySecond:X2} the format fixes there",
                volumeSectors, catalogLba);
        }
        var platformId = catalog[1];
        var manufacturer = System.Text.Encoding.ASCII.GetString(catalog, 4, 24).Trim('\0', ' ');

        // The rule the format states as arithmetic: the 32 bytes, read as 16 little-endian words, sum to zero.
        // The word that makes them sum is the checksum itself, at ValidationChecksumOffset — which is why a
        // second rule demanding zeros across that range contradicts this one.
        long sum = 0;
        for (var i = 0; i < 32; i += 2)
        {
            sum += BinaryPrimitives.ReadUInt16LittleEndian(catalog.AsSpan(i, 2));
        }

        if ((sum & 0xFFFF) != 0)
        {
            return Fail(BootStructureStatus.InvalidValidationEntry, supplied, read,
                $"the validation entry's 16-bit words sum to 0x{sum & 0xFFFF:X4}, not to zero, so the checksum at "
                + $"{ValidationChecksumOffset} does not cancel the entry",
                volumeSectors, catalogLba);
        }

        if (IsAllZero(catalog, 32, 32))
        {
            return Fail(BootStructureStatus.InvalidCatalog, supplied, read,
                "a validation entry alone is not a boot catalog: no boot entry follows it",
                volumeSectors, catalogLba);
        }

        var entries = 0;
        var sections = 0;
        ElToritoBootEntry? initial = null;
        for (var slot = 1; slot <= MaxStructures; slot++)
        {
            var baseOffset = slot * 32;
            if (baseOffset + 32 > SectorSize)
            {
                break;
            }
            var bootable = catalog[baseOffset];
            if (IsAllZero(catalog, baseOffset, 32))
            {
                // The list is over. Reading the zero padding as an entry with a bad signature is how a valid
                // image becomes a false refusal, and a catalog may hold one entry or sixty.
                break;
            }
            if (bootable == SectionHeaderId || bootable == LastSectionHeaderId)
            {
                // A section header occupies a slot and carries no load address of its own. 0x91 is the last
                // header in the catalog and 0x90 says more follow; treating only the first as a header refuses
                // the UEFI section of every hybrid image, including the one this repository writes.
                sections++;
                continue;
            }
            if (bootable != BootableFlag && bootable != 0x00)
            {
                return Fail(BootStructureStatus.InvalidBootEntry, supplied, read,
                    $"entry {slot} opens with 0x{bootable:X2}; a boot entry says 0x88 or 0x00",
                    volumeSectors, catalogLba);
            }
            // A boot entry has no signature. Its last four bytes are a selection-criteria type (28), a vendor
            // selection key (29) and two reserved bytes (30, 31), all zero in every image read here; the
            // 0x55 0xAA the format does fix belongs to the validation entry alone. Demanding it here was the
            // second half of the same misreading as the checksum rule above, and it is replaced by carrying the
            // two criteria bytes so a conditional entry is visible rather than silently selected.
            var selectionCriteria = catalog[baseOffset + 28];
            var selectionKey = catalog[baseOffset + 29];

            var mediaType = catalog[baseOffset + 1];
            var loadSegment = BinaryPrimitives.ReadUInt16LittleEndian(catalog.AsSpan(baseOffset + 2, 2));
            var systemType = catalog[baseOffset + 4];
            var sectorCount = BinaryPrimitives.ReadUInt16LittleEndian(
                catalog.AsSpan(baseOffset + BootEntrySectorCountOffset, 2));
            var lba = BinaryPrimitives.ReadUInt32LittleEndian(
                catalog.AsSpan(baseOffset + BootEntryLbaOffset, 4));
            entries++;

            if (slot == 1)
            {
                if (mediaType > HardDiskMediaType)
                {
                    return Fail(BootStructureStatus.UnsupportedMediaType, supplied, read,
                        $"media type {mediaType} is not one of the five the format defines",
                        volumeSectors, catalogLba);
                }

                // A sector count of zero is not "empty": for no emulation it means one 512-byte pseudo-block,
                // and for hard-disk emulation it means "to the end of the volume". Both readings are explicit
                // here, because a reader that multiplied by zero would report a zero-length boot image as fine.
                var implicitZero = sectorCount == 0;
                long imageBytes = implicitZero
                    ? (mediaType == HardDiskMediaType ? supplied - (long)lba * SectorSize : 512)
                    : (long)sectorCount * 512;
                if (!TryByteOffset(lba, SectorSize, out var imageOffset, out var offsetError))
                {
                    return Fail(BootStructureStatus.BootImageOutOfBounds, supplied, read, offsetError!,
                        volumeSectors, catalogLba);
                }
                if (imageBytes < 0 || imageOffset + imageBytes > supplied)
                {
                    return Fail(BootStructureStatus.BootImageOutOfBounds, supplied, read,
                        $"the entry puts the boot image at byte {imageOffset} for {imageBytes} bytes and the "
                        + $"image ends at {supplied}",
                        volumeSectors, catalogLba);
                }

                initial = new ElToritoBootEntry(
                    slot,
                    bootable == BootableFlag,
                    mediaType,
                    loadSegment,
                    systemType,
                    sectorCount,
                    lba,
                    imageBytes,
                    imageOffset,
                    implicitZero,
                    selectionCriteria,
                    selectionKey);
            }
        }

        if (initial is null)
        {
            return Fail(BootStructureStatus.InvalidBootEntry, supplied, read,
                "the catalog holds no initial entry to select", volumeSectors, catalogLba);
        }

        return new IsoBootStructureReport
        {
            Status = BootStructureStatus.VerifiedStructure,
            SuppliedBytes = supplied,
            DescriptorsRead = read,
            VolumeSectors = volumeSectors,
            BootCatalogLba = catalogLba,
            InitialEntry = initial,
            EntriesSeen = entries,
            SectionsSeen = sections,
            CatalogPlatformId = platformId,
            CatalogManufacturer = manufacturer.Length == 0 ? null : manufacturer,
        };
    }

    /// <summary>
    /// The narrow integration with the intake: structure is only ever read from a candidate the intake verified,
    /// and the before/after digest pair is taken with the intake's own measurement so "we did not touch it" is
    /// a comparison rather than an assertion.
    /// </summary>
    public static IsoBootStructureReport FromVerifiedIntake(SystemImageReport? intake)
    {
        if (intake is null || !intake.Verified)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.IntakeNotVerified,
                Path = intake?.PayloadPath,
                Detail = intake is null ? "no intake was performed" : intake.Status.ToString(),
            };
        }

        var path = intake.PayloadPath;
        string before;
        try
        {
            (before, _) = SystemImageIntake.DigestOf(path!);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return new IsoBootStructureReport
            {
                Status = BootStructureStatus.ImageAbsent,
                Path = path,
                Detail = $"the verified candidate could not be measured again: {e.GetType().Name}",
            };
        }

        var walk = Probe(path);
        string after;
        long afterBytes;
        try
        {
            (after, afterBytes) = SystemImageIntake.DigestOf(path!);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            after = "unreadable";
            afterBytes = -1;
        }

        return AttachIntakeDigests(walk, path!, before, after, afterBytes);
    }

    /// <summary>
    /// The stability rule on its own, so that it can be tested without a race: the two digests are what the walk
    /// measured before and after, and if they differ no structural verdict survives - a file that changes under a
    /// reader is not a file anyone should prepare an installation from. Split out because the only way to exercise
    /// the change inside <see cref="FromVerifiedIntake"/> would be to win a timing race, and a test that depends on
    /// one is a test that passes by accident.
    /// </summary>
    public static IsoBootStructureReport AttachIntakeDigests(
        IsoBootStructureReport walk,
        string path,
        string before,
        string after,
        long afterBytes)
    {
        var report = walk with { BeforeSha256 = before, AfterSha256 = after, Path = path };
        return after != before
            ? report with
            {
                Status = BootStructureStatus.ImageChangedDuringRead,
                Detail = $"the {afterBytes}-byte candidate changed while it was being read",
            }
            : report;
    }

    private static byte[]? ReadSector(Stream stream, long position)
    {
        var buffer = new byte[SectorSize];
        try
        {
            stream.Seek(position, SeekOrigin.Begin);
            var filled = 0;
            while (filled < SectorSize)
            {
                var got = stream.Read(buffer, filled, SectorSize - filled);
                if (got <= 0)
                {
                    return null;
                }
                filled += got;
            }
            return buffer;
        }
        catch (IOException)
        {
            return null;
        }
    }

    private static bool IsAllZero(byte[] data, int offset, int count)
    {
        for (var i = offset; i < offset + count; i++)
        {
            if (data[i] != 0)
            {
                return false;
            }
        }
        return true;
    }

    private static bool IsAllZero(byte[] sector) => IsAllZero(sector, 0, sector.Length);

    private static IsoBootStructureReport Fail(
        BootStructureStatus status,
        long supplied,
        int read,
        string detail,
        long? volumeSectors = null,
        long? catalogLba = null) => new()
        {
            Status = status,
            SuppliedBytes = supplied,
            DescriptorsRead = read,
            Detail = detail,
            VolumeSectors = volumeSectors,
            BootCatalogLba = catalogLba,
        };
}
