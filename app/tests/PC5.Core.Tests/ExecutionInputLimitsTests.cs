using Pc5.Core.Execution;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class ExecutionInputLimitsTests
{
    [Fact]
    public async Task DiagnosticCaptureAcceptsTheLimitAndDetectsOneCharacterOverWithoutRetainingIt()
    {
        var maximum = ExecutionInputLimits.DiagnosticOutputMaxCharactersPerStream;

        var exact = await BoundedTextCaptureReader.ReadAsync(
            new StringReader(new string('x', maximum)), maximum, CancellationToken.None);
        Assert.False(exact.ExceededLimit);
        Assert.Equal(maximum, exact.Text.Length);

        var over = await BoundedTextCaptureReader.ReadAsync(
            new StringReader(new string('x', maximum + 1)), maximum, CancellationToken.None);
        Assert.True(over.ExceededLimit);
        Assert.Equal(maximum, over.Text.Length);
    }

    [Fact]
    public async Task DiagnosticCaptureCancelsAReaderThatDoesNotProduceOutput()
    {
        var reader = new BlockingTextReader();
        using var cancellation = new CancellationTokenSource();
        var read = BoundedTextCaptureReader.ReadAsync(reader, 64, cancellation.Token);
        await reader.ReadStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));

        cancellation.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await read);
    }

    private sealed class BlockingTextReader : TextReader
    {
        public TaskCompletionSource<bool> ReadStarted { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public override async ValueTask<int> ReadAsync(Memory<char> buffer, CancellationToken cancellationToken = default)
        {
            ReadStarted.TrySetResult(true);
            await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken);
            return 0;
        }
    }
}
