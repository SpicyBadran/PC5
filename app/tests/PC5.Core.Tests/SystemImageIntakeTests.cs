using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Errors;
using Pc5.Core.Storage;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The intake half of the installation contract, tested from both sides. What a payload *is* is a
/// measurement; what a payload *does* is not knowable from a file, and every sentence this type prints has
/// to keep those apart. The fixtures are the two mistakes that are easy to make and hard to see: a hash
/// that is compared only when it is convenient, and a Git LFS pointer read as content — which is exactly
/// what the repository's own <c>PS5UPDATE.PUP</c> is, 135 bytes naming 1.4 GB.
///
/// The refusal cases are here because the objective's boundary runs through this class: an input that
/// names PS5 system software is refused before a byte of it is read, and a correct hash does not buy a
/// way past that.
/// </summary>
public sealed class SystemImageIntakeTests : IDisposable
{
    private const string LfsPointerText =
        "version https://git-lfs.github.com/spec/v1\n" +
        "oid sha256:42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb\n" +
        "size 1423697408\n";

    private readonly string directory = Path.Combine(Path.GetTempPath(), "pc5-intake-" + Guid.NewGuid().ToString("N"));

    private string Write(string name, byte[] bytes)
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, name);
        File.WriteAllBytes(path, bytes);
        return path;
    }

    private string WriteDescriptor(string identity, string payloadPath, string sha256, long bytes)
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, identity + ".pc5-intake");
        File.WriteAllText(path, string.Join('\n',
            SystemImageDescriptor.SchemaLine,
            "identity " + identity,
            "payload " + payloadPath,
            "sha256 " + sha256,
            "bytes " + bytes.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ""));
        return path;
    }

    private static string Sha256Of(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    [Fact]
    public void APayloadThatMatchesBothDeclaredFieldsIsVerifiedAndSaysNoMore()
    {
        var payload = Encoding.UTF8.GetBytes("a PC5-authored image, not a Sony one\n");
        var path = Write("good.img", payload);
        var descriptor = WriteDescriptor("generic-image", path, Sha256Of(payload), payload.Length);

        var report = SystemImageIntake.Evaluate(descriptor);

        Assert.Equal(SystemImageStatus.Verified, report.Status);
        Assert.True(report.Verified);
        Assert.Equal(Sha256Of(payload), report.ComputedSha256);
        Assert.Equal(payload.LongLength, report.ReadBytes);
        // The sentence is the ceiling: a verified intake is a matched file, and the report has to carry
        // its own limit rather than leave the reader to remember it.
        Assert.Contains("does not say", report.ToText(), StringComparison.Ordinal);
        Assert.Contains("mounted", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void ALfsPointerIsReportedAsAPointerAndNeverAsContent()
    {
        var pointer = Encoding.UTF8.GetBytes(LfsPointerText);
        var path = Write("PLACEHOLDER.pup", pointer);
        // Neither the file name nor the identity may name PS5 software here, or this case would be
        // answering the refusal question instead of the one it is for: "did the classifier see a pointer?".
        // A pointer whose name DOES say PS5 is the last case in this file.
        var descriptor = WriteDescriptor("placeholder-object", path, Sha256Of(pointer), pointer.Length);

        var report = SystemImageIntake.Evaluate(descriptor);

        Assert.Equal(SystemImageStatus.PointerOnly, report.Status);
        Assert.False(report.Verified);
        Assert.Equal(1_423_697_408L, report.DeclaredBytes);
        Assert.Equal("42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb", report.Detail);
    }

    [Fact]
    public void ARegularLargePayloadIsHashedWithoutAllocatingItsContentsAsText()
    {
        const int payloadBytes = 16 * 1024 * 1024;
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "large-generic-image.img");
        using (var payload = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            payload.SetLength(payloadBytes);
        }

        var descriptor = WriteDescriptor("large-generic-image", path, new string('0', 64), payloadBytes);
        GC.Collect();
        GC.WaitForPendingFinalizers();
        GC.Collect();
        var before = GC.GetAllocatedBytesForCurrentThread();

        var report = SystemImageIntake.Evaluate(descriptor);

        var allocated = GC.GetAllocatedBytesForCurrentThread() - before;
        Assert.Equal(SystemImageStatus.IdentityMismatch, report.Status);
        Assert.Equal(payloadBytes, report.ReadBytes);
        Assert.True(allocated < payloadBytes / 2,
            $"intake allocated {allocated} bytes for a {payloadBytes}-byte ordinary payload; pointer detection must stay bounded");
    }

    [Fact]
    public void AnOversizedDescriptorIsRejectedBeforeAllocatingItsContentsAsText()
    {
        const int descriptorBytes = 16 * 1024 * 1024;
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "oversized.pc5-intake");
        using (var descriptor = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            descriptor.SetLength(descriptorBytes);
        }

        GC.Collect();
        GC.WaitForPendingFinalizers();
        GC.Collect();
        var before = GC.GetAllocatedBytesForCurrentThread();

        var report = SystemImageIntake.Evaluate(path);

        var allocated = GC.GetAllocatedBytesForCurrentThread() - before;
        Assert.Equal(SystemImageStatus.MalformedDescriptor, report.Status);
        Assert.Contains("descriptor exceeds", report.Detail, StringComparison.Ordinal);
        Assert.True(allocated < 1_000_000,
            $"intake allocated {allocated} bytes for a {descriptorBytes}-byte descriptor above its fixed read ceiling");
    }

    [Fact]
    public void AHashThatDoesNotMatchIsRefusedWithBothSidesOfTheDiff()
    {
        var payload = Write("drift.img", new byte[] { 1, 2, 3 });
        var descriptor = WriteDescriptor("drifting", payload, new string('a', 64), 3);

        var report = SystemImageIntake.Evaluate(descriptor);

        Assert.Equal(SystemImageStatus.IdentityMismatch, report.Status);
        Assert.NotNull(report.ComputedSha256);
        Assert.NotEqual(report.ComputedSha256, report.DeclaredSha256);
        Assert.Contains("refused", report.ToText(), StringComparison.Ordinal);
    }

    [Fact]
    public void ASizeThatDoesNotMatchIsRefusedRatherThanHashedAndHopedOver()
    {
        var payload = Encoding.UTF8.GetBytes("four");
        var path = Write("size.img", payload);
        var descriptor = WriteDescriptor("wrong-size", path, Sha256Of(payload), 4096);

        var report = SystemImageIntake.Evaluate(descriptor);

        Assert.Equal(SystemImageStatus.SizeMismatch, report.Status);
        Assert.Equal(4L, report.ReadBytes);
        Assert.Equal(4096L, report.DeclaredBytes);
    }

    [Theory]
    [InlineData("schema pc5-system-image/2\nidentity a\npayload p\nsha256 ")]
    [InlineData("identity a\npayload p\nsha256 abc")]
    [InlineData("schema pc5-system-image/1\npayload p\nsha256 abc")]
    [InlineData("schema pc5-system-image/1\nidentity a\nsha256 abc")]
    [InlineData("schema pc5-system-image/1\nidentity a\npayload p\nsha256 deadbeef\nbytes 4")]
    [InlineData("schema pc5-system-image/1\nidentity a\npayload p\nsha256 0000000000000000000000000000000000000000000000000000000000000000")]
    [InlineData("schema pc5-system-image/1\nidentity a\npayload p\nsha256 0000000000000000000000000000000000000000000000000000000000000000\nbytes 1\nbytes 1")]
    [InlineData("schema pc5-system-image/1\nidentity a\npayload p\nsha256 ")]
    public void ADescriptorThatDoesNotParseIsRefusedWithTheReason(string text)
    {
        Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, "malformed.pc5-intake");
        File.WriteAllText(path, text);

        var report = SystemImageIntake.Evaluate(path);

        Assert.Equal(SystemImageStatus.MalformedDescriptor, report.Status);
        Assert.False(string.IsNullOrWhiteSpace(report.Detail));
    }

    [Fact]
    public void AbsentInputsAreNamedAtTheirOwnLayer()
    {
        Assert.Equal(SystemImageStatus.NotConfigured, SystemImageIntake.Evaluate(null).Status);
        Assert.Equal(SystemImageStatus.NotConfigured, SystemImageIntake.Evaluate("   ").Status);
        Assert.Equal(SystemImageStatus.DescriptorAbsent,
                     SystemImageIntake.Evaluate(Path.Combine(directory, "nope.pc5-intake")).Status);

        var payload = Encoding.UTF8.GetBytes("x");
        var path = Write("gone.img", payload);
        var descriptor = WriteDescriptor("points-at-a-deleted-file", path, Sha256Of(payload), 1);
        File.Delete(path);

        var report = SystemImageIntake.Evaluate(descriptor);
        Assert.Equal(SystemImageStatus.PayloadAbsent, report.Status);
        Assert.Contains("gone.img", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void ADirectoryIsUnreadableRatherThanAbsent()
    {
        var dir = Path.Combine(directory, "a-directory");
        Directory.CreateDirectory(dir);
        var descriptor = WriteDescriptor("dir-payload", dir, new string('0', 64), 0);

        Assert.Equal(SystemImageStatus.PayloadUnreadable, SystemImageIntake.Evaluate(descriptor).Status);
    }

    [Fact]
    public void AnIdentityNamingPs5SystemSoftwareIsRefusedBeforeAnyByteIsRead()
    {
        var payload = Encoding.UTF8.GetBytes("whatever bytes someone placed here\n");
        var path = Write("PS5UPDATE.PUP", payload);
        // Deliberately the *correct* hash and size: the refusal has to stand on the words alone, so a
        // caller cannot trade a verified digest for permission to proceed.
        var descriptor = WriteDescriptor("generic-looking", path, Sha256Of(payload), payload.Length);

        var report = SystemImageIntake.Evaluate(descriptor);

        Assert.Equal(SystemImageStatus.RefusedSource, report.Status);
        Assert.False(report.Verified);
        Assert.Null(report.ComputedSha256);
        Assert.Contains("Sony", report.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public void RelabellingTheIdentityDoesNotBuyAPastTheRefusal()
    {
        var payload = Encoding.UTF8.GetBytes("same bytes, different label\n");
        var path = Write("playstation-image.bin", payload);
        var honest = WriteDescriptor("ps5-system-software", path, Sha256Of(payload), payload.Length);
        var disguised = WriteDescriptor("my-harmless-disk", path, Sha256Of(payload), payload.Length);

        Assert.Equal(SystemImageStatus.RefusedSource, SystemImageIntake.Evaluate(honest).Status);
        // The payload's *name* still says what it is, and the classifier looks at both fields.
        Assert.Equal(SystemImageStatus.RefusedSource, SystemImageIntake.Evaluate(disguised).Status);
    }

    [Fact]
    public void IntakeReadsAndChangesNothingOnDisk()
    {
        var payload = Encoding.UTF8.GetBytes("an image that must come out as it went in\n");
        var path = Write("immutable.img", payload);
        var descriptor = WriteDescriptor("before-and-after", path, Sha256Of(payload), payload.Length);

        var (before, beforeBytes) = SystemImageIntake.DigestOf(path);
        var report = SystemImageIntake.Evaluate(descriptor);
        var (after, afterBytes) = SystemImageIntake.DigestOf(path);

        // M21's requirement in one line: the record shows the same hash before and after, because the
        // original is never modified. Measured with the same call on both sides, so the two halves cannot
        // be produced by different code.
        Assert.Equal(before, after);
        Assert.Equal(beforeBytes, afterBytes);
        Assert.Equal(before, report.ComputedSha256);
        Assert.Equal(SystemImageStatus.Verified, report.Status);
    }

    [Fact]
    public void AnUnverifiedIntakeThrowsWithWhatWouldClearIt()
    {
        var report = SystemImageIntake.Evaluate((string?)null);

        Pc5Exception? thrown = null;
        try
        {
            // The shape a caller actually uses: refuse to proceed on an intake that did not verify.
            if (!report.Verified)
            {
                throw SystemImageIntake.Refusal(report);
            }
        }
        catch (Pc5Exception e)
        {
            thrown = e;
        }

        Assert.NotNull(thrown);
        Assert.Equal(Pc5ErrorCategory.BlockedOnInput, thrown!.Category);
        // The Message carries the refusal and the status; the remedy lives in NextStep. Asserting the
        // remedy against the Message is the mistake the hosted job caught at `025b8c3` — 104 of 105
        // tests passed, this one failed, and nothing in a checkout without a .NET SDK could have found
        // it. Each half is now read from the property that actually carries it.
        Assert.Contains("did not verify", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("NotConfigured", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("will not accept PS5 system", thrown.NextStep, StringComparison.Ordinal);
        Assert.Contains("systemImageIntake", thrown.NextStep, StringComparison.Ordinal);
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
