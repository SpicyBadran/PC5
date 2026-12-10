using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Errors;
using Pc5.Core.Firmware;

namespace Pc5.Core.Storage;

/// <summary>
/// How PC5 may honestly describe a candidate system image it has been pointed at, before anything is
/// mounted, copied, decrypted or run.
///
/// This is the storage half of M24's contract and the intake half of M27's, and it exists because the
/// objective has a precondition that is easy to skip: <c>M21</c> asks for a genuine installation whose
/// "storage image hash [is] recorded before and after" and where "the original package is never modified".
/// None of that is possible unless the application can first say, in one measurement and one sentence,
/// what the file it was given actually is. The repository's own <c>PS5UPDATE.PUP</c> is the cautionary
/// example — a 135-byte Git LFS pointer where a payload was expected — and <see cref="PointerOnly"/> is
/// the status that keeps that from ever being reported as "firmware present".
///
/// Every status here is a measurement of a file. None of them is a claim about what the file boots, what
/// container it uses, or whether any PS5 system software is involved; see <see cref="RefusedSource"/> for
/// the case where the input itself is the thing PC5 will not take.
/// </summary>
public enum SystemImageStatus
{
    /// <summary>No descriptor was configured, so there is nothing to intake and nothing to refuse.</summary>
    NotConfigured,

    /// <summary>The descriptor path names no file.</summary>
    DescriptorAbsent,

    /// <summary>The descriptor exists but does not parse. The reason is carried, not summarised.</summary>
    MalformedDescriptor,

    /// <summary>The descriptor parses and its payload path names no file.</summary>
    PayloadAbsent,

    /// <summary>
    /// The payload is a Git LFS pointer: it names an object of declared size that is not in the store.
    /// Reported as a pointer and never as content, because that is the whole mistake this type is for.
    /// </summary>
    PointerOnly,

    /// <summary>A payload exists and could not be opened for reading.</summary>
    PayloadUnreadable,

    /// <summary>The payload hashed to something other than the identity its descriptor declares.</summary>
    IdentityMismatch,

    /// <summary>The payload's length is not the length its descriptor declares.</summary>
    SizeMismatch,

    /// <summary>The payload was hashed and matches the declared identity and size. Nothing more.</summary>
    Verified,

    /// <summary>
    /// The intake was refused because the descriptor names PS5 system software, which PC5 does not read,
    /// copy, hash or accept from this code path. Decided before any content is read, so a correct hash
    /// cannot buy a way past it.
    /// </summary>
    RefusedSource,
}

/// <summary>
/// The <c>pc5-system-image/1</c> intake descriptor: an identity label, a payload path, a declared
/// SHA-256 and a declared byte count. Parsed by grammar and not by hope — the four fields are required,
/// the digest has to be 64 hex digits and the size a non-negative decimal integer, because a descriptor
/// that quietly defaults a field is how a mismatch turns into a silent match.
/// </summary>
public sealed record SystemImageDescriptor(string Identity, string PayloadPath, string DeclaredSha256, long DeclaredBytes)
{
    public const string SchemaLine = "schema pc5-system-image/1";

    public static bool TryParse(string? text, out SystemImageDescriptor? descriptor, out string? error)
    {
        descriptor = null;
        error = null;

        var lines = (text ?? string.Empty).Replace("\r\n", "\n").Split('\n');
        if (lines.Length == 0 || !lines[0].TrimEnd().Equals(SchemaLine, StringComparison.Ordinal))
        {
            error = $"first line is not {SchemaLine}";
            return false;
        }

        string? identity = null;
        string? path = null;
        string? sha = null;
        long bytes = -1;
        var hasBytes = false;
        foreach (var raw in lines.Skip(1))
        {
            var line = raw.Trim();
            if (line.StartsWith("identity ", StringComparison.Ordinal))
            {
                identity = line["identity ".Length..].Trim();
            }
            else if (line.StartsWith("payload ", StringComparison.Ordinal))
            {
                path = line["payload ".Length..].Trim();
            }
            else if (line.StartsWith("sha256 ", StringComparison.Ordinal))
            {
                sha = line["sha256 ".Length..].Trim();
            }
            else if (line.StartsWith("bytes ", StringComparison.Ordinal))
            {
                if (hasBytes)
                {
                    error = "duplicate 'bytes' line";
                    return false;
                }

                hasBytes = true;
                if (!long.TryParse(line["bytes ".Length..].Trim(), out bytes) || bytes < 0)
                {
                    error = $"bytes is not a non-negative decimal integer: {line}";
                    return false;
                }
            }
        }

        if (string.IsNullOrWhiteSpace(identity))
        {
            error = "no 'identity' line";
            return false;
        }
        if (string.IsNullOrWhiteSpace(path))
        {
            error = "no 'payload' line";
            return false;
        }
        if (sha is null || sha.Length != 64 || !IsHex(sha))
        {
            error = $"'sha256' is not 64 hex digits: {sha ?? "missing"}";
            return false;
        }
        if (!hasBytes)
        {
            error = "no 'bytes' line";
            return false;
        }

        descriptor = new SystemImageDescriptor(identity!, path!, sha, bytes);
        return true;
    }

    private static bool IsHex(string value)
    {
        foreach (var c in value)
        {
            var isHex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!isHex)
            {
                return false;
            }
        }
        return true;
    }
}

/// <summary>
/// One intake measurement, with the numbers on both sides of every comparison. <see cref="ToText"/> is
/// the sentence the application is allowed to print, and it is derived from the fields rather than typed
/// at the call site, so no caller can print a stronger claim than the measurement supports.
/// </summary>
public sealed record SystemImageReport
{
    public SystemImageStatus Status { get; init; }
    public string? Detail { get; init; }
    public string? Identity { get; init; }
    public string? PayloadPath { get; init; }
    public string? ComputedSha256 { get; init; }
    public string? DeclaredSha256 { get; init; }
    public long? ReadBytes { get; init; }
    public long? DeclaredBytes { get; init; }

    /// <summary>True only when the payload exists, was read, and matched both declared fields.</summary>
    public bool Verified => Status == SystemImageStatus.Verified;

    /// <summary>The sentence a UI may print. It names the measurement and, in the same breath, the limit.</summary>
    public string ToText()
    {
        var head = Status switch
        {
            SystemImageStatus.NotConfigured => "no intake descriptor is configured",
            SystemImageStatus.DescriptorAbsent => $"no intake descriptor at {PayloadPath ?? "(no path)"}",
            SystemImageStatus.MalformedDescriptor => $"intake descriptor did not parse: {Detail}",
            SystemImageStatus.PayloadAbsent => $"the descriptor names no payload file: {Detail}",
            SystemImageStatus.PointerOnly =>
                $"the payload is a Git LFS pointer naming {DeclaredBytes} bytes at sha256 {Detail}; the object is not here",
            SystemImageStatus.PayloadUnreadable => $"the payload could not be read: {Detail}",
            SystemImageStatus.IdentityMismatch =>
                $"intake refused: the payload hashed to {ComputedSha256} and the descriptor declares {DeclaredSha256}",
            SystemImageStatus.SizeMismatch =>
                $"intake refused: the payload is {ReadBytes} bytes and the descriptor declares {DeclaredBytes}",
            SystemImageStatus.Verified =>
                $"intake verified: {ReadBytes} bytes hashing to {ComputedSha256}, as the descriptor declares",
            SystemImageStatus.RefusedSource =>
                $"intake refused before any content was read: {Detail}",
            _ => $"intake status {Status}",
        };
        return head + " — what this says: a file was classified by measurement. What it does not say: that "
             + "anything was mounted, copied, decrypted or run, or that any payload is PS5 system software";
    }
}

/// <summary>
/// The intake itself: classify, never touch. Everything here opens the payload for reading only, and the
/// digest it computes is the "before" half of M21's "hash recorded before and after" requirement —
/// <see cref="DigestOf"/> is public for exactly that re-measurement, so a caller can prove the intake step
/// changed nothing without reaching for a filesystem diff.
/// </summary>
public static class SystemImageIntake
{
    /// <summary>The maximum descriptor size in bytes. A descriptor is a tiny manifest, not an image container.</summary>
    public const int DescriptorTextLimit = 16 * 1024;

    /// <summary>
    /// Substrings that make a descriptor an intake PC5 will not perform. Kept in one list, and matched
    /// case-insensitively against the identity label and the payload file name, because the campaign's
    /// refusal has to survive the input being relabelled by someone who has read this file.
    /// </summary>
    public static readonly string[] RefusedIdentityMarkers =
    {
        "ps5", "playstation", "psn-package", "system-software", "ps5update",
    };

    public static bool IsRefusedIdentity(string? identity, string? payloadPath = null)
    {
        foreach (var haystack in new[] { identity, payloadPath })
        {
            if (string.IsNullOrEmpty(haystack))
            {
                continue;
            }
            foreach (var marker in RefusedIdentityMarkers)
            {
                if (haystack!.IndexOf(marker, StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    return true;
                }
            }
        }
        return false;
    }

    /// <summary>Classify the descriptor at <paramref name="descriptorPath"/>. Read-only, and never throwing on a bad input.</summary>
    public static SystemImageReport Evaluate(string? descriptorPath)
    {
        if (string.IsNullOrWhiteSpace(descriptorPath))
        {
            return new SystemImageReport { Status = SystemImageStatus.NotConfigured, Detail = "systemImageIntake is unset" };
        }
        if (!File.Exists(descriptorPath))
        {
            return new SystemImageReport
            {
                Status = SystemImageStatus.DescriptorAbsent,
                PayloadPath = descriptorPath,
                Detail = "the intake step reads a descriptor written by a person or by tools/guest_image.py; neither has written this one",
            };
        }

        if (!TryReadBoundedDescriptorText(descriptorPath, out var text, out var readError))
        {
            return new SystemImageReport
            {
                Status = SystemImageStatus.MalformedDescriptor,
                PayloadPath = descriptorPath,
                Detail = readError,
            };
        }

        if (!SystemImageDescriptor.TryParse(text, out var descriptor, out var parseError))
        {
            return new SystemImageReport
            {
                Status = SystemImageStatus.MalformedDescriptor,
                PayloadPath = descriptorPath,
                Detail = parseError,
            };
        }

        var d = descriptor!;
        var report = new SystemImageReport
        {
            Identity = d.Identity,
            PayloadPath = d.PayloadPath,
            DeclaredSha256 = d.DeclaredSha256,
            DeclaredBytes = d.DeclaredBytes,
        };

        // The refusal is decided on the words in the descriptor, before any byte of the payload is opened.
        // Hashing first would make the refusal depend on the content it is refusing, which is how a guard
        // becomes a courtesy.
        if (IsRefusedIdentity(d.Identity, d.PayloadPath))
        {
            return report with
            {
                Status = SystemImageStatus.RefusedSource,
                Detail = $"identity '{d.Identity}' at {d.PayloadPath} names PS5 system software, which PC5 does "
                       + "not read, copy, hash or install from this path: the genuine system software is Sony's "
                       + "and is obtained from Sony",
            };
        }

        if (Directory.Exists(d.PayloadPath))
        {
            // A directory is not a missing file, and reporting it as one sends the reader to the wrong place.
            // It also gives `PayloadUnreadable` a fixture that works on every host, which the catch below does
            // not: an IO error cannot be provoked portably, and a status no test reaches is a status that is
            // free to be wrong.
            return report with
            {
                Status = SystemImageStatus.PayloadUnreadable,
                Detail = "the payload path is a directory, not a file",
            };
        }
        if (!File.Exists(d.PayloadPath))
        {
            return report with { Status = SystemImageStatus.PayloadAbsent, Detail = d.PayloadPath };
        }

        LfsPointer? pointer;
        try
        {
            pointer = ReadBoundedPointer(d.PayloadPath);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return report with { Status = SystemImageStatus.PayloadUnreadable, Detail = e.GetType().Name };
        }

        if (pointer is not null)
        {
            return report with
            {
                Status = SystemImageStatus.PointerOnly,
                DeclaredBytes = pointer.Size,
                Detail = pointer.Sha256Oid,
            };
        }

        string computed;
        long read;
        try
        {
            (computed, read) = DigestOf(d.PayloadPath);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return report with { Status = SystemImageStatus.PayloadUnreadable, Detail = e.GetType().Name };
        }

        if (d.DeclaredBytes >= 0 && read != d.DeclaredBytes)
        {
            return report with
            {
                Status = SystemImageStatus.SizeMismatch,
                ComputedSha256 = computed,
                ReadBytes = read,
            };
        }
        if (!string.Equals(computed, d.DeclaredSha256, StringComparison.OrdinalIgnoreCase))
        {
            return report with
            {
                Status = SystemImageStatus.IdentityMismatch,
                ComputedSha256 = computed,
                ReadBytes = read,
            };
        }
        return report with { Status = SystemImageStatus.Verified, ComputedSha256 = computed, ReadBytes = read };
    }

    /// <summary>Read a small descriptor through one bounded handle so a replaced/growing file cannot trigger an unbounded text allocation.</summary>
    private static bool TryReadBoundedDescriptorText(string path, out string text, out string? error)
    {
        text = string.Empty;
        error = null;
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            var length = stream.Length;
            if (length > DescriptorTextLimit)
            {
                error = $"descriptor exceeds the {DescriptorTextLimit}-byte limit ({length} bytes)";
                return false;
            }

            var bytes = new byte[checked((int)length)];
            var read = 0;
            while (read < bytes.Length)
            {
                var count = stream.Read(bytes, read, bytes.Length - read);
                if (count == 0)
                {
                    error = $"descriptor changed during bounded read: expected {bytes.Length} bytes, read {read}";
                    return false;
                }

                read += count;
            }

            if (stream.ReadByte() != -1 || stream.Length != length)
            {
                error = "descriptor changed during bounded read";
                return false;
            }

            using var buffer = new MemoryStream(bytes, writable: false);
            using var reader = new StreamReader(buffer, Encoding.UTF8, detectEncodingFromByteOrderMarks: true);
            text = reader.ReadToEnd();
            return true;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            error = $"descriptor could not be read: {exception.GetType().Name}";
            return false;
        }
    }

    /// <summary>
    /// Read only the maximum pointer-text prefix when the complete file is small enough to be a pointer.
    /// System images can be gigabytes: calling <see cref="File.ReadAllText(string)"/> on an ordinary payload
    /// before hashing it would allocate the entire image as a string, just to discover that its first line is not
    /// an LFS pointer. The shared pointer-text ceiling keeps that classification bounded; ordinary payloads go
    /// straight to the streaming digest below.
    /// </summary>
    private static LfsPointer? ReadBoundedPointer(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        var length = stream.Length;
        if (length > PupContainer.PointerTextLimit)
        {
            return null;
        }

        var bytes = new byte[checked((int)length)];
        var read = 0;
        while (read < bytes.Length)
        {
            var count = stream.Read(bytes, read, bytes.Length - read);
            if (count == 0)
            {
                throw new IOException($"payload changed during bounded pointer read: expected {bytes.Length} bytes, read {read}");
            }

            read += count;
        }

        using var buffer = new MemoryStream(bytes, writable: false);
        using var reader = new StreamReader(buffer, Encoding.UTF8, detectEncodingFromByteOrderMarks: true);
        return LfsPointer.TryParse(reader.ReadToEnd(), out var pointer, out _) ? pointer : null;
    }

    /// <summary>
    /// The payload's SHA-256 and length, streamed. Public so that the "after" half of a before/after check
    /// can be taken with the same code as the "before" half — two sentences about a file that are produced
    /// by one implementation cannot drift apart in wording, which is the drift this record keeps meeting.
    /// </summary>
    public static (string Sha256, long Bytes) DigestOf(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var sha = SHA256.Create();
        var hash = sha.ComputeHash(stream);
        return (Convert.ToHexString(hash).ToLowerInvariant(), stream.Length);
    }

    /// <summary>The failure a caller throws when it treats an unverified intake as if it were one.</summary>
    public static Pc5Exception Refusal(SystemImageReport report) => new(
        Pc5ErrorCategory.BlockedOnInput,
        $"system image intake did not verify: {report.Status}",
        "point systemImageIntake at a descriptor whose payload matches the identity and size it declares; "
        + "PC5 will not prepare storage from a file it cannot identify, and will not accept PS5 system "
        + "software as input at all");
}
