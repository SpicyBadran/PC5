using System.Security.Cryptography;

namespace Pc5.Core.Firmware;

/// <summary>
/// How PC5 can honestly describe a firmware artifact it has been pointed at.
///
/// The first three cases are the interesting ones, because the repository's own
/// `PS5UPDATE.PUP` is <see cref="PointerOnly"/>: a 135-byte Git LFS pointer naming an
/// object the store does not hold. Reporting that as "firmware present" is the exact
/// mistake this type exists to make impossible.
/// </summary>
public enum FirmwareArtifactStatus
{
    /// <summary>No file at the configured path.</summary>
    Absent,

    /// <summary>The file is a Git LFS pointer; the payload it names is not here.</summary>
    PointerOnly,

    /// <summary>A payload exists but could not be fully read (permissions, sharing, IO error).</summary>
    Unreadable,

    /// <summary>A payload was hashed, with no declaration supplied to compare it against.</summary>
    PresentUncompared,

    /// <summary>A payload is present, but this caller or the hash ceiling did not request a full-file digest.</summary>
    PresentHashNotComputed,

    /// <summary>A payload was hashed; its digest is not the object id the declaration names.</summary>
    PresentHashDiffers,

    /// <summary>The digest matches, but the payload byte count differs from the declaration.</summary>
    PresentSizeDiffers,

    /// <summary>A payload's digest and byte count match the supplied declaration.</summary>
    PresentHashMatches,
}

/// <summary>A parsed Git LFS pointer (the text a pointer file contains).</summary>
public sealed record LfsPointer(string Sha256Oid, long Size, string? RepeatedFields = null)
{
    public const string VersionLine = "version https://git-lfs.github.com/spec/v1";

    /// <summary>
    /// Parse the pointer grammar and nothing else: a version line, an `oid sha256:` of 64
    /// hex digits, and a decimal `size`. A file that merely mentions those words is not a
    /// pointer, so both the leading marker and the exact field shapes are required.
    ///
    /// Field *order* is tolerated — see <c>PupContainer.IsExactPointerText</c>, which is the strict
    /// reading a verdict needs — but a self-contradicting pointer is not tolerated at all: two
    /// `oid sha256:` lines naming different objects, or two `size` lines disagreeing, is a refusal with a
    /// reason, never a last-line-wins reading. Python's `pup_format.parse_pointer` refuses the same file
    /// because its anchored pattern cannot match it, and a reader that disagreed about what a pointer *is*
    /// is the drift this pair of readers keeps being audited for.
    /// </summary>
    public static bool TryParse(string text, out LfsPointer? pointer, out string? error)
    {
        pointer = null;
        error = null;

        var lines = (text ?? string.Empty).Replace("\r\n", "\n").Split('\n');
        if (lines.Length == 0 || !lines[0].TrimEnd().Equals(VersionLine, StringComparison.Ordinal))
        {
            error = "first line is not the git-lfs pointer version line";
            return false;
        }

        // The loop is deliberately order-tolerant, but tolerant is not the same as silent. A pointer that
        // declares two different objects — or two different sizes — is not a pointer with a preferred
        // reading, it is a contradiction, and taking the last line because that is what an accumulator does
        // would let the same bytes be `not-a-pup` to one reader and a verified-looking declaration to this
        // one. So a repeated field is kept: identical repetitions parse, and are reported in
        // <see cref="LfsPointer.RepeatedFields"/>, because a file that repeats a line is a file somebody
        // wrote by hand.
        string? oid = null;
        long size = -1;
        var repeated = new List<string>();
        foreach (var raw in lines.Skip(1))
        {
            var line = raw.Trim();
            if (line.StartsWith("oid sha256:", StringComparison.Ordinal))
            {
                var declared = line["oid sha256:".Length..].Trim();
                if (oid is not null && !oid.Equals(declared, StringComparison.OrdinalIgnoreCase))
                {
                    error = $"the pointer declares two different objects: `{oid}` and `{declared}`";
                    return false;
                }

                if (oid is not null && !repeated.Contains("oid", StringComparer.Ordinal))
                {
                    repeated.Add("oid");
                }

                oid = declared;
            }
            else if (line.StartsWith("size ", StringComparison.Ordinal))
            {
                var digits = line["size ".Length..].Trim();
                if (!long.TryParse(digits, out var declaredSize))
                {
                    error = $"size is not a decimal integer: {line}";
                    return false;
                }

                if (size >= 0 && declaredSize != size)
                {
                    error = $"the pointer declares two sizes: {size} and {declaredSize}";
                    return false;
                }

                if (size >= 0 && !repeated.Contains("size", StringComparer.Ordinal))
                {
                    repeated.Add("size");
                }

                size = declaredSize;
            }
        }

        if (oid is null)
        {
            error = "no 'oid sha256:' line";
            return false;
        }

        if (oid.Length != 64 || !oid.All(Uri.IsHexDigit))
        {
            error = $"sha256 oid is not 64 hex digits (found {oid.Length} characters)";
            return false;
        }

        if (size < 0)
        {
            error = "no 'size <bytes>' line";
            return false;
        }

        pointer = new LfsPointer(oid.ToLowerInvariant(), size,
            repeated.Count > 0 ? string.Join(",", repeated) : null);
        return true;
    }

    public override string ToString() => $"sha256:{Sha256Oid} size={Size}";
}

/// <summary>What a firmware probe established, and what it refused to conclude.</summary>
public sealed record FirmwareArtifactReport
{
    public required string Path { get; init; }
    public required FirmwareArtifactStatus Status { get; init; }
    public string? Detail { get; init; }

    /// <summary>Bytes PC5 actually read. This may be a bounded prefix when no full hash was computed.</summary>
    public long? ReadBytes { get; init; }

    /// <summary>Length reported by the opened file handle; for pointer text, the pointer's own length.</summary>
    public long? FileLengthBytes { get; init; }

    /// <summary>Full-file hash ceiling when hashing was refused because the payload is too large.</summary>
    public long? HashCeilingBytes { get; init; }

    /// <summary>The size the pointer declares, when this is a pointer. Not a measurement of payload.</summary>
    public long? DeclaredPayloadBytes { get; init; }

    /// <summary>Whether a complete payload read matched the declared size; null when no such comparison occurred.</summary>
    public bool? DeclaredSizeMatches { get; init; }

    public string? ComputedSha256 { get; init; }
    public string? DeclaredSha256 { get; init; }

    /// <summary>The first four bytes, for the `SLB2` container marker public reports describe.</summary>
    public string? ContainerMagic { get; init; }

    /// <summary>What this report does not establish. Always present.</summary>
    public required string NotProven { get; init; }

    public bool DeclaresGenuineFirmware => false;

    public string ToText()
    {
        var lines = new List<string>
        {
            $"path            : {Path}",
            $"status          : {Status}",
        };
        if (Detail is not null) lines.Add($"detail          : {Detail}");
        if (ReadBytes is { } read) lines.Add($"bytes read      : {read}");
        if (FileLengthBytes is { } length) lines.Add($"file length     : {length}");
        if (HashCeilingBytes is { } ceiling) lines.Add($"hash ceiling    : {ceiling}");
        if (DeclaredPayloadBytes is { } declared)
        {
            lines.Add($"declared payload: {declared} bytes (a pointer's claim, not a measurement)");
        }

        if (DeclaredSizeMatches is { } sizeMatches)
        {
            lines.Add($"declared size   : {(sizeMatches ? "matches" : "differs from")} the measured payload");
        }

        if (ComputedSha256 is not null) lines.Add($"sha256          : {ComputedSha256}");
        if (DeclaredSha256 is not null) lines.Add($"declared oid    : {DeclaredSha256}");
        if (ContainerMagic is not null) lines.Add($"container magic : {ContainerMagic}");
        lines.Add($"not proven      : {NotProven}");
        lines.Add("A PUP is a system-software package. It is not a bootable image on its own,");
        lines.Add("and nothing here indicates that any component inside it can be executed.");
        return string.Join(Environment.NewLine, lines);
    }
}

/// <summary>
/// The integrity side of PC5's firmware research: identify, hash, and state limits.
/// It parses structure and computes digests. It never decrypts, never modifies, never
/// copies a package into the repository, and never infers a version from a file size.
/// </summary>
public static class FirmwareArtifactProbe
{
    /// <summary>The largest complete file this probe hashes; shared with the container integrity reader.</summary>
    public const long MaxHashBytes = PupContainer.MaxHashBytes;

    /// <summary>The SLB2 outer-container marker public reports describe.</summary>
    public static readonly ReadOnlyMemory<byte> Slb2Magic = new byte[] { 0x53, 0x4C, 0x42, 0x32 };

    /// <summary>
    /// Describe the file at <paramref name="path"/> and, when supplied, compare it with the expected
    /// declaration. A full-file digest is computed only when the file fits <see cref="MaxHashBytes"/>.
    /// </summary>
    public static FirmwareArtifactReport Describe(string? path, LfsPointer? declared = null)
    {
        if (declared is not null && !IsValidExpectedDeclaration(declared))
        {
            throw new ArgumentException(
                "the expected LFS object must have a 64-digit SHA-256 oid and a non-negative size",
                nameof(declared));
        }

        return DescribeCore(path, declared, computePayloadHash: true);
    }

    /// <summary>
    /// Classify whether the configured path is absent, pointer text, unreadable, or present without hashing a
    /// payload. Intended for the app's presence-only row; configured digest and size expectations belong to the
    /// separate, bounded <see cref="PupContainer.VerifyIntegrity"/> finding.
    /// </summary>
    public static FirmwareArtifactReport DescribePresence(string? path) =>
        DescribeCore(path, declared: null, computePayloadHash: false);

    private static FirmwareArtifactReport DescribeCore(string? path, LfsPointer? declared, bool computePayloadHash)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return new FirmwareArtifactReport
            {
                Path = "(not configured)",
                Status = FirmwareArtifactStatus.Absent,
                Detail = "no firmware path is configured in PC5's settings",
                NotProven = "that any package exists, or that one would be usable",
            };
        }

        const int ReadBufferSize = 81920;
        var prefix = new byte[PupContainer.PointerTextLimit];
        var prefixLength = 0;
        long fileLength;
        try
        {
            // One read handle supplies the prefix, pointer verdict, file length and (when allowed) the digest.
            // The UI's presence-only path stops after the prefix; it must not hash a 1.4 GB package just to
            // redraw a row whose configured comparison is reported separately.
            using var read = File.OpenRead(path);
            fileLength = read.Length;
            var prefixTarget = checked((int)Math.Min(fileLength, (long)prefix.Length));
            while (prefixLength < prefixTarget)
            {
                var count = read.Read(prefix, prefixLength, prefixTarget - prefixLength);
                if (count == 0)
                {
                    break;
                }

                prefixLength += count;
            }

            if (prefixLength != prefixTarget)
            {
                return new FirmwareArtifactReport
                {
                    Path = path,
                    Status = FirmwareArtifactStatus.Unreadable,
                    Detail = $"the opened file reported {fileLength} bytes but yielded only {prefixLength} prefix bytes",
                    ReadBytes = prefixLength,
                    FileLengthBytes = fileLength,
                    NotProven = "anything requiring a complete read: a complete file read was not established",
                };
            }

            if (fileLength <= PupContainer.PointerTextLimit)
            {
                using var pointerBytes = new MemoryStream(prefix, 0, prefixLength, writable: false);
                using var reader = new StreamReader(pointerBytes, System.Text.Encoding.UTF8,
                    detectEncodingFromByteOrderMarks: true);
                var text = reader.ReadToEnd();
                if (LfsPointer.TryParse(text, out var pointer, out _) && pointer is not null)
                {
                    var matchesDeclared = declared is null
                        || (string.Equals(pointer.Sha256Oid, declared.Sha256Oid, StringComparison.OrdinalIgnoreCase)
                            && pointer.Size == declared.Size);
                    return new FirmwareArtifactReport
                    {
                        Path = path,
                        Status = FirmwareArtifactStatus.PointerOnly,
                        Detail = matchesDeclared
                            ? "a Git LFS pointer naming an object that is not present here"
                            : $"a Git LFS pointer that does not match the repository's declared object ({declared})",
                        ReadBytes = prefixLength,
                        FileLengthBytes = fileLength,
                        DeclaredPayloadBytes = pointer.Size,
                        DeclaredSha256 = pointer.Sha256Oid,
                        NotProven = "that the named object exists in any store, or that it could ever be retrieved",
                    };
                }
            }

            var magic = prefixLength >= Slb2Magic.Length
                ? System.Text.Encoding.ASCII.GetString(prefix, 0, Slb2Magic.Length)
                : null;
            var looksLikeSlb2 = magic is not null && magic == "SLB2";
            if (!computePayloadHash || fileLength > MaxHashBytes)
            {
                var detail = !computePayloadHash
                    ? "a file is present; this presence-only probe read a bounded prefix and did not compute a full-file digest"
                    : $"the file is {fileLength} bytes and the hash ceiling is {MaxHashBytes} bytes; "
                        + "a full-file digest was not computed";
                return new FirmwareArtifactReport
                {
                    Path = path,
                    Status = FirmwareArtifactStatus.PresentHashNotComputed,
                    Detail = detail,
                    ReadBytes = prefixLength,
                    FileLengthBytes = fileLength,
                    HashCeilingBytes = computePayloadHash ? MaxHashBytes : null,
                    DeclaredPayloadBytes = declared?.Size,
                    DeclaredSha256 = declared?.Sha256Oid,
                    ContainerMagic = magic ?? $"(short: {prefixLength} bytes)",
                    NotProven = computePayloadHash
                        ? "that this file matches the expected digest or size; the full file was not hashed"
                        : "that any expected digest matches this file; this presence-only finding did not hash it",
                };
            }

            read.Position = 0;
            var buffer = new byte[ReadBufferSize];
            long readBytes = 0;
            using var hasher = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            while (readBytes < fileLength)
            {
                var requested = checked((int)Math.Min(buffer.Length, fileLength - readBytes));
                var count = read.Read(buffer, 0, requested);
                if (count == 0)
                {
                    break;
                }

                hasher.AppendData(buffer, 0, count);
                readBytes = checked(readBytes + count);
            }

            if (readBytes != fileLength || read.Length != fileLength)
            {
                return new FirmwareArtifactReport
                {
                    Path = path,
                    Status = FirmwareArtifactStatus.Unreadable,
                    Detail = $"the opened file changed or yielded {readBytes} of its initially reported "
                        + $"{fileLength} bytes; no complete digest comparison was made",
                    ReadBytes = readBytes,
                    FileLengthBytes = fileLength,
                    NotProven = "anything requiring a complete read: a complete file read was not established",
                };
            }

            var sha256 = Convert.ToHexString(hasher.GetHashAndReset()).ToLowerInvariant();
            var hashMatches = declared is not null
                && string.Equals(sha256, declared.Sha256Oid, StringComparison.OrdinalIgnoreCase);
            bool? sizeMatches = declared is null ? null : readBytes == declared.Size;
            var status = declared is null
                ? FirmwareArtifactStatus.PresentUncompared
                : !hashMatches
                    ? FirmwareArtifactStatus.PresentHashDiffers
                    : sizeMatches is false
                        ? FirmwareArtifactStatus.PresentSizeDiffers
                        : FirmwareArtifactStatus.PresentHashMatches;

            return new FirmwareArtifactReport
            {
                Path = path,
                Status = status,
                Detail = status switch
                {
                    FirmwareArtifactStatus.PresentHashDiffers => sizeMatches is false
                        ? $"the measured digest differs from the declaration, and {readBytes} bytes were read while "
                            + $"the declared payload size is {declared!.Size}; treat this as an unrelated file"
                        : "the measured digest differs from the object id the declaration names; treat this as an unrelated file",
                    FirmwareArtifactStatus.PresentSizeDiffers =>
                        $"the measured digest matches the declaration, but the payload has {readBytes} bytes and "
                            + $"the declaration says {declared!.Size}; the declared object is not established",
                    FirmwareArtifactStatus.PresentHashMatches =>
                        $"the measured digest and {readBytes} payload bytes match the declaration; the outer container marker is "
                            + (looksLikeSlb2 ? "SLB2" : magic ?? "unreadable"),
                    FirmwareArtifactStatus.PresentUncompared =>
                        $"a payload was read and hashed; no declaration was supplied to compare it against; "
                            + $"the outer container marker is {(looksLikeSlb2 ? "SLB2" : magic ?? "unreadable")}",
                    _ => $"a payload was read and hashed; the outer container marker is {(looksLikeSlb2 ? "SLB2" : magic ?? "unreadable")}",
                },
                ReadBytes = readBytes,
                FileLengthBytes = fileLength,
                ComputedSha256 = sha256,
                DeclaredSha256 = declared?.Sha256Oid,
                DeclaredPayloadBytes = declared?.Size,
                DeclaredSizeMatches = sizeMatches,
                ContainerMagic = magic ?? $"(short: {prefixLength} bytes)",
                NotProven = "package version, completeness, authenticity, or that anything inside it can execute",
            };
        }
        catch (FileNotFoundException)
        {
            return new FirmwareArtifactReport
            {
                Path = path,
                Status = FirmwareArtifactStatus.Absent,
                Detail = "no file at the configured path",
                NotProven = "that the package is anywhere reachable, or that it exists at all",
            };
        }
        catch (DirectoryNotFoundException)
        {
            return new FirmwareArtifactReport
            {
                Path = path,
                Status = FirmwareArtifactStatus.Absent,
                Detail = "no file at the configured path",
                NotProven = "that the package is anywhere reachable, or that it exists at all",
            };
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                             or ArgumentException or NotSupportedException
                                             or System.Security.SecurityException)
        {
            return new FirmwareArtifactReport
            {
                Path = path,
                Status = FirmwareArtifactStatus.Unreadable,
                Detail = exception.Message,
                NotProven = "anything requiring a complete read: a complete file read was not established",
            };
        }
    }

    private static bool IsValidExpectedDeclaration(LfsPointer declared)
    {
        var oid = declared.Sha256Oid;
        return declared.Size >= 0 && oid is { Length: 64 } && oid.All(Uri.IsHexDigit);
    }
}
