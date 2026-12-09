using Pc5.Core.Configuration;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Xunit;

namespace Pc5.Core.Tests;

public sealed class GuestEngineFactoryTests
{
    [Fact]
    public void ProductionCompositionReportsItsFixedImplementationAndDoesNotAliasQemuOvmf()
    {
        var log = new MemoryLog();
        var (engine, plan, load) = GuestEngineFactory.Compose(
            log,
            new Pc5Settings
            {
                Backend = "QEMU-GENERIC-GUEST",
                GuestImageRecord = "missing-guest-evidence.json",
            },
            new ExecutionStateMachine());

        Assert.IsType<EmulatedGuestBackend>(engine);
        Assert.Equal("qemu-generic-guest", GuestEngineFactory.BackendId);
        Assert.Equal(GuestEngineFactory.BackendId, engine.Id);
        Assert.Equal(EvidenceLevel.GenericGuest, engine.MaximumEvidenceLevel);
        Assert.Null(plan);
        Assert.NotNull(load);
        Assert.False(load.Succeeded);

        var (unrecognized, unrecognizedPlan, unrecognizedLoad) = GuestEngineFactory.Compose(
            log,
            new Pc5Settings { Backend = "qemu-ovmf" },
            new ExecutionStateMachine());

        var unsupported = Assert.IsType<UnsupportedBackend>(unrecognized);
        Assert.Equal("qemu-ovmf", unsupported.RequestedBackendId);
        Assert.Equal("unsupported:qemu-ovmf", unsupported.Id);
        Assert.Null(unrecognizedPlan);
        Assert.Null(unrecognizedLoad);
    }
}
