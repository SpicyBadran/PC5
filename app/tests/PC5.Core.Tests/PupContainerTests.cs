using System.Text;
using Pc5.Core.Firmware;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The container reader the Windows app uses, checked where a fixed expectation is meaningful and
/// against <see cref="PupCrossLanguageFixture"/> where one is not.
///
/// The rule this file is written under: a test that builds its own bytes from the same assumptions as
/// the parser cannot disagree with it. So the verdict table comes from the other reader (see the
/// generated fixture's header), and what is asserted here is what a table of expected verdicts cannot
/// express: that the reader refuses to read a whole 1.4 GB package, that it never writes, and that a
/// report carries the ceiling that stops a parsed container from being read as progress towards
/// running something.
/// </summary>
public sealed class PupContainerTests : IDisposable
{
    private readonly string directory = Path.Combine(Path.GetTempPath(), "pc5-pup-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void TheMagicAndTheTableAreTheOnlyTwoOffsetsTheFormatDocumentationFixes()
    {
        Assert.Equal(0x00, PupContainer.Slb2Offset);
        Assert.Equal("SLB2", PupContainer.Magic);
        Assert.Equal(0x30, PupContainer.FileTableOffset);
        // Both published layouts count records 0x30 bytes apart. That agreement is the one table fact
        // the two community descriptions share, which is why it is a constant and everything else is a
        // probe that may fail.
        Assert.Equal(0x30, PupContainer.RecordSize);
        Assert.Equal(PupContainer.FileTableOffset, PupContainer.RecordSize);
    }

    [Fact]
    public void APointerIsRecognisedFromItsOwnBytesAndNothingElse()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "PS5UPDATE.PUP");
        File.WriteAllText(path,
            "version https://git-lfs.github.com/spec/v1\n" +
            "oid sha256:" + new string('a', 64) + "\n" +
            "size 1423697408\n");

        var report = PupContainer.Probe(path);

        Assert.Equal(PupContainerVerdict.PointerOnly, report.Verdict);
        Assert.Equal(1423697408L, report.DeclaredPayloadBytes);
        Assert.Equal(new string('a', 64), report.DeclaredSha256);
        // The declared size belongs to a payload that was not read; the report has to say so, because
        // that number is exactly what a reader will otherwise quote as the size of the firmware here.
        Assert.Contains("not read a single byte", report.Detail, StringComparison.Ordinal);
        Assert.Contains("exists in any store", report.NotProven, StringComparison.Ordinal);
    }

    [Fact]
    public void PointerLinesOutOfOrderAreNotAPointer()
    {
        // A lenient field scan would call this a pointer and report a size for a file that has none.
        var text = "version https://git-lfs.github.com/spec/v1\n" +
                   "size 512\n" +
                   "oid sha256:" + new string('b', 64) + "\n";
        var bytes = Encoding.UTF8.GetBytes(text);
        var report = PupContainer.Inspect(bytes, bytes.LongLength);
        Assert.Equal(PupContainerVerdict.NotAPup, report.Verdict);
    }

    [Fact]
    public void AFileIsNeverReadWhole()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "bigger-than-the-window.PUP");
        var blob = new byte[(3 * PupContainer.MaxReadBytes) / 2];
        Encoding.ASCII.GetBytes(PupContainer.Magic).CopyTo(blob, 0);
        File.WriteAllBytes(path, blob);

        var report = PupContainer.Probe(path);

        // 96 KiB of zeros after a magic is not a table any layout accepts, and that is the point: the
        // reader reached the refusal having looked at one bounded window, not at the file.
        Assert.Equal((long)blob.Length, report.SizeBytes);
        Assert.Equal(PupContainer.MaxReadBytes, report.ReadBytes);
        Assert.True(report.ReadBytes < report.SizeBytes, "the read window must stay bounded");
    }

    [Fact]
    public void AnEmptyFileIsRefusedRatherThanThrownOn()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "empty.PUP");
        File.WriteAllBytes(path, Array.Empty<byte>());
        var report = PupContainer.Probe(path);
        Assert.Equal(PupContainerVerdict.NotAPup, report.Verdict);
        Assert.Equal(0, report.ReadBytes);
        Assert.Contains("empty", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ADirectoryIsReportedAsNoFileRatherThanAsAnError()
    {
        Directory.CreateDirectory(directory);
        var report = PupContainer.Probe(directory);
        // `File.Exists` is false for a directory, so the honest answer is "nothing at this path" and the
        // pinned behaviour is that the app never receives an exception instead of a verdict.
        Assert.Equal(PupContainerVerdict.Absent, report.Verdict);
        Assert.Contains("no file at the configured path", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void EntropySeparatesFillerFromCiphertext()
    {
        Assert.Equal(0d, PupContainer.Entropy(Array.Empty<byte>()));
        Assert.True(PupContainer.Entropy(Repeat(0xAB, 8192)) < 0.001d);
        var noise = UniformStream(65536);
        Assert.Equal(256, noise.Distinct().Count());
        Assert.True(PupContainer.Entropy(noise) >= PupContainer.OpaqueEntropy,
            "measured " + PupCrossLanguageFixture.FormatEntropy(PupContainer.Entropy(noise)));
    }

    [Fact]
    public void EveryVerdictCarriesACeilingInItsOwnText()
    {
        // The ceiling belongs to the value, not to a comment: a report that a user can print without a
        // "what this does not prove" line is how a parsed container becomes a claimed boot.
        var container = Encoding.ASCII.GetBytes(PupContainer.Magic).Concat(new byte[8192]).ToArray();
        var readable = PupContainer.Inspect(container, container.LongLength);
        Assert.Contains("execute", readable.NotProven, StringComparison.Ordinal);

        var pointer = Encoding.UTF8.GetBytes(
            "version https://git-lfs.github.com/spec/v1\noid sha256:" + new string('c', 64) + "\nsize 10\n");
        var pointerReport = PupContainer.Inspect(pointer, pointer.LongLength);
        Assert.Equal(PupContainerVerdict.PointerOnly, pointerReport.Verdict);
        Assert.False(string.IsNullOrWhiteSpace(pointerReport.NotProven));
        Assert.Contains("retrieved", pointerReport.NotProven, StringComparison.Ordinal);

        var absent = PupContainer.Probe(Path.Combine(directory, "nothing-here"));
        Assert.Contains("not read", absent.NotProven, StringComparison.Ordinal);
    }

    [Theory]
    [MemberData(nameof(GeneratedCaseNames))]
    public void EachGeneratedCaseReachesTheOtherReadersVerdict(string name)
    {
        var expected = PupCrossLanguageFixture.Cases.Single(c => c.Name == name);
        var read = (int)Math.Min(expected.Bytes.LongLength, (long)PupContainer.MaxReadBytes);
        var actual = PupContainer.Inspect(expected.Bytes.AsSpan(0, read), expected.FileSizeBytes);

        Assert.Equal(expected.Verdict, actual.Verdict);
        Assert.Equal(string.Join(",", expected.LayoutsConsistent), string.Join(",", actual.LayoutsConsistent));
        Assert.Equal(expected.DeclaredSha256, actual.DeclaredSha256);
        Assert.Equal(expected.DeclaredPayloadBytes, actual.DeclaredPayloadBytes);
        Assert.Equal(expected.TableSampleBytes ?? 0, actual.TableSampleBytes);
        Assert.Equal(PupCrossLanguageFixture.FormatEntropy(expected.TableEntropy ?? 0d),
                     PupCrossLanguageFixture.FormatEntropy(actual.TableEntropy));

        Assert.Equal(expected.Entries.Length, actual.Entries.Count);
        for (var i = 0; i < expected.Entries.Length; i++)
        {
            var want = expected.Entries[i];
            var got = actual.Entries[i];
            Assert.Equal(want.Index, got.Index);
            Assert.Equal(want.Name, got.Name);
            Assert.Equal(want.EntryId, got.EntryId);
            Assert.Equal(want.OffsetBytes, got.OffsetBytes);
            Assert.Equal(want.SizeBytes, got.SizeBytes);
            Assert.Equal(want.Flags, got.Flags);
        }
    }

    [Fact]
    public void TheGeneratedTableIsNotEmptyAndCoversEveryVerdict()
    {
        Assert.NotEmpty(PupCrossLanguageFixture.Cases);
        var covered = PupCrossLanguageFixture.Cases.Select(c => c.Verdict).ToHashSet();
        // A table that quietly stopped covering a branch would keep passing while proving less, so the
        // coverage of the enum is itself an assertion rather than an assumption.
        foreach (var verdict in Enum.GetValues<PupContainerVerdict>())
        {
            if (verdict != PupContainerVerdict.Absent)
            {
                // Absent is decided by `Probe` from the filesystem, so no byte blob can reach it.
                Assert.True(covered.Contains(verdict), $"no generated case reaches {verdict}");
            }
        }
    }

    public static IEnumerable<object[]> GeneratedCaseNames() =>
        PupCrossLanguageFixture.Cases.Select(c => new object[] { c.Name });

    /// <summary>The same generator the Python writer uses, so both languages judge one known stream.</summary>
    private static byte[] UniformStream(int count)
    {
        var output = new byte[count];
        ulong state = 0x2545F4914F6CDD1D;
        for (var i = 0; i < count; i += 8)
        {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            for (var b = 0; b < 8 && i + b < count; b++)
            {
                output[i + b] = (byte)(state >> (b * 8));
            }
        }

        return output;
    }

    private static byte[] Repeat(byte value, int count)
    {
        var buffer = new byte[count];
        Array.Fill(buffer, value);
        return buffer;
    }

    public void Dispose()
    {
        try
        {
            if (Directory.Exists(directory))
            {
                Directory.Delete(directory, recursive: true);
            }
        }
        catch (IOException)
        {
        }
    }
}
