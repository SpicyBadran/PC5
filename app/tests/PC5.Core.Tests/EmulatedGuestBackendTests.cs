using System.Security.Cryptography;
using System.Text;
using Pc5.Core.Errors;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// The rule E2 turns on, tested from both sides: an emulator process starting is not a boot, a
/// host-side file is not a signal, and the only path to
/// <see cref="EvidenceLevel.GenericGuest"/> is a generic guest writing its own completion line while
/// the lifecycle is running. The mirror-image cases are here too — a PC5-authored workload that boots
/// perfectly stays E1, and a guest that dies, hangs, is missing, or is corrupt is refused before it
/// can be described as anything.
///
/// The fake launcher below writes into the same serial file the real one would hand to the
/// emulator, so the backend is tested against the *stream*, not against a flag it could set itself.
/// </summary>
public sealed partial class EmulatedGuestBackendTests : IDisposable
{
    private const string Marker = "PC5-GUEST-BOOT-COMPLETE";

    private readonly string directory;

    public EmulatedGuestBackendTests()
    {
        directory = Path.Combine(Path.GetTempPath(), "pc5-guest-tests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
    }

    public void Dispose()
    {
        try
        {
            Directory.Delete(directory, recursive: true);
        }
        catch (IOException)
        {
            // A leftover temp directory is not a test failure, and this suite must not depend on it.
        }
    }

    // ---------------------------------------------------------------- the promotion rule

    [Fact]
    public async Task AGenericGuestThatWritesItsOwnLineEarnsE2AndSaysWhatItIsNot()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out var machine, guestWrites: Marker + " after 3s of boot");
        await backend.ProbeAsync();
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();

        var status = await backend.GetStatusAsync();

        Assert.Equal(ExecutionState.Running, status.State);
        Assert.Equal(GuestKind.GenericGuest, status.Guest);
        Assert.Equal(EvidenceLevel.GenericGuest, status.Level);
        Assert.Equal($"a generic guest ran under {backend.Id}; this is not PS5 execution", status.AllowableClaim());
        Assert.Equal(ExecutionState.Running, machine.Current);

        // The evidence, not just the verdict: the whole guest line and when it appeared.
        var completion = backend.Completion!;
        Assert.Equal(Marker, completion.Marker);
        Assert.Contains("after 3s of boot", completion.ObservedLine, StringComparison.Ordinal);
        Assert.Equal("serial", completion.Source);
        Assert.True(completion.AtUtc <= DateTimeOffset.UtcNow);
        Assert.Contains(backend.EmulatorVersion!, status.Detail, StringComparison.Ordinal);
    }

    [Fact]
    public async Task AWorkloadThatBootsPerfectlyIsStillNotAGuest()
    {
        var image = await WriteImageAsync(GuestKind.TestWorkload);
        var backend = Backend(out _, guestWrites: Marker);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();

        var status = await backend.GetStatusAsync();

        Assert.Equal(ExecutionState.Running, status.State);
        Assert.Equal(GuestKind.TestWorkload, status.Guest);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, status.Level);
        Assert.DoesNotContain("a generic guest ran", status.AllowableClaim(), StringComparison.Ordinal);
        Assert.Equal("the PC5 application exists; no guest has been started", status.AllowableClaim());
    }

    [Fact]
    public async Task StartingTheEmulatorAloneIsNotABoot()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        // The process is alive and the file holds boot chatter, but the guest has said nothing that
        // completes it: this is the case a `booted = true` shortcut would have silently passed.
        var backend = Backend(out var machine, guestWrites: "SeaBIOS want to boot from CD");
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(40)));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Equal(Pc5ErrorCategory.Capability, failure.Category);
        Assert.Contains("within", failure.Message, StringComparison.Ordinal);
        Assert.Contains("PC5-GUEST-BOOT-COMPLETE", failure.Message, StringComparison.Ordinal);
        Assert.Contains("SeaBIOS want to boot from CD", failure.Message, StringComparison.Ordinal);
        var status = await backend.GetStatusAsync();
        Assert.Equal(EvidenceLevel.ApplicationBuilds, status.Level);
        Assert.Equal(GuestKind.None, status.Guest);
        Assert.Null(backend.Completion);
    }

    [Fact]
    public async Task ASerialFileLeftByAnEarlierRunCannotLaunderThisOne()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var serial = Path.Combine(directory, "serial.log");
        // A previous run's marker sitting in the file is the cheapest way for a backend to "boot" a
        // guest that never ran, so initialization clears the log and this test holds it to that.
        await File.WriteAllTextAsync(serial, Marker + " left by a previous run\n");
        var backend = Backend(out var machine, guestWrites: null, serialPath: serial);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(40)));

        Assert.DoesNotContain(Marker, await File.ReadAllTextAsync(serial), StringComparison.Ordinal);
        await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());
        Assert.NotEqual(ExecutionState.Running, machine.Current);
        Assert.Null(backend.Completion);
    }

    // ---------------------------------------------------------------- identity and integrity of the image

    [Fact]
    public async Task ABackendCannotRenameItsConcreteImplementationWithAnOptionsId()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options() with { BackendId = "qemu-ovmf" }, launcher);
        var configuration = Config(image) with { BackendId = "qemu-ovmf" };

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () =>
            await backend.InitializeAsync(configuration));

        Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
        Assert.Contains(GuestEngineFactory.BackendId, failure.Message, StringComparison.Ordinal);
        Assert.Equal(ExecutionState.Failed, (await backend.GetStatusAsync()).State);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task AConfigurationCannotNameADifferentBackendThanTheOneTheFactorySelected()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);
        var configuration = Config(image) with { BackendId = "qemu-ovmf" };

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () =>
            await backend.InitializeAsync(configuration));

        Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
        Assert.Contains("requested id `qemu-ovmf`", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task SerialPollingKeepsOnlyTheConfiguredTailAtAndAboveItsByteLimit()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var maximum = ExecutionInputLimits.SerialTailMaxBytes;
        foreach (var extra in new[] { 0, 1 })
        {
            var launcher = new FakeLauncher
            {
                Prefill = new string('x', maximum - Marker.Length - 2 + extra),
                GuestLine = Marker,
            };
            var backend = new EmulatedGuestBackend(Options(), launcher);
            await backend.InitializeAsync(Config(image));
            await backend.StartAsync();

            Assert.Equal(Marker, backend.Completion!.ObservedLine);
            var status = await backend.GetStatusAsync();
            Assert.Equal(extra == 1,
                status.Detail.Contains($"only the last {maximum} bytes were read", StringComparison.Ordinal));
            await backend.StopAsync();
        }
    }

    [Fact]
    public async Task ADigestThatDisagreesStopsTheRunBeforeTheEmulatorStarts()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var tampered = image with { Sha256 = new string('a', 64) };
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.InitializeAsync(Config(tampered)));

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("hashes to", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ASizeThatDisagreesStopsTheRunAndNamesBothNumbers()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var tampered = image with { SizeBytes = image.SizeBytes + 4096 };
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.InitializeAsync(Config(tampered)));

        Assert.Contains("bytes", failure.Message, StringComparison.Ordinal);
        Assert.True(launcher.Started.Count == 0);
    }

    [Fact]
    public async Task AnInitramfsDigestThatDisagreesStopsTheRunBeforeTheEmulatorStarts()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var tampered = initramfs with { Sha256 = new string('a', 64) };
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () =>
            await backend.InitializeAsync(Config(image, guestInitramfs: tampered)));

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("initramfs hashes to", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ARecordedInitramfsThatIsMissingIsRefusedBeforeTheEmulatorStarts()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        File.Delete(initramfs.Path);
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () =>
            await backend.InitializeAsync(Config(image, guestInitramfs: initramfs)));

        Assert.Equal(Pc5ErrorCategory.BlockedOnInput, failure.Category);
        Assert.Contains("recorded initramfs is not present", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task AnInitramfsSubstitutedAfterInitializationIsRefusedBeforeTheEmulatorStarts()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var launcher = new FakeLauncher();
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments("-kernel", image.Path, "-initrd", initramfs.Path),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));
        var replacement = Encoding.UTF8.GetBytes(new string('X', checked((int)initramfs.SizeBytes)));
        await File.WriteAllBytesAsync(initramfs.Path, replacement);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("immediately before launch", failure.Message, StringComparison.Ordinal);
        Assert.Contains("hashes to", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task AnInitramfsChangedDuringArgumentCompositionIsRecheckedBeforeLaunch()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var launcher = new FakeLauncher();
        var replacement = Encoding.UTF8.GetBytes(new string('X', checked((int)initramfs.SizeBytes)));
        var options = Options() with
        {
            ArgumentBuilder = _ =>
            {
                File.WriteAllBytes(initramfs.Path, replacement);
                return RecordArguments("-kernel", image.Path, "-initrd", initramfs.Path);
            },
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("immediately before launch", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ARecordBackedLaunchRefusesArgumentsThatPointElsewhereThanTheVerifiedInitramfs()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var elsewhere = Path.Combine(directory, "other-initramfs.cpio.gz");
        var launcher = new FakeLauncher();
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments("-kernel", image.Path, "-initrd", elsewhere),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
        Assert.Contains("do not load the initramfs whose digest was verified", failure.Message,
            StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task AGuestImageSubstitutedAfterInitializationIsRefusedBeforeTheEmulatorStarts()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image));
        var replacement = Encoding.UTF8.GetBytes(new string('X', checked((int)image.SizeBytes)));
        await File.WriteAllBytesAsync(image.Path, replacement);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("immediately before launch", failure.Message, StringComparison.Ordinal);
        Assert.Contains("hashes to", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task AGuestImageChangedDuringArgumentCompositionIsRecheckedBeforeLaunch()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var launcher = new FakeLauncher();
        var replacement = Encoding.UTF8.GetBytes(new string('X', checked((int)image.SizeBytes)));
        var options = Options() with
        {
            ArgumentBuilder = _ =>
            {
                File.WriteAllBytes(image.Path, replacement);
                return RecordArguments("-kernel", image.Path, "-initrd", initramfs.Path);
            },
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("immediately before launch", failure.Message, StringComparison.Ordinal);
        Assert.Contains("hashes to", failure.Message, StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ARecordBackedLaunchRefusesArgumentsThatPointElsewhereThanTheVerifiedKernel()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var elsewhere = Path.Combine(directory, "other-kernel");
        var launcher = new FakeLauncher();
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments("-kernel", elsewhere, "-initrd", initramfs.Path),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
        Assert.Contains("do not load the kernel whose digest was verified", failure.Message,
            StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ARecordBackedLaunchRefusesAlternateKernelAndInitramfsSwitchesAfterVerifiedPairs()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var elsewhere = Path.Combine(directory, "joined-option-substitution");
        var argumentSets = new[]
        {
            new[] { "-kernel", image.Path, "-kernel=" + elsewhere, "-initrd", initramfs.Path },
            new[] { "-kernel", image.Path, "-initrd", initramfs.Path, "-initrd=" + elsewhere },
            new[] { "-kernel", image.Path, "--kernel=" + elsewhere, "-initrd", initramfs.Path },
            new[] { "-kernel", image.Path, "-initrd", initramfs.Path, "--initrd=" + elsewhere },
            new[] { "-kernel", image.Path, "--kernel", elsewhere, "-initrd", initramfs.Path },
            new[] { "-kernel", image.Path, "-initrd", initramfs.Path, "--initrd", elsewhere },
        };

        foreach (var arguments in argumentSets)
        {
            var launcher = new FakeLauncher();
            var backend = new EmulatedGuestBackend(Options() with
            {
                ArgumentBuilder = _ => RecordArguments(arguments),
            }, launcher);
            await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

            var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

            Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
            Assert.Contains("do not load the", failure.Message, StringComparison.Ordinal);
            Assert.Empty(launcher.Started);
        }
    }

    [Fact]
    public async Task ARecordBackedLaunchRefusesDuplicateKernelSwitchesEvenWhenBothNameTheVerifiedFile()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var launcher = new FakeLauncher();
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments(
                "-kernel", image.Path,
                "-kernel", image.Path,
                "-initrd", initramfs.Path),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
        Assert.Contains("do not load the kernel whose digest was verified", failure.Message,
            StringComparison.Ordinal);
        Assert.Empty(launcher.Started);
    }

    [Fact]
    public async Task ARecordBackedLaunchRefusesAnUnsupportedProfileOrAnyQemuProfileOverride()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        var imageArguments = new[] { "-kernel", image.Path, "-initrd", initramfs.Path };
        string[] WithProfile(params string[] profile) => profile.Concat(imageArguments).ToArray();
        var invalidArguments = new[]
        {
            WithProfile("-accel", "tcg", "-cpu", GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine", "pc", "-accel", "tcg", "-cpu", GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine=q35", "-accel", "tcg", "-cpu", GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine", "q35", "-M", "pc", "-accel", "tcg", "-cpu", GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine", "q35", "-accel", "kvm", "-cpu", GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine", "q35", "-accel", "tcg", "-enable-kvm", "-cpu",
                GuestImageRecord.QemuCpuModelProfile),
            WithProfile("-machine", "q35", "-accel", "tcg", "-cpu", "host"),
            WithProfile("-machine", "q35", "-accel", "tcg", "-cpu", GuestImageRecord.QemuCpuModelProfile,
                "-cpu", GuestImageRecord.QemuCpuModelProfile),
        };

        foreach (var arguments in invalidArguments)
        {
            var launcher = new FakeLauncher();
            var backend = new EmulatedGuestBackend(Options() with
            {
                ArgumentBuilder = _ => arguments,
            }, launcher);
            await backend.InitializeAsync(Config(image, guestInitramfs: initramfs));

            var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

            Assert.Equal(Pc5ErrorCategory.Configuration, failure.Category);
            Assert.Contains("do not carry exactly the image record's QEMU CPU profile", failure.Message,
                StringComparison.Ordinal);
            Assert.Empty(launcher.Started);
        }

        var invalidConfiguration = Config(image, guestInitramfs: initramfs) with { GuestAcceleration = "kvm" };
        var initializeLauncher = new FakeLauncher();
        var initializeBackend = new EmulatedGuestBackend(Options(), initializeLauncher);
        var initializeFailure = await Assert.ThrowsAsync<Pc5Exception>(
            async () => await initializeBackend.InitializeAsync(invalidConfiguration));
        Assert.Equal(Pc5ErrorCategory.Configuration, initializeFailure.Category);
        Assert.Contains("profile is missing or unsupported", initializeFailure.Message, StringComparison.Ordinal);
        Assert.Empty(initializeLauncher.Started);
    }

    [Fact]
    public async Task ARecordBoundCompletionAcceptsOnlyItsExactNonceAndACanonicalBootId()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        const string nonce = "0123456789abcdef";
        const string bootId = "11111111-2222-3333-4444-555555555555";
        var expected = $"{Marker} nonce={nonce} bootid=";
        var launcher = new FakeLauncher
        {
            GuestLine = expected + bootId,
        };
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments("-kernel", image.Path, "-initrd", initramfs.Path),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, guestInitramfs: initramfs, expectedBootLine: expected));

        await backend.StartAsync();

        Assert.Equal(expected + bootId, backend.Completion!.ObservedLine);
        Assert.Equal(ExecutionState.Running, (await backend.GetStatusAsync()).State);
    }

    [Theory]
    [InlineData("PC5-GUEST-BOOT-COMPLETE nonce=fedcba9876543210 bootid=11111111-2222-3333-4444-555555555555")]
    [InlineData("PC5-GUEST-BOOT-COMPLETE bootid=11111111-2222-3333-4444-555555555555")]
    [InlineData("PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING nonce=0123456789abcdef bootid=11111111-2222-3333-4444-555555555555")]
    [InlineData("PC5-GUEST-BOOT-COMPLETE nonce=0123456789abcdef bootid=missing")]
    [InlineData("PC5-GUEST-BOOT-COMPLETE nonce=0123456789abcdef bootid=11111111-2222-3333-4444-555555555555 extra")]
    public async Task ARecordBoundCompletionRefusesAWrongNonceOrMalformedBootId(string guestLine)
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var initramfs = await WriteInitramfsAsync();
        const string expected = Marker + " nonce=0123456789abcdef bootid=";
        var launcher = new FakeLauncher { GuestLine = guestLine };
        var options = Options() with
        {
            ArgumentBuilder = _ => RecordArguments("-kernel", image.Path, "-initrd", initramfs.Path),
        };
        var backend = new EmulatedGuestBackend(options, launcher);
        await backend.InitializeAsync(Config(image, TimeSpan.FromMilliseconds(35), initramfs, expected));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Capability, failure.Category);
        Assert.Contains("no `" + Marker + "` from the guest", failure.Message, StringComparison.Ordinal);
        Assert.Null(backend.Completion);
        Assert.True(launcher.Started.Single().Killed);
        Assert.Equal(ExecutionState.Failed, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task AMissingImageBlocksTheLifecycleInsteadOfInventingOne()
    {
        var missing = new GuestImageEvidence
        {
            Path = Path.Combine(directory, "not-here.iso"),
            Sha256 = new string('b', 64),
            SizeBytes = 1,
            Kind = GuestKind.GenericGuest,
            Origin = "the file that is not on this host",
        };
        var backend = Backend(out var machine, guestWrites: Marker);

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.InitializeAsync(Config(missing)));

        Assert.Equal(Pc5ErrorCategory.BlockedOnInput, failure.Category);
        Assert.Equal(ExecutionState.Blocked, machine.Current);
        Assert.Contains("no guest image", failure.Message, StringComparison.Ordinal);
        // and the path itself is named where it is actually recorded: the state-change reason, which is
        // the durable account of the block, as opposed to the exception's one-line summary
        var blocked = machine.History[machine.History.Count - 1];
        Assert.Contains("not present", blocked.Reason, StringComparison.Ordinal);
        Assert.Contains("not-here.iso", blocked.Reason, StringComparison.Ordinal);
    }

    [Fact]
    public async Task NoImageNoMarkerAndNoKindAreEachRefusedAsConfiguration()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);

        var noImage = new EmulatedGuestBackend(Options(), new FakeLauncher());
        var first = await Assert.ThrowsAsync<Pc5Exception>(async () => await noImage.InitializeAsync(new ExecutionConfiguration
        {
            BackendId = GuestEngineFactory.BackendId,
            BootMarker = Marker,
        }));
        Assert.Equal(Pc5ErrorCategory.Configuration, first.Category);

        var noMarker = new EmulatedGuestBackend(Options(), new FakeLauncher());
        var second = await Assert.ThrowsAsync<Pc5Exception>(async () => await noMarker.InitializeAsync(new ExecutionConfiguration
        {
            BackendId = GuestEngineFactory.BackendId,
            GuestImage = image,
        }));
        Assert.Equal(Pc5ErrorCategory.Configuration, second.Category);
        Assert.Contains("boot marker", second.Message, StringComparison.Ordinal);

        var noKind = new EmulatedGuestBackend(Options(), new FakeLauncher());
        var third = await Assert.ThrowsAsync<Pc5Exception>(async () => await noKind.InitializeAsync(
            Config(image with { Kind = GuestKind.None })));
        Assert.Contains("guest kind", third.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task ABackendNeverStartsAGuestBeforeItHasBeenConfigured()
    {
        var backend = Backend(out var machine, guestWrites: Marker);

        await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(ExecutionState.NotInitialized, machine.Current);
    }

    // ---------------------------------------------------------------- the guest that does not come up

    [Fact]
    public async Task AGuestThatExitsEarlyReportsItsCodeAndItsLastLine()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out var machine, guestWrites: null, exitsBeforeMarker: true, exitCode: 3,
            prefill: "boot: no bootable device found");
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromSeconds(5)));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(ExecutionState.Failed, machine.Current);
        Assert.Contains("code 3", failure.Message, StringComparison.Ordinal);
        Assert.Contains("no bootable device found", failure.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task AGuestThatHangsIsKilledAndFiledAsATimeout()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(
            Options() with { GracefulShutdownTimeout = TimeSpan.FromMilliseconds(20), KillWaitTimeout = TimeSpan.FromMilliseconds(20) },
            launcher);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(40)));
        await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        var process = launcher.Started.Single();
        Assert.True(process.Killed);
        Assert.False(backend.SuspectedOrphan);
    }

    [Fact]
    public async Task ATailBoundaryCannotCreateAFalseWholeWordMarker()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var maximum = ExecutionInputLimits.SerialTailMaxBytes;
        var launcher = new FakeLauncher
        {
            Prefill = "x",
            PrefillTerminated = false,
            GuestLine = Marker,
            Postfill = new string('z', maximum - Marker.Length - 1),
        };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(40)));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Contains($"no `{Marker}` from the guest", failure.Message, StringComparison.Ordinal);
        Assert.Null(backend.Completion);
        Assert.True(launcher.Started.Single().Killed);
    }

    [Fact]
    public async Task AMarkerWithoutItsLineTerminatorIsNotACompletionEvent()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { GuestLine = Marker, GuestLineTerminated = false };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(40)));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Contains($"no `{Marker}` from the guest", failure.Message, StringComparison.Ordinal);
        Assert.Null(backend.Completion);
        Assert.True(launcher.Started.Single().Killed);
        Assert.Equal(ExecutionState.Failed, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task InvalidUtf8CannotCreateAMarkerWordBoundaryOrStartACompletion()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var markerBytes = Encoding.ASCII.GetBytes(Marker);
        var serial = new byte[markerBytes.Length + 2];
        serial[0] = 0xFF;
        markerBytes.CopyTo(serial, 1);
        serial[^1] = (byte)'\n';
        var launcher = new FakeLauncher { RawSerialBytes = serial };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.Storage, failure.Category);
        Assert.Contains("invalid UTF-8", failure.Message, StringComparison.Ordinal);
        Assert.Contains("completed line", failure.Message, StringComparison.Ordinal);
        Assert.Null(backend.Completion);
        Assert.True(launcher.Started.Single().Killed);
    }

    [Fact]
    public async Task ALongerWordThatBeginsWithTheMarkerIsNotTheCompletionEvent()
    {
        // The awaited marker is matched as a whole word, and this is the case that says why. Hosted run
        // `141641674685` booted a real guest whose pre-completion notice was spelled
        // `PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` — the marker with a suffix appended — and the containment match
        // called that ordinary output a completion: `exec.014 completion observed:
        // PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING`, logged three seconds before the completion line existed, with
        // the generic-guest level one substring collision away from being granted to a guest that had only
        // announced it was running. The notice has since been renamed and `tools/guest_image.py` refuses a payload
        // that could print a second marker-shaped string; this case pins the rule at the matcher, so the
        // collision cannot return from either end.
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { GuestLine = Marker + "-INIT-RUNNING" };
        // `EmulatedGuestBackend`, with the d: the *file* is `EmulatorGuestBackend.cs` and the type is
        // `EmulatedGuestBackend`, and hosted run `46361381311` paid for my mixing them up with a CS0246 that
        // reddened both C# jobs before a single test could run.
        var backend = new EmulatedGuestBackend(
            Options() with { GracefulShutdownTimeout = TimeSpan.FromMilliseconds(20), KillWaitTimeout = TimeSpan.FromMilliseconds(20) },
            launcher);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromMilliseconds(120)));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Null(backend.Completion);
        Assert.Equal(ExecutionState.Failed, (await backend.GetStatusAsync()).State);
        Assert.Contains($"no `{Marker}` from the guest", failure.Message, StringComparison.Ordinal);
        // The refusal quotes the line the guest really printed, so a reader sees the notice and the event it was
        // not, in the same sentence.
        Assert.Contains(Marker + "-INIT-RUNNING", failure.Message, StringComparison.Ordinal);
        Assert.True(launcher.Started.Single().Killed, "a guest that never completed is still a process on a "
            + "shared runner, so the refusal takes it down");
    }

    [Fact]
    public async Task TheCompletionItQuotesIsTheMarkerLineAndNotTheNoticeThatGotThereFirst()
    {
        // Order matters as much as the word boundary: the completion is the *first* line that carries the marker as
        // a word, and a guest that announces itself before finishing has to be read in that order. The prefill is
        // the notice, which lands in the serial log first — under the old containment match with the old spelling,
        // this is the fixture whose `ObservedLine` was the notice rather than the completion.
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out _, guestWrites: Marker + " nonce=0123456789abcdef bootid=11111111-2222-3333-4444-555555555555",
            prefill: "PC5-GUEST-INIT-RUNNING");
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();

        var completion = backend.Completion;
        Assert.NotNull(completion);
        Assert.Contains("nonce=0123456789abcdef", completion!.ObservedLine, StringComparison.Ordinal);
        // `completion!` on both lines, as the real-guest harness does: `Assert.NotNull` is not annotated
        // `[NotNull]` here, so the flow analysis still considers the local nullable and CS8602 would be filed
        // against the *test* rather than the code under test.
        Assert.DoesNotContain("INIT-RUNNING", completion!.ObservedLine, StringComparison.Ordinal);
        Assert.Equal(Marker, completion.Marker);
    }

    [Fact]
    public async Task ACancellationKillsTheEmulatorAndFailsTheLifecycle()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        using var cancellation = new CancellationTokenSource();
        var launcher = new FakeLauncher();
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromSeconds(30)));

        var started = backend.StartAsync(cancellation.Token);
        var process = await launcher.StartedProcess.WaitAsync(TimeSpan.FromSeconds(5));
        await cancellation.CancelAsync();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await started);

        Assert.True(process.Killed);
    }

    [Fact]
    public async Task ACancellationAlreadyAskedForBeforeTheStartIsStillACancellation()
    {
        // A token already cancelled before the start is a separate path from cancelling a live process: argument
        // composition must stop before process creation, while the lifecycle still records one terminal transition.
        // If the caller's OperationCanceledException were replaced by an InvalidOperationException from a second
        // state move, the window would report an internal lifecycle defect instead of the caller's cancellation.
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        using var cancellation = new CancellationTokenSource();
        await cancellation.CancelAsync();
        var launcher = new FakeLauncher();
        var machine = new ExecutionStateMachine();
        var backend = new EmulatedGuestBackend(Options(), launcher, machine);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromSeconds(30)));

        await Assert.ThrowsAnyAsync<OperationCanceledException>(
            async () => await backend.StartAsync(cancellation.Token));
        Assert.Empty(launcher.Started);
        Assert.Equal(1, machine.History.Count(change => change.To == ExecutionState.Failed));
    }

    [Fact]
    public async Task StopDuringBootCancelsAndReapsTheProcessBeforeReturning()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { PollUntilCancelled = true };
        var machine = new ExecutionStateMachine();
        var backend = new EmulatedGuestBackend(
            Options() with { PollInterval = TimeSpan.FromMilliseconds(1) }, launcher, machine);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromSeconds(30)));

        var starting = backend.StartAsync();
        var process = await launcher.StartedProcess.WaitAsync(TimeSpan.FromSeconds(5));
        await backend.StopAsync();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);

        Assert.True(process.Killed);
        Assert.False(process.Alive);
        Assert.False(backend.SuspectedOrphan);
        Assert.Equal(ExecutionState.Stopped, (await backend.GetStatusAsync()).State);
        Assert.Equal(1, machine.History.Count(change => change.To == ExecutionState.Stopped));
    }

    [Fact]
    public async Task AStopRaceWithACompletedBootRefusesTheSecondMoveAndNotTheFirst()
    {
        // The process-start signal makes this a cancellation of a live, markerless boot, not a race that can pass
        // merely because the token was already cancelled before the child existed. Scheduler timing may deliver
        // cancellation at the cooperative check or at the poll delay; either route must preserve the original
        // OperationCanceledException and record the terminal transition only once.
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        using var cancellation = new CancellationTokenSource();
        var launcher = new FakeLauncher { PollUntilCancelled = true };
        var machine = new ExecutionStateMachine();
        var backend = new EmulatedGuestBackend(Options() with { PollInterval = TimeSpan.FromMilliseconds(1) },
            launcher, machine);
        await backend.InitializeAsync(Config(image, bootTimeout: TimeSpan.FromSeconds(30)));

        var starting = backend.StartAsync(cancellation.Token);
        var process = await launcher.StartedProcess.WaitAsync(TimeSpan.FromSeconds(5));
        await cancellation.CancelAsync();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await starting);
        Assert.Equal(1, machine.History.Count(change => change.To == ExecutionState.Failed));
        Assert.True(process.Killed);
    }

    // ---------------------------------------------------------------- teardown, orphan and the refused pause

    [Fact]
    public async Task PAUSEAndResumeAreRefusedRatherThanSimulated()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out _, guestWrites: Marker);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();

        var pause = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.PauseAsync());
        Assert.Contains("freeze", pause.Message, StringComparison.Ordinal);
        var resume = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.ResumeAsync(new PauseHandle(Guid.NewGuid())));
        Assert.Contains("no pause", resume.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task AStopWithAMonitorIsReportedAsGracefulAndLeavesNothing()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        // `init` properties, not constructor parameters: `FakeLauncher` has no ctor to name, which is
        // what run 46308878226's `CS1739` said in one line and this comment keeps from coming back.
        // `GuestLine` is not decoration: `StartAsync` refuses to reach `Running` without a marker line
        // from the guest, so a test that means to measure a *stop* has to give it a boot first. Runs
        // 46309489963 and 46309483441 failed these cases with the boot timeout instead of the stop — the
        // backend correctly refusing to read an empty serial log as a boot, which is the rule several
        // other cases here exist to prove.
        var launcher = new FakeLauncher { MonitorOnStdin = true, GuestLine = Marker };
        var backend = new EmulatedGuestBackend(Options() with { MonitorOnStdin = true }, launcher);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();
        await backend.StopAsync();

        var process = launcher.Started.Single();
        Assert.True(process.GraceRequested);
        Assert.False(process.Killed);
        Assert.False(backend.SuspectedOrphan);
        Assert.Equal(ExecutionState.Stopped, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task AStopWithoutAMonitorIsAKillAndIsNamedAsOne()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { GuestLine = Marker };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();
        await backend.StopAsync();

        var process = launcher.Started.Single();
        Assert.False(process.GraceRequested);
        Assert.True(process.Killed);
        Assert.False(process.ShutdownWasGraceful);
        Assert.False(backend.SuspectedOrphan);
        Assert.DoesNotContain("graceful", (await backend.GetStatusAsync()).Detail, StringComparison.Ordinal);
    }

    [Fact]
    public async Task AGuestProcessThatSurvivesAKillIsFiledAsAnOrphan()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { GuestLine = Marker };
        var backend = new EmulatedGuestBackend(
            Options() with { GracefulShutdownTimeout = TimeSpan.FromMilliseconds(10), KillWaitTimeout = TimeSpan.FromMilliseconds(10) },
            launcher);
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();
        launcher.Started.Single().RefusesToDie = true;
        await backend.StopAsync();

        Assert.True(backend.SuspectedOrphan);
        Assert.Contains("still alive", (await backend.GetStatusAsync()).Detail, StringComparison.Ordinal);
    }

    [Fact]
    public async Task ABackendWithASuspectedOrphanRefusesToOverwriteItsUnresolvedProcess()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { GuestLine = Marker };
        var machine = new ExecutionStateMachine();
        var backend = new EmulatedGuestBackend(
            Options() with { GracefulShutdownTimeout = TimeSpan.FromMilliseconds(10), KillWaitTimeout = TimeSpan.FromMilliseconds(10) },
            launcher, machine);
        var configuration = Config(image);
        await backend.InitializeAsync(configuration);
        await backend.StartAsync();
        launcher.Started.Single().RefusesToDie = true;
        await backend.StopAsync();

        var preflight = await ExecutionPreflight.CaptureAsync(backend);
        var refusal = await Assert.ThrowsAsync<Pc5Exception>(async () =>
            await backend.InitializeAsync(configuration));

        Assert.False(preflight.Support.Supported);
        Assert.False(preflight.CanAttemptStart);
        Assert.Contains("pid 424242", preflight.Support.Reason, StringComparison.Ordinal);
        Assert.Equal(Pc5ErrorCategory.BackendUnavailable, refusal.Category);
        Assert.Equal(ExecutionState.Stopped, machine.Current);
        Assert.Single(launcher.Started);
    }

    // ---------------------------------------------------------------- the probe, and what it may report

    [Fact]
    public async Task AHostWithoutTheEmulatorIsUnsupportedAndCeilsAtE1()
    {
        var launcher = new FakeLauncher { VersionBanner = null };
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var support = await backend.ProbeAsync();

        Assert.False(support.Supported);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, support.Ceiling);
        // Quoted from `ProbeAsync` rather than paraphrased: the reason is that reading the banner
        // produced nothing. `did not answer` is the state-change wording, not this string's, and a test
        // that paraphrases its subject is how run 46309489963 came to fail on a word.
        Assert.Contains("produced no bounded version banner", support.Reason, StringComparison.Ordinal);
        Assert.Null(backend.EmulatorVersion);
        var status = await backend.GetStatusAsync();
        Assert.Equal(ExecutionState.Unsupported, status.State);
        Assert.Equal(GuestKind.None, status.Guest);
    }

    [Fact]
    public async Task TheVersionBannerIsOnlyEverWhatWasRead()
    {
        var launcher = new FakeLauncher { VersionBanner = "QEMU emulator version 11.0.2" };
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var support = await backend.ProbeAsync();

        Assert.True(support.Supported);
        Assert.Equal("QEMU emulator version 11.0.2", backend.EmulatorVersion);
        Assert.Equal("QEMU emulator version 11.0.2", support.Reason);
    }

    [Theory]
    [InlineData("")]
    [InlineData("not QEMU version 9.9")]
    [InlineData("QEMU emulator version unknown")]
    [InlineData("QEMU emulator version 9")]
    public async Task BadOrEmptyVersionTextDoesNotEstablishThatTheHostCanRunQemu(string? banner)
    {
        var backend = new EmulatedGuestBackend(Options(), new FakeLauncher { VersionBanner = banner });

        var support = await backend.ProbeAsync();

        Assert.False(support.Supported);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, support.Ceiling);
        Assert.Null(backend.EmulatorVersion);
        Assert.Equal(ExecutionState.Unsupported, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task ABackendRecoversFromAnUnavailableProbeWhenQemuBecomesAvailable()
    {
        var launcher = new FakeLauncher { VersionBanner = null };
        var backend = new EmulatedGuestBackend(Options(), launcher);

        var unavailable = await backend.ProbeAsync();
        Assert.False(unavailable.Supported);
        Assert.Equal(ExecutionState.Unsupported, (await backend.GetStatusAsync()).State);

        launcher.VersionBanner = "QEMU emulator version 11.1.0 (fixture)";
        var available = await backend.ProbeAsync();

        Assert.True(available.Supported);
        Assert.Equal(ExecutionState.Ready, (await backend.GetStatusAsync()).State);
        Assert.Equal("QEMU emulator version 11.1.0 (fixture)", backend.EmulatorVersion);
    }

    [Fact]
    public async Task AVersionBannerAtTheLimitIsAcceptedAndOneCharacterOverIsRefused()
    {
        const string versionPrefix = "QEMU emulator version 9.";
        var exactText = versionPrefix
                        + new string('9', ExecutionInputLimits.EmulatorVersionBannerMaxCharacters - versionPrefix.Length);
        var exact = new EmulatedGuestBackend(Options(), new FakeLauncher { VersionBanner = exactText });
        var accepted = await exact.ProbeAsync();
        Assert.True(accepted.Supported);
        Assert.Equal(ExecutionInputLimits.EmulatorVersionBannerMaxCharacters, exact.EmulatorVersion!.Length);

        var overText = exactText + "x";
        var over = new EmulatedGuestBackend(Options(), new FakeLauncher { VersionBanner = overText });
        var refused = await over.ProbeAsync();
        Assert.False(refused.Supported);
        Assert.Null(over.EmulatorVersion);
        Assert.Equal(ExecutionState.Unsupported, (await over.GetStatusAsync()).State);
    }

    [Fact]
    public async Task CancellingAnEmulatorVersionProbePropagatesWithoutClaimingHostSupport()
    {
        var entered = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var launcher = new FakeLauncher
        {
            VersionProbe = async cancellationToken =>
            {
                entered.TrySetResult(true);
                await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken);
                return "unreachable";
            },
        };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        using var cancellation = new CancellationTokenSource();

        var probe = backend.ProbeAsync(cancellation.Token);
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        cancellation.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await probe);
        Assert.Null(backend.EmulatorVersion);
        Assert.Equal(ExecutionState.NotInitialized, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task AMissingEmulatorBinaryCannotBeStartedAndSaysSo()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var launcher = new FakeLauncher { ThrowOnStart = "qemu-system-x86_64: not found" };
        var backend = new EmulatedGuestBackend(Options(), launcher);
        await backend.InitializeAsync(Config(image));

        var failure = await Assert.ThrowsAsync<Pc5Exception>(async () => await backend.StartAsync());

        Assert.Equal(Pc5ErrorCategory.BackendUnavailable, failure.Category);
        Assert.Equal(ExecutionState.Failed, (await backend.GetStatusAsync()).State);
    }

    [Fact]
    public async Task NothingRunsAndNothingIsClaimedBeforeAnythingHappens()
    {
        var backend = Backend(out _, guestWrites: Marker);

        var status = await backend.GetStatusAsync();

        Assert.Equal(ExecutionState.NotInitialized, status.State);
        Assert.Equal(GuestKind.None, status.Guest);
        Assert.Equal(EvidenceLevel.ApplicationBuilds, status.Level);
        Assert.Equal("the PC5 application exists; no guest has been started", status.AllowableClaim());
        Assert.Null(backend.Completion);
    }

    [Fact]
    public async Task TheRecordCarriesGuestIdentityBackendIdentityAndImageIdentity()
    {
        var image = await WriteImageAsync(GuestKind.GenericGuest);
        var backend = Backend(out _, guestWrites: Marker);
        await backend.ProbeAsync();
        await backend.InitializeAsync(Config(image));
        await backend.StartAsync();

        var status = await backend.GetStatusAsync();

        Assert.Equal(GuestEngineFactory.BackendId, status.BackendId);
        Assert.Contains(image.Sha256[..16], status.Detail, StringComparison.Ordinal);
        Assert.Contains("GenericGuest", status.Detail, StringComparison.Ordinal);
        Assert.Contains(backend.EmulatorVersion!, status.Detail, StringComparison.Ordinal);
        Assert.StartsWith("emulated guest backend (not PS5)", backend.DisplayName, StringComparison.Ordinal);
    }

    [Fact]
    public async Task TheRealLauncherIsHonestAboutAHostWithNoEmulator()
    {
        // The integration half, executable anywhere: the *real* launcher is used, and on a host with
        // no emulator it must report that instead of reporting a boot. When an emulator is present
        // (CI, or a developer box with `PC5_GUEST_QEMU` pointing at one) the same assertion holds:
        // reading a banner is not a guest run, so the lifecycle stays where the probe left it.
        var options = Options() with
        {
            Executable = Environment.GetEnvironmentVariable("PC5_GUEST_QEMU") ?? "pc5-emulator-that-is-not-installed",
        };
        var backend = new EmulatedGuestBackend(options, new ProcessGuestLauncher());

        var support = await backend.ProbeAsync();

        Assert.NotNull(support);
        if (support.Supported)
        {
            // No assertion here that the banner *starts with* "QEMU": the variable can point at any
            // emulator binary, and a test that fails because someone's `qemu-system-x86_64` prints a
            // different first word would be a test about the host, not about PC5.
            Assert.NotNull(backend.EmulatorVersion);
            Assert.True(support.Ceiling <= EvidenceLevel.GenericGuest);
            Assert.Null(backend.Completion);
            var status = await backend.GetStatusAsync();
            Assert.Contains(backend.EmulatorVersion!, status.Detail, StringComparison.Ordinal);
            Assert.Equal(ExecutionState.NotInitialized, status.State);
        }
        else
        {
            Assert.False(support.Supported);
            Assert.Equal(EvidenceLevel.ApplicationBuilds, support.Ceiling);
            Assert.Equal(ExecutionState.Unsupported, (await backend.GetStatusAsync()).State);
            Assert.Null(backend.EmulatorVersion);
        }
    }

    // ---------------------------------------------------------------- fixtures

    private EmulatedGuestOptions Options() => new()
    {
        BackendId = GuestEngineFactory.BackendId,
        DisplayName = "emulated guest backend (not PS5)",
        Executable = "qemu-system-x86_64",
        SerialLogPath = Path.Combine(directory, "serial-" + Guid.NewGuid().ToString("N") + ".log"),
        PollInterval = TimeSpan.FromMilliseconds(2),
        GracefulShutdownTimeout = TimeSpan.FromMilliseconds(50),
        KillWaitTimeout = TimeSpan.FromMilliseconds(50),
    };

    private EmulatedGuestBackend Backend(
        out ExecutionStateMachine machine,
        string? guestWrites,
        bool exitsBeforeMarker = false,
        int? exitCode = null,
        string? prefill = null,
        string? serialPath = null,
        bool monitorOnStdin = false)
    {
        var options = Options();
        if (serialPath is not null)
        {
            options = options with { SerialLogPath = serialPath };
        }

        if (monitorOnStdin)
        {
            options = options with { MonitorOnStdin = true };
        }

        machine = new ExecutionStateMachine();
        return new EmulatedGuestBackend(
            options,
            new FakeLauncher
            {
                MonitorOnStdin = monitorOnStdin,
                GuestLine = guestWrites,
                ExitsBeforeMarker = exitsBeforeMarker,
                ExitCode = exitCode,
                Prefill = prefill,
            },
            machine);
    }

    private static string[] RecordArguments(params string[] imageArguments) =>
        new[]
        {
            "-machine", GuestImageRecord.QemuMachineProfile,
            "-accel", GuestImageRecord.QemuAccelerationProfile,
            "-cpu", GuestImageRecord.QemuCpuModelProfile,
        }.Concat(imageArguments).ToArray();

    private ExecutionConfiguration Config(
        GuestImageEvidence image,
        TimeSpan? bootTimeout = null,
        GuestFileEvidence? guestInitramfs = null,
        string? expectedBootLine = null) => new()
    {
        BackendId = GuestEngineFactory.BackendId,
        GuestMemoryMiB = 128,
        GuestProcessors = 1,
        Label = "unit-test-guest",
        GuestImage = image,
        GuestInitramfs = guestInitramfs,
        GuestMachine = guestInitramfs is null ? null : GuestImageRecord.QemuMachineProfile,
        GuestAcceleration = guestInitramfs is null ? null : GuestImageRecord.QemuAccelerationProfile,
        GuestCpuModel = guestInitramfs is null ? null : GuestImageRecord.QemuCpuModelProfile,
        BootMarker = Marker,
        ExpectedBootLine = expectedBootLine,
        BootTimeout = bootTimeout ?? TimeSpan.FromSeconds(5),
    };

    private async Task<GuestFileEvidence> WriteInitramfsAsync()
    {
        var path = Path.Combine(directory, "guest-initramfs-" + Guid.NewGuid().ToString("N") + ".cpio.gz");
        var bytes = Encoding.UTF8.GetBytes("PC5 unit-test initramfs; not a firmware package.\n");
        await File.WriteAllBytesAsync(path, bytes);
        return new GuestFileEvidence
        {
            Path = path,
            Sha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant(),
            SizeBytes = bytes.LongLength,
        };
    }

    private async Task<GuestImageEvidence> WriteImageAsync(GuestKind kind)
    {
        var path = Path.Combine(directory, "guest-" + Guid.NewGuid().ToString("N") + ".iso");
        var bytes = Encoding.UTF8.GetBytes("PC5 unit-test guest image; not a firmware package.\n");
        await File.WriteAllBytesAsync(path, bytes);
        return new GuestImageEvidence
        {
            Path = path,
            Sha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant(),
            SizeBytes = bytes.LongLength,
            Kind = kind,
            Origin = "the xunit fixture itself",
        };
    }

    private sealed class FakeLauncher : IGuestLauncher
    {
        public string? VersionBanner { get; set; } = "QEMU emulator version 11.0.2 (fake)";
        public string? GuestLine { get; init; }
        public bool GuestLineTerminated { get; init; } = true;
        public string? Prefill { get; init; }
        public bool PrefillTerminated { get; init; } = true;
        public string? Postfill { get; init; }
        public byte[]? RawSerialBytes { get; init; }
        public bool ExitsBeforeMarker { get; init; }
        public int? ExitCode { get; init; }
        public string? ThrowOnStart { get; init; }
        public bool MonitorOnStdin { get; init; }
        public Func<CancellationToken, Task<string?>>? VersionProbe { get; init; }

        private readonly TaskCompletionSource<FakeGuestProcess> startedSignal =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        public Task<FakeGuestProcess> StartedProcess => startedSignal.Task;

        /// <summary>When set, the started process never writes a marker and never dies on its own, so the only
        /// way out of the boot loop is the caller's cancellation. It exists for the double-path case below it;
        /// without it the loop's exit conditions race the cancellation and the test cannot say which it took.</summary>
        public bool PollUntilCancelled { get; init; }

        public List<FakeGuestProcess> Started { get; } = new();

        public IGuestProcess Start(GuestProcessSpec spec)
        {
            if (ThrowOnStart is not null)
            {
                throw new Pc5Exception(Pc5ErrorCategory.BackendUnavailable, ThrowOnStart, "install the emulator");
            }

            if (Prefill is not null)
            {
                File.AppendAllText(spec.SerialLogPath, Prefill + (PrefillTerminated ? "\n" : string.Empty));
            }

            var process = new FakeGuestProcess(spec.SerialLogPath, MonitorOnStdin || spec.MonitorOnStdin)
            {
                Alive = !ExitsBeforeMarker || PollUntilCancelled,
                ExitCode = ExitsBeforeMarker && !PollUntilCancelled ? ExitCode ?? 1 : ExitCode,
            };
            if (GuestLine is not null)
            {
                File.AppendAllText(spec.SerialLogPath, GuestLine + (GuestLineTerminated ? "\n" : string.Empty));
            }

            if (RawSerialBytes is { Length: > 0 } rawSerialBytes)
            {
                using var rawOutput = new FileStream(
                    spec.SerialLogPath,
                    FileMode.Append,
                    FileAccess.Write,
                    FileShare.ReadWrite);
                rawOutput.Write(rawSerialBytes, 0, rawSerialBytes.Length);
            }

            if (Postfill is not null)
            {
                File.AppendAllText(spec.SerialLogPath, Postfill);
            }

            Started.Add(process);
            startedSignal.TrySetResult(process);
            return process;
        }

        public Task<string?> ReadVersionAsync(string executable, CancellationToken cancellationToken = default) =>
            VersionProbe?.Invoke(cancellationToken) ?? Task.FromResult(VersionBanner);
    }

    private sealed class FakeGuestProcess : IGuestProcess
    {
        private readonly string serialPath;
        private readonly bool monitorWired;

        internal FakeGuestProcess(string serialPath, bool monitorWired)
        {
            this.serialPath = serialPath;
            this.monitorWired = monitorWired;
        }

        public int ProcessId => 424242;

        public bool Alive { get; internal set; } = true;

        public int? ExitCode { get; internal set; }

        public bool Killed { get; private set; }

        public bool GraceRequested { get; private set; }

        public bool RefusesToDie { get; internal set; }

        public bool ShutdownWasGraceful => GraceRequested && !Killed;

        /// <summary>The fake answers exactly one question: is the process still there? It never
        /// volunteers an exit, which is what makes the no-monitor case below end in a kill.</summary>
        public Task<bool> WaitExitAsync(TimeSpan timeout, CancellationToken cancellationToken = default) =>
            Task.FromResult(!Alive);

        public void RequestGracefulShutdown()
        {
            if (!monitorWired)
            {
                return;
            }

            GraceRequested = true;

            // A wired monitor answers, and the guest ends itself: that is the only path the backend is
            // allowed to call graceful.
            Alive = false;
        }

        public void Kill()
        {
            Killed = true;
            if (RefusesToDie)
            {
                File.AppendAllText(serialPath, "guest did not react to the kill\n");
                return;
            }

            Alive = false;
        }

        public void Dispose()
        {
        }
    }
}
