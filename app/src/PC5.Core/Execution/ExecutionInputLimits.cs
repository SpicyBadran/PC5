namespace Pc5.Core.Execution;

/// <summary>Single source of truth for untrusted or externally produced inputs read by the guest runner.</summary>
public static class ExecutionInputLimits
{
    /// <summary>Maximum UTF-8 byte length of one guest-evidence.json record (1 MiB).</summary>
    public const int GuestRecordMaxBytes = 1_048_576;

    /// <summary>Maximum serial-log tail retained while polling (256 KiB); older bytes are not rescanned.</summary>
    public const int SerialTailMaxBytes = 262_144;

    /// <summary>Maximum characters captured from either redirected emulator diagnostic stream (8 Ki characters each).</summary>
    public const int DiagnosticOutputMaxCharactersPerStream = 8_192;

    /// <summary>Maximum first-line version banner retained in status and log evidence.</summary>
    public const int EmulatorVersionBannerMaxCharacters = 512;

    /// <summary>Maximum characters of one serial line copied into a failure detail.</summary>
    public const int DiagnosticLineMaxCharacters = 512;

    /// <summary>Maximum time for the emulator's --version probe before it is killed and refused.</summary>
    public static readonly TimeSpan EmulatorVersionProbeTimeout = TimeSpan.FromSeconds(5);

    /// <summary>Maximum wait after killing an over-limit, timed-out, or cancelled version probe.</summary>
    public static readonly TimeSpan EmulatorVersionKillGrace = TimeSpan.FromSeconds(1);
}

internal readonly record struct BoundedTextCaptureResult(string Text, bool ExceededLimit);

/// <summary>Reads no more than the configured character limit plus one detection character.</summary>
internal static class BoundedTextCaptureReader
{
    public static async Task<BoundedTextCaptureResult> ReadAsync(
        TextReader reader,
        int maximumCharacters,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(reader);
        if (maximumCharacters < 0)
        {
            throw new ArgumentOutOfRangeException(nameof(maximumCharacters));
        }

        var text = new System.Text.StringBuilder(Math.Min(maximumCharacters, 1_024));
        var buffer = new char[Math.Min(Math.Max(maximumCharacters, 1), 1_024)];
        while (true)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var remainingIncludingProbe = maximumCharacters - text.Length + 1;
            var requested = Math.Min(buffer.Length, remainingIncludingProbe);
            var read = await reader.ReadAsync(buffer.AsMemory(0, requested), cancellationToken).ConfigureAwait(false);
            if (read == 0)
            {
                return new BoundedTextCaptureResult(text.ToString(), ExceededLimit: false);
            }

            var accepted = Math.Min(read, maximumCharacters - text.Length);
            if (accepted > 0)
            {
                text.Append(buffer, 0, accepted);
            }

            if (accepted != read)
            {
                return new BoundedTextCaptureResult(text.ToString(), ExceededLimit: true);
            }
        }
    }
}
