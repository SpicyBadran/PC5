using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Firmware;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The firmware-integrity logic the PUP investigation depends on. The repository's own
/// pointer text is the fixture: 135 bytes naming an object that is not there. A test that
/// only checked "a file exists" would be the mistake this code exists to prevent.
/// </summary>
public class FirmwareArtifactTests : IDisposable
{
    private const string RepositoryPointer =
        "version https://git-lfs.github.com/spec/v1\n" +
        "oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb\n" +
        "size 1423697408\n";

    private readonly string directory = Path.Combine(Path.GetTempPath(), "pc5-fw-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void TheRepositoryPointerGrammarIsRecognisedExactly()
    {
        Assert.True(LfsPointer.TryParse(RepositoryPointer, out var pointer, out var error));
        Assert.Null(error);
        Assert.Equal("42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb", pointer!.Sha256Oid);
        Assert.Equal(1_423_697_408L, pointer.Size);
    }

    [Theory]
    [InlineData("version https://git-lfs.github.com/spec/v1\nsize 10\n")]
    [InlineData("version https://git-lfs.github.com/spec/v1\noid sha256:deadbeef\nsize 10\n")]
    [InlineData("version https://git-lfs.github.com/spec/v2\noid sha256:aaa\nsize 10\n")]
    [InlineData("version https://git-lfs.github.com/spec/v1\noid sha256:abc\n")]
    [InlineData("not a pointer at all")]
    public void AnythingElseIsNotAPointer(string text)
    {
        Assert.False(LfsPointer.TryParse(text, out var pointer, out var error));
        Assert.Null(pointer);
        Assert.False(string.IsNullOrWhiteSpace(error));
    }

    /// <summary>
    /// A pointer that names two things is not a pointer with a preferred reading.
    ///
    /// The field loop used to accumulate: a second `oid sha256:` line overwrote the first, so these bytes
    /// declared whichever object happened to be written last. Python's `pup_format.parse_pointer` answers
    /// `not-a-pup` for them, because an anchored three-line pattern cannot match a duplicated pointer — the
    /// two readers disagreed about the same file, which is the exact drift `PupContainer.IsExactPointerText`
    /// exists to prevent on the verdict side. A repetition of the *same* value is still readable, so it parses,
    /// and says so: a file somebody hand-edited is a fact about the file, not a fact about the payload.
    /// </summary>
    [Fact]
    public void APointerThatContradictsItselfIsRefusedRatherThanReadLast()
    {
        var twoObjects = "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb\n"
            + "oid sha256:1111111111111111111111111111111111111111111111111111111111111111\n"
            + "size 1423697408\n";

        Assert.False(LfsPointer.TryParse(twoObjects, out var pointer, out var error));
        Assert.Null(pointer);
        Assert.Contains("two different objects", error!, StringComparison.Ordinal);

        var twoSizes = "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb\n"
            + "size 1423697408\nsize 1\n";

        Assert.False(LfsPointer.TryParse(twoSizes, out var sized, out var sizeError));
        Assert.Null(sized);
        Assert.Contains("two sizes", sizeError!, StringComparison.Ordinal);
    }

    [Fact]
    public void AnExactRepetitionParsesAndReportsItself()
    {
        var repeated = RepositoryPointer + "size 1423697408\n";

        Assert.True(LfsPointer.TryParse(repeated, out var pointer, out var error));
        Assert.Null(error);
        Assert.Equal(1_423_697_408L, pointer!.Size);
        Assert.Equal("size", pointer.RepeatedFields);
        Assert.True(LfsPointer.TryParse(RepositoryPointer, out var clean, out _));
        Assert.Null(clean!.RepeatedFields);
    }

    [Fact]
    public void APointerFileIsReportedAsPointerOnlyAndNeverAsFirmware()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "PS5UPDATE.PUP");
        File.WriteAllText(path, RepositoryPointer);

        var report = FirmwareArtifactProbe.Describe(path);

        Assert.Equal(FirmwareArtifactStatus.PointerOnly, report.Status);
        Assert.Equal(1423697408L, report.DeclaredPayloadBytes!.Value);
        Assert.Equal(new FileInfo(path).Length, report.ReadBytes!.Value);
        Assert.Null(report.ComputedSha256);
        Assert.False(report.DeclaresGenuineFirmware);
        Assert.Contains("not present here", report.Detail!, StringComparison.Ordinal);
        Assert.Contains("nothing here indicates", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void AMissingFileIsAbsentAndSaysSoWithoutSpeculation()
    {
        var report = FirmwareArtifactProbe.Describe(Path.Combine(directory, "nope.PUP"));
        Assert.Equal(FirmwareArtifactStatus.Absent, report.Status);
        Assert.Contains("no file at the configured path", report.Detail!, StringComparison.Ordinal);
        Assert.Contains("not proven", report.ToText(), StringComparison.Ordinal);
        Assert.Contains("not configured", FirmwareArtifactProbe.Describe(null).ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void APayloadIsHashedButItsVersionIsStillNotAsserted()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "candidate.PUP");
        var payload = new byte[4096];
        new byte[] { 0x53, 0x4C, 0x42, 0x32 }.CopyTo(payload, 0);
        File.WriteAllBytes(path, payload);

        var report = FirmwareArtifactProbe.Describe(path);

        Assert.Equal(FirmwareArtifactStatus.PresentUncompared, report.Status);
        Assert.Equal("SLB2", report.ContainerMagic);
        Assert.Equal(64, report.ComputedSha256!.Length);
        Assert.Contains("version", report.NotProven, StringComparison.Ordinal);
    }

    [Fact]
    public void AFullFileAboveTheSharedHashCeilingIsNotHashedOrReportedAsCompared()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "over-ceiling-sparse-fixture.PUP");
        var expectedSize = FirmwareArtifactProbe.MaxHashBytes + 1;
        using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            file.SetLength(expectedSize);
        }

        var expected = new LfsPointer(new string('a', 64), expectedSize);
        var report = FirmwareArtifactProbe.Describe(path, expected);

        Assert.Equal(PupContainer.MaxHashBytes, FirmwareArtifactProbe.MaxHashBytes);
        Assert.Equal(FirmwareArtifactStatus.PresentHashNotComputed, report.Status);
        Assert.Equal((long)PupContainer.PointerTextLimit, report.ReadBytes!.Value);
        Assert.Equal(expectedSize, report.FileLengthBytes!.Value);
        Assert.Equal(FirmwareArtifactProbe.MaxHashBytes, report.HashCeilingBytes!.Value);
        Assert.Equal(expected.Sha256Oid, report.DeclaredSha256);
        Assert.Null(report.DeclaredSizeMatches);
        Assert.Null(report.ComputedSha256);
        Assert.Contains("full-file digest was not computed", report.Detail!, StringComparison.Ordinal);
        Assert.Contains("hash ceiling", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void PresenceOnlyClassificationReadsAPrefixWithoutHashingThePayload()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "presence-only-fixture.PUP");
        const long fileLength = 128 * 1024;
        using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            var magic = new byte[] { 0x53, 0x4C, 0x42, 0x32 };
            file.Write(magic, 0, magic.Length);
            file.SetLength(fileLength);
        }

        var report = FirmwareArtifactProbe.DescribePresence(path);

        Assert.Equal(FirmwareArtifactStatus.PresentHashNotComputed, report.Status);
        Assert.Equal((long)PupContainer.PointerTextLimit, report.ReadBytes!.Value);
        Assert.Equal(fileLength, report.FileLengthBytes!.Value);
        Assert.Equal("SLB2", report.ContainerMagic);
        Assert.Null(report.ComputedSha256);
        Assert.Contains("presence-only", report.Detail!, StringComparison.Ordinal);
        Assert.Contains("did not hash it", report.NotProven, StringComparison.Ordinal);
    }

    [Fact]
    public void AReadablePayloadMatchesAValidExpectedSha256AndCarriesMeasuredEvidence()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-fixture.img");
        var payload = Encoding.UTF8.GetBytes("SLB2 synthetic fixture bytes; not Sony firmware\n");
        File.WriteAllBytes(path, payload);
        var digest = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();
        // SHA-256 text is case-insensitive; a valid uppercase declaration must not become a false mismatch.
        var declared = new LfsPointer(digest.ToUpperInvariant(), payload.LongLength);

        var report = FirmwareArtifactProbe.Describe(path, declared);

        Assert.Equal(FirmwareArtifactStatus.PresentHashMatches, report.Status);
        Assert.Equal(path, report.Path);
        Assert.Equal(payload.LongLength, report.ReadBytes);
        Assert.Equal(digest, report.ComputedSha256);
        Assert.Equal(declared.Sha256Oid, report.DeclaredSha256);
        Assert.Equal(payload.LongLength, report.DeclaredPayloadBytes);
        Assert.True(report.DeclaredSizeMatches);
        Assert.Equal("SLB2", report.ContainerMagic);
        Assert.False(report.DeclaresGenuineFirmware);
        Assert.Contains("authenticity", report.NotProven, StringComparison.Ordinal);
        Assert.Contains(digest, report.ToText(), StringComparison.Ordinal);
        Assert.Contains(declared.Sha256Oid, report.ToText(), StringComparison.Ordinal);
        Assert.Contains("bytes read", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void AMatchingDigestWithTheWrongDeclaredSizeIsNotReportedAsTheExpectedObject()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-size-mismatch.img");
        var payload = Encoding.UTF8.GetBytes("test-only bytes with the right digest\n");
        File.WriteAllBytes(path, payload);
        var digest = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();
        var declaration = new LfsPointer(digest, payload.LongLength + 1);

        var report = FirmwareArtifactProbe.Describe(path, declaration);

        Assert.Equal(FirmwareArtifactStatus.PresentSizeDiffers, report.Status);
        Assert.Equal(payload.LongLength, report.ReadBytes);
        Assert.Equal(declaration.Size, report.DeclaredPayloadBytes);
        Assert.False(report.DeclaredSizeMatches);
        Assert.Equal(digest, report.ComputedSha256);
        Assert.Equal(digest, report.DeclaredSha256);
        Assert.Contains("digest matches", report.Detail!, StringComparison.Ordinal);
        Assert.Contains($"the declaration says {declaration.Size}", report.Detail!, StringComparison.Ordinal);
        Assert.Contains("declared size", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void AnInvalidExpectedHashOrPointerIsRejectedBeforeItCanBecomeAMatchOrMismatch()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-fixture.img");
        var payload = Encoding.UTF8.GetBytes("test-only bytes\n");
        File.WriteAllBytes(path, payload);
        var validDigest = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();
        var invalidDeclarations = new[]
        {
            new LfsPointer(new string('a', 63), payload.LongLength),
            new LfsPointer(new string('g', 64), payload.LongLength),
            new LfsPointer("sha1:" + new string('a', 64), payload.LongLength),
            new LfsPointer(validDigest, -1),
        };

        foreach (var declared in invalidDeclarations)
        {
            var error = Assert.Throws<ArgumentException>(() => FirmwareArtifactProbe.Describe(path, declared));
            Assert.Equal("declared", error.ParamName);
        }
    }

    [Fact]
    public void AValidLfsPointerRemainsPointerOnlyEvenWhenItsExpectedOidMatches()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-pointer.txt");
        const string oid = "42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb";
        const long size = 1_423_697_408L;
        var pointerText = $"{LfsPointer.VersionLine}\noid sha256:{oid}\nsize {size}\n";
        File.WriteAllText(path, pointerText);
        var declared = new LfsPointer(oid.ToUpperInvariant(), size);

        var report = FirmwareArtifactProbe.Describe(path, declared);

        Assert.Equal(FirmwareArtifactStatus.PointerOnly, report.Status);
        Assert.Equal(new FileInfo(path).Length, report.ReadBytes);
        Assert.Equal(size, report.DeclaredPayloadBytes);
        Assert.Equal(oid, report.DeclaredSha256);
        Assert.Null(report.ComputedSha256);
        Assert.Contains("naming an object that is not present here", report.Detail!, StringComparison.Ordinal);
        Assert.False(report.DeclaresGenuineFirmware);

        // Pointer text compares only the two declaration strings, not payload bytes. The size is part of the
        // LFS object identity too, so an oid match with a contradictory size must be described as disagreement
        // while remaining PointerOnly.
        var wrongSize = FirmwareArtifactProbe.Describe(path, new LfsPointer(oid, size + 1));
        Assert.Equal(FirmwareArtifactStatus.PointerOnly, wrongSize.Status);
        Assert.Contains("does not match", wrongSize.Detail!, StringComparison.Ordinal);
        Assert.Contains($"size={size + 1}", wrongSize.Detail!, StringComparison.Ordinal);
        Assert.Null(wrongSize.ComputedSha256);
    }

    [Fact]
    public void AFileThatCannotBeOpenedIsUnreadableAndNeverHashMatched()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "locked-fixture.img");
        var payload = Encoding.UTF8.GetBytes("synthetic unreadable fixture\n");
        File.WriteAllBytes(path, payload);
        var declared = new LfsPointer(
            Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant(), payload.LongLength);

        FirmwareArtifactReport report;
        if (OperatingSystem.IsWindows())
        {
            using var lockForNoSharing = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None);
            report = FirmwareArtifactProbe.Describe(path, declared);
        }
        else
        {
            var originalMode = File.GetUnixFileMode(path);
            try
            {
                File.SetUnixFileMode(path, UnixFileMode.None);
                report = FirmwareArtifactProbe.Describe(path, declared);
            }
            finally
            {
                File.SetUnixFileMode(path, originalMode);
            }
        }

        Assert.Equal(FirmwareArtifactStatus.Unreadable, report.Status);
        Assert.Null(report.ReadBytes);
        Assert.Null(report.ComputedSha256);
        Assert.Equal(path, report.Path);
        Assert.Contains("complete file read was not established", report.NotProven, StringComparison.Ordinal);
    }

    [Fact]
    public void BytesThatAreNotTheDeclaredObjectAreNamedAsUnrelated()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "other.PUP");
        File.WriteAllBytes(path, new byte[] { 1, 2, 3, 4 });

        var declared = new LfsPointer("42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb", 1423697408);
        var report = FirmwareArtifactProbe.Describe(path, declared);

        Assert.Equal(FirmwareArtifactStatus.PresentHashDiffers, report.Status);
        Assert.Contains("unrelated file", report.Detail!, StringComparison.Ordinal);
        Assert.Equal(new FileInfo(path).Length, report.ReadBytes);
        Assert.Equal(Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant(),
                     report.ComputedSha256);
        Assert.Equal(declared.Sha256Oid, report.DeclaredSha256);
        Assert.Equal(declared.Size, report.DeclaredPayloadBytes);
        Assert.False(report.DeclaredSizeMatches);
        Assert.False(report.DeclaresGenuineFirmware);
    }

    public void Dispose()
    {
        try
        {
            if (Directory.Exists(directory))
            {
                System.IO.Directory.Delete(directory, recursive: true);
            }
        }
        catch (IOException)
        {
        }
    }
}
