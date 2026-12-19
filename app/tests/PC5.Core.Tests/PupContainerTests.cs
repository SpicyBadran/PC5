using System.Security.Cryptography;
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
    /// <summary>
    /// This case's scratch directory, created on construction rather than by whichever test remembers to.
    /// </summary>
    /// <remarks>
    /// The alternative was demonstrated on a hosted run at `f10231783`, hours after these cases were written:
    /// one of five new cases wrote a file without first creating the directory, the platform answered
    /// `System.IO.DirectoryNotFoundException : Could not find a part of the path '…\pointer.PUP'`, and that
    /// single case reddened the Core leg, the packaging leg and the real-guest job at once — because
    /// `PC5.Core` is on the boot path, which is §113's lesson repeated inside the campaign that was supposed
    /// to have learned it. A case whose setup depends on a sibling call is a case whose failure lands on
    /// somebody else's job, so the directory is made here and the per-test calls are left as harmless.
    /// </remarks>
    private readonly string directory = MakeScratchDirectory();

    private static string MakeScratchDirectory()
    {
        var path = Path.Combine(Path.GetTempPath(), "pc5-pup-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(path);
        return path;
    }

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
    public void APathThatIsNotThereIsAbsentAndSaysSo()
    {
        // The other half of the split this campaign made: a path nobody put anything at must stay `Absent`,
        // with the not-read ceiling, or the new verdict would have quietly swallowed the old finding.
        var report = PupContainer.Probe(Path.Combine(directory, "nothing-here.PUP"));
        Assert.Equal(PupContainerVerdict.Absent, report.Verdict);
        Assert.Contains("no file at the configured path", report.Detail, StringComparison.Ordinal);
        Assert.Equal(PupContainer.CeilingNotRead, report.NotProven);
    }

    [Fact]
    public void ADirectoryInTheWayIsItsOwnVerdictRatherThanAnErrorOrAnAbsence()
    {
        Directory.CreateDirectory(directory);
        var report = PupContainer.Probe(directory);
        // This case used to assert `Absent`, which was only ever true because `File.Exists` answers *false*
        // for a directory: the app learned "nothing at this path" about a path that was plainly there, and
        // the Python analyst called the same path `unreadable`. The split is the finding, so the pin is now
        // that a folder is refused rather than missing, that no exception escapes, and that the ceiling says
        // nothing was examined instead of quoting a container.
        Assert.Equal(PupContainerVerdict.Unreadable, report.Verdict);
        Assert.Contains("opened as nothing", report.Detail, StringComparison.Ordinal);
        Assert.Equal(PupContainer.CeilingUnreadable, report.NotProven);
        // `DoesNotContain` with a `StringComparison` is newer than the `Contains` overload this file
        // already uses, and a hosted compile error is an expensive way to learn which xUnit the image has.
        Assert.False(report.NotProven.Contains("container", StringComparison.Ordinal),
            "a file nobody opened was bounded by a sentence about containers");
        Assert.Null(report.SizeBytes);
    }

    [Fact]
    public void APointerCanMatchADigestWithoutVerifyingAnything()
    {
        // The state this file exists to keep honest: the bytes here are 135 bytes of pointer text, the
        // digest the pointer declares names a gigabyte nobody read, and a caller who writes
        // `integrity: verified` after a string comparison has said something this reader cannot support.
        var path = Path.Combine(directory, "pointer.PUP");
        File.WriteAllText(path, "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:" + new string('a', 64) + "\nsize 512\n");
        var probe = PupContainer.Probe(path);
        Assert.Equal(PupContainerVerdict.PointerOnly, probe.Verdict);

        var agreed = PupContainer.VerifyIntegrity(path, "sha256:" + new string('a', 64), probe,
            expectedPayloadBytes: 512);
        Assert.Equal(PupIntegrityState.NotAPayload, agreed.State);
        Assert.True(agreed.DeclarationAgrees);
        Assert.Equal(512L, agreed.ExpectedPayloadBytes);
        Assert.True(agreed.DeclaredPayloadSizeMatches);
        Assert.Equal(new FileInfo(path).Length, agreed.SizeBytes);
        Assert.Equal(512L, agreed.DeclaredPayloadBytes);
        Assert.Null(agreed.MeasuredPayloadSizeMatches);
        Assert.Null(agreed.ComputedSha256);
        Assert.Equal(PupContainer.CeilingIntegrityNotAPayload, agreed.Ceiling);

        var wrongDeclaredSize = PupContainer.VerifyIntegrity(path, "sha256:" + new string('a', 64), probe,
            expectedPayloadBytes: 513);
        Assert.Equal(PupIntegrityState.NotAPayload, wrongDeclaredSize.State);
        Assert.True(wrongDeclaredSize.DeclarationAgrees);
        Assert.False(wrongDeclaredSize.DeclaredPayloadSizeMatches);
        Assert.Null(wrongDeclaredSize.ComputedSha256);

        var disagreed = PupContainer.VerifyIntegrity(path, "sha256:" + new string('b', 64), probe,
            expectedPayloadBytes: 512);
        Assert.Equal(PupIntegrityState.NotAPayload, disagreed.State);
        Assert.False(disagreed.DeclarationAgrees);
        Assert.True(disagreed.DeclaredPayloadSizeMatches);
    }

    [Fact]
    public void ARealFileHasToBeHashedToBeCalledAMatch()
    {
        // Deliberately not one of the fixture's cases: the case bytes are checked against the Python
        // reader elsewhere, and what matters here is that `Match` is only reachable by hashing the bytes at
        // the path, so the expected digest is computed from the same file the reader is about to open. The
        // file is not a container at all, which is the point of the next assertion: an intact file and a
        // legible container are separate findings and neither buys the other.
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic.PUP");
        File.WriteAllBytes(path, Repeat((byte)0x50, 2048));
        var probe = PupContainer.Probe(path);
        Assert.Equal(PupContainerVerdict.NotAPup, probe.Verdict);
        var expected = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
        Assert.Equal(PupIntegrityState.Match, PupContainer.VerifyIntegrity(path, expected, probe).State);

        var wrong = PupContainer.VerifyIntegrity(path, new string('0', 64), probe);
        Assert.Equal(PupIntegrityState.Mismatch, wrong.State);
        Assert.Equal(expected, wrong.ComputedSha256);
        Assert.Equal(2048L, wrong.HashedBytes);
        Assert.Equal(PupContainer.CeilingIntegrityMatched, wrong.Ceiling);

        Assert.Equal(PupIntegrityState.NotRequested, PupContainer.VerifyIntegrity(path, null, probe).State);
        Assert.Equal(PupIntegrityState.NotRequested, PupContainer.VerifyIntegrity(path, "   ", probe).State);
    }

    [Fact]
    public void AnExpectedPayloadSizeIsCheckedAlongsideTheDigestAndCannotStandAlone()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-sized-expectation.PUP");
        var bytes = Encoding.UTF8.GetBytes("synthetic payload with an independently known size\n");
        File.WriteAllBytes(path, bytes);
        var probe = PupContainer.Probe(path);
        var digest = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

        var matched = PupContainer.VerifyIntegrity(path, digest, probe,
            expectedPayloadBytes: bytes.LongLength);
        Assert.Equal(PupIntegrityState.Match, matched.State);
        Assert.Equal(digest, matched.ComputedSha256);
        Assert.Equal(bytes.LongLength, matched.ExpectedPayloadBytes);
        Assert.Equal(bytes.LongLength, matched.HashedBytes);
        Assert.True(matched.MeasuredPayloadSizeMatches);

        var wrongSize = PupContainer.VerifyIntegrity(path, digest, probe,
            expectedPayloadBytes: bytes.LongLength + 1);
        Assert.Equal(PupIntegrityState.Mismatch, wrongSize.State);
        Assert.Equal(digest, wrongSize.ComputedSha256);
        Assert.False(wrongSize.MeasuredPayloadSizeMatches);
        Assert.Contains("measured size differs", wrongSize.Detail, StringComparison.Ordinal);

        var sizeWithoutDigest = PupContainer.VerifyIntegrity(path, null, probe,
            expectedPayloadBytes: bytes.LongLength);
        Assert.Equal(PupIntegrityState.InvalidExpectation, sizeWithoutDigest.State);
        Assert.Equal(bytes.LongLength, sizeWithoutDigest.ExpectedPayloadBytes);
        Assert.Null(sizeWithoutDigest.ComputedSha256);
        Assert.Contains("requires a valid expected SHA-256", sizeWithoutDigest.Detail, StringComparison.Ordinal);

        var negativeSize = PupContainer.VerifyIntegrity(path, digest, probe, expectedPayloadBytes: -1);
        Assert.Equal(PupIntegrityState.InvalidExpectation, negativeSize.State);
        Assert.Null(negativeSize.ComputedSha256);
        Assert.Contains("cannot be negative", negativeSize.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void AnInvalidDigestLabelCannotBeStrippedIntoASha256Match()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "synthetic-invalid-expectation.PUP");
        var bytes = Encoding.UTF8.GetBytes("synthetic test bytes only\n");
        File.WriteAllBytes(path, bytes);
        var probe = PupContainer.Probe(path);
        var digest = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

        foreach (var invalid in new[]
                 {
                     $"sha1:{digest}", $"md5:{digest}", $"sha256 :{digest}", $"sha256: {digest}",
                     digest[..63],
                     "sha256:" + new string('g', 64),
                 })
        {
            var report = PupContainer.VerifyIntegrity(path, invalid, probe);

            Assert.Equal(PupIntegrityState.InvalidExpectation, report.State);
            Assert.Equal(invalid, report.ExpectedSha256);
            Assert.Null(report.ComputedSha256);
            Assert.Null(report.HashedBytes);
            Assert.Contains("not a valid SHA-256", report.Detail, StringComparison.Ordinal);
            Assert.Equal(PupContainer.CeilingIntegrityInvalidExpectation, report.Ceiling);
        }

        var invalidAgainstMissingPath = PupContainer.VerifyIntegrity(
            path + ".missing", $"sha1:{digest}", probe);
        Assert.Equal(PupIntegrityState.InvalidExpectation, invalidAgainstMissingPath.State);
        Assert.Null(invalidAgainstMissingPath.ComputedSha256);

        var validUppercase = PupContainer.VerifyIntegrity(path, $"SHA256:{digest.ToUpperInvariant()}", probe);
        Assert.Equal(PupIntegrityState.Match, validUppercase.State);
        Assert.Equal(digest, validUppercase.ComputedSha256);
    }

    [Fact]
    public void PointerReplacementBetweenProbeAndHashIsNeverReportedAsAPayloadMatch()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "replaced-by-pointer.PUP");
        File.WriteAllText(path, "initial synthetic bytes\n");
        var probe = PupContainer.Probe(path);
        Assert.Equal(PupContainerVerdict.NotAPup, probe.Verdict);

        var pointerText = "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:" + new string('a', 64) + "\nsize 512\n";
        File.WriteAllText(path, pointerText);
        var pointerDigest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(pointerText)))
            .ToLowerInvariant();

        var report = PupContainer.VerifyIntegrity(path, pointerDigest, probe, expectedPayloadBytes: 512);

        Assert.Equal(PupIntegrityState.NotAPayload, report.State);
        Assert.False(report.DeclarationAgrees);
        Assert.True(report.DeclaredPayloadSizeMatches);
        Assert.Null(report.MeasuredPayloadSizeMatches);
        Assert.Equal(Encoding.UTF8.GetByteCount(pointerText), report.SizeBytes);
        Assert.Equal(512L, report.DeclaredPayloadBytes);
        Assert.Null(report.ComputedSha256);
        Assert.Null(report.HashedBytes);
        Assert.Equal(PupContainer.CeilingIntegrityNotAPayload, report.Ceiling);
    }

    [Fact]
    public void AFileRemovedAfterTheProbeBecomesUnavailableInsteadOfThrowingOrClaimingAHash()
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "removed-after-probe.PUP");
        var bytes = Encoding.UTF8.GetBytes("synthetic file removed after probe\n");
        File.WriteAllBytes(path, bytes);
        var probe = PupContainer.Probe(path);
        var expected = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        File.Delete(path);

        var report = PupContainer.VerifyIntegrity(path, expected, probe);

        Assert.Equal(PupIntegrityState.Unavailable, report.State);
        Assert.Equal(expected, report.ExpectedSha256);
        Assert.Null(report.ComputedSha256);
        Assert.Null(report.HashedBytes);
        Assert.Contains("could not be opened and read", report.Detail, StringComparison.Ordinal);
        Assert.Equal(PupContainer.CeilingIntegrityUnavailable, report.Ceiling);
    }

    [Fact]
    public void AFilePastTheHashCeilingIsRefusedByNameAndBound()
    {
        // Sparse, so the case costs a metadata entry rather than 64 MiB of I/O. What is being tested is the
        // refusal, and a refusal that does not report its own bound is the difference between "not hashed"
        // and "checked, nothing to report" in whoever's summary this lands in.
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "large.PUP");
        using (var create = File.Create(path))
        {
            create.SetLength(PupContainer.MaxHashBytes + 1);
        }

        var probe = PupContainer.Probe(path);
        var refused = PupContainer.VerifyIntegrity(path, new string('0', 64), probe);
        Assert.Equal(PupIntegrityState.NotComputed, refused.State);
        Assert.Equal(PupContainer.MaxHashBytes + 1, refused.SizeBytes);
        Assert.Equal(PupContainer.MaxHashBytes, refused.HashCeilingBytes);
        Assert.Null(refused.ComputedSha256);
        Assert.Contains("ceiling", refused.Detail, StringComparison.Ordinal);
        Assert.Equal(PupContainer.CeilingIntegrityNotComputed, refused.Ceiling);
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
        Directory.CreateDirectory(directory);
        var actual = PupContainer.Inspect(expected.Bytes.AsSpan(0, read), expected.FileSizeBytes);

        Assert.Equal(expected.Verdict, actual.Verdict);
        Assert.Equal(string.Join(",", expected.LayoutsConsistent), string.Join(",", actual.LayoutsConsistent));
        Assert.Equal(expected.DeclaredSha256, actual.DeclaredSha256);
        Assert.Equal(expected.DeclaredPayloadBytes, actual.DeclaredPayloadBytes);
        Assert.Equal(expected.TableSampleBytes ?? 0, actual.TableSampleBytes);
        Assert.Equal(PupCrossLanguageFixture.FormatEntropy(expected.TableEntropy ?? 0d),
                     PupCrossLanguageFixture.FormatEntropy(actual.TableEntropy));

        // The integrity comparison needs a path rather than a span: the fact being cross-checked is whether
        // the bytes *at the path* hash to what the caller expected. The case carries its own expectation and
        // its own ceiling, so no state here is asserted by a different call than the one that produced it,
        // and the nulls are findings too — a case with no expected digest must reach `NotRequested`, and a
        // pointer must reach `NotAPayload` with no computed value invented for it.
        var casePath = Path.Combine(directory, name + ".PUP");
        File.WriteAllBytes(casePath, expected.Bytes);
        var caseProbe = PupContainer.Probe(casePath);
        Assert.Equal(expected.Verdict, caseProbe.Verdict);
        var integrity = PupContainer.VerifyIntegrity(casePath, expected.ExpectedOidSha256, caseProbe,
            expected.HashCeilingBytes ?? PupContainer.MaxHashBytes);
        Assert.Equal(expected.IntegrityState, integrity.State);
        Assert.Equal(expected.ComputedSha256, integrity.ComputedSha256);
        Assert.Equal(expected.ExpectedOidSha256, integrity.ExpectedSha256);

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
        // Two verdicts are decided by `Probe` from the filesystem and cannot come from any blob: "nothing at
        // this path" and "something at this path that would not open". Each is pinned by its own case above,
        // and so is their exemption: it is a statement about where the decision comes from, not a hole in
        // coverage.
        var filesystemOnly = new[] { PupContainerVerdict.Absent, PupContainerVerdict.Unreadable };
        foreach (var verdict in Enum.GetValues<PupContainerVerdict>())
        {
            if (!filesystemOnly.Contains(verdict))
            {
                Assert.True(covered.Contains(verdict), $"no generated case reaches {verdict}");
            }
        }

        // The generated table carries the five integrity states shared with the Python reader. Two additional
        // C# findings are app-side refusals (malformed persisted expectations and incomplete file reads), not
        // states the Python fixture emits. Their dedicated tests below exercise those branches; keep the exact
        // difference explicit so a new state cannot slip past either the generated cases or that review.
        var integrityCovered = PupCrossLanguageFixture.Cases.Select(c => c.IntegrityState).ToHashSet();
        var appOnlyStates = new HashSet<PupIntegrityState>
        {
            PupIntegrityState.InvalidExpectation,
            PupIntegrityState.Unavailable,
        };
        foreach (var state in Enum.GetValues<PupIntegrityState>().Except(appOnlyStates))
        {
            Assert.True(integrityCovered.Contains(state), $"no generated case reaches shared integrity state {state}");
        }

        Assert.True(appOnlyStates.SetEquals(Enum.GetValues<PupIntegrityState>().Except(integrityCovered)),
            "the cross-language fixture and C#-only refusal states do not account for the complete enum");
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

    /// <summary>
    /// The sequence <c>WindowsHostProbe</c> runs, over the four configurations a settings file can produce —
    /// and the four states the report prints stay four.
    /// </summary>
    /// <remarks>
    /// The API cases above each take one state on its own terms. This one exists because the row a user reads
    /// is composed, not returned: the probe takes the container verdict, hands it to the integrity call, maps
    /// the state to yes/no/unknown, and prints the record's own ceiling. A collapse anywhere in that chain is
    /// invisible to a per-state case. Three of these four states map to <c>null</c> together, so if they also
    /// became one state the report would say "not verified" about a file it never hashed — the same shape of
    /// error as saying "verified" about a pointer, and the reason the ceiling is asserted alongside the state.
    /// A fifth assertion, the last one, is the rule the whole subsystem is built on: a reader that found a
    /// declaration inside the file must not offer it as the expectation, because then the comparison can only
    /// ever agree with itself.
    /// </remarks>
    [Fact]
    public void TheSequenceTheApplicationRunsKeepsTheFourConfigurationsApart()
    {
        Directory.CreateDirectory(directory);

        // A pointer declaring the digest the repository's own sample declares, and an expectation that
        // happens to equal it: the most flattering input this code can be handed, and the one that must still
        // not be printed as a verification.
        const string Declared = "42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb";
        var pointer = Path.Combine(directory, "wired-pointer.PUP");
        File.WriteAllText(pointer, "version https://git-lfs.github.com/spec/v1\n"
            + "oid sha256:" + Declared + "\nsize 1423697408\n");

        // A file that is here in full and is not a container: the pairing that earns the report its two rows,
        // since one can print `match` while the other prints `not-a-pup`.
        var ordinary = Path.Combine(directory, "wired-bytes.PUP");
        File.WriteAllBytes(ordinary, Repeat((byte)0x50, 4096));
        var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(ordinary))).ToLowerInvariant();

        var pointerProbe = PupContainer.Probe(pointer);
        var ordinaryProbe = PupContainer.Probe(ordinary);
        Assert.Equal(PupContainerVerdict.PointerOnly, pointerProbe.Verdict);
        Assert.Equal(PupContainerVerdict.NotAPup, ordinaryProbe.Verdict);
        Assert.Equal(Declared, pointerProbe.DeclaredSha256);
        Assert.Equal(1423697408L, pointerProbe.DeclaredPayloadBytes);

        var againstDeclaration = PupContainer.VerifyIntegrity(pointer, "sha256:" + Declared, pointerProbe);
        var nothingConfigured = PupContainer.VerifyIntegrity(pointer, null, pointerProbe);
        var pastTheCeiling = PupContainer.VerifyIntegrity(ordinary, digest, ordinaryProbe, 64);
        var matched = PupContainer.VerifyIntegrity(ordinary, digest, ordinaryProbe);

        Assert.Equal(PupIntegrityState.NotAPayload, againstDeclaration.State);
        Assert.Equal(PupIntegrityState.NotRequested, nothingConfigured.State);
        Assert.Equal(PupIntegrityState.NotComputed, pastTheCeiling.State);
        Assert.Equal(PupIntegrityState.Match, matched.State);

        // The three unverified states print `unknown` side by side, so the ceiling is the only thing that
        // tells them apart — and none of them may print the container caveat the row above uses, which is
        // the substitution an editor makes without noticing because both sentences are long, negative and
        // about limits.
        var ceilings = new[]
        {
            againstDeclaration.Ceiling,
            nothingConfigured.Ceiling,
            pastTheCeiling.Ceiling,
            matched.Ceiling,
        };
        Assert.Equal(4, ceilings.Distinct().Count());
        Assert.DoesNotContain(PupContainer.CeilingContainer, ceilings, StringComparer.Ordinal);
        Assert.Equal(PupContainer.CeilingIntegrityNotAPayload, ceilings[0]);
        Assert.Equal(PupContainer.CeilingIntegrityNotRequested, ceilings[1]);
        Assert.Equal(PupContainer.CeilingIntegrityNotComputed, ceilings[2]);
        Assert.Equal(PupContainer.CeilingIntegrityMatched, ceilings[3]);

        // The state the reader declined to enter is visible in the record it returned, not only inferred:
        // a caller who skipped the hashing has to say how far it was willing to go and what it found there.
        Assert.Equal(64L, pastTheCeiling.HashCeilingBytes);
        Assert.Equal(4096L, pastTheCeiling.SizeBytes);
        Assert.Null(pastTheCeiling.ComputedSha256);
        Assert.Null(pastTheCeiling.DeclarationAgrees);
        Assert.Equal(4096L, matched.HashedBytes);
        // `DeclarationAgrees` is a *pointer* field: it reports whether the declaration inside the file matches
        // what the caller expected, and a hashed payload has no declaration to agree with. Run `46718014586`
        // failed here on `Assert.True(matched.DeclarationAgrees)` — xUnit's `Assert.True(bool?)` treats a null
        // as a failure, so the case was asserting a fourth fact the reader deliberately does not hold, in a
        // head where everything else compiled and 210 other cases passed. The Python analyst omits the key in
        // this state; the C# report now has to, and this line is what pins that.
        Assert.Null(matched.DeclarationAgrees);
        Assert.Null(againstDeclaration.ComputedSha256);
        Assert.True(againstDeclaration.DeclarationAgrees);

        // Nothing read the file's own declaration into the expectation: the pointer's oid is reported as a
        // field, and the unasked-for comparison still has no expected value.
        Assert.Null(nothingConfigured.ExpectedSha256);
        Assert.Null(nothingConfigured.ComputedSha256);
        Assert.Null(nothingConfigured.DeclarationAgrees);
        Assert.Equal(Declared, pointerProbe.DeclaredSha256);

        // And the container verdict printed by the structure row is the very object the integrity call was
        // given, so the two rows cannot disagree about whether the file was opened.
        Assert.Equal(PupContainerVerdict.PointerOnly, pointerProbe.Verdict);
        Assert.Equal(PupContainer.CeilingPointer, pointerProbe.NotProven);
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
