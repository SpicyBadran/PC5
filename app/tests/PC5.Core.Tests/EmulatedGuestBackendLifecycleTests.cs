using Pc5.Core.Errors;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Xunit;

namespace Pc5.Core.Tests;

public sealed partial class EmulatedGuestBackendTests
{
    [Fact]
    public async Task TheSameEmulatorBackendCanOwnMoreThanOneCompleteGuestLifecycle()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out var machine, guestWrites: Marker);
        var configuration = Config(image);

        for (var attempt = 0; attempt < 2; attempt++)
        {
            await backend.InitializeAsync(configuration);
            await backend.StartAsync();
            Assert.Equal(ExecutionState.Running, machine.Current);
            await backend.StopAsync();
            Assert.Equal(ExecutionState.Stopped, machine.Current);
        }

        Assert.Equal(ExecutionState.Stopped, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task AFailedReinitializationDoesNotLeakThePreviousLifecycleEvidence()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out var machine, guestWrites: Marker, monitorOnStdin: true);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();
        await backend.StopAsync();

        var previous = await backend.GetStatusAsync();
        Assert.Contains("completion observed at", previous.Detail, StringComparison.Ordinal);
        Assert.Contains("emulator honoured its monitor and exited", previous.Detail, StringComparison.Ordinal);

        var missingImage = image with { Path = Path.Combine(directory, "missing-retry-image.iso") };
        await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.InitializeAsync(Config(missingImage)));

        var retry = await backend.GetStatusAsync();
        Assert.Null(backend.Completion);
        Assert.Equal(ExecutionState.Blocked, machine.Current);
        Assert.Equal(ExecutionState.Blocked, retry.State);
        Assert.Contains("completion not observed in", retry.Detail, StringComparison.Ordinal);
        Assert.Contains("shutdown has not been requested", retry.Detail, StringComparison.Ordinal);
        Assert.DoesNotContain("emulator honoured its monitor and exited", retry.Detail, StringComparison.Ordinal);
    }
}
