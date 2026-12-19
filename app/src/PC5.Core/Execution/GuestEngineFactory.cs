using Pc5.Core.Configuration;
using Pc5.Core.Diagnostics;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;

namespace Pc5.Core.Execution;

/// <summary>
/// The one place the composition decides what will execute, written once and in PC5.Core so that the
/// table a Linux test drives is the same table <c>PC5.exe</c> drives.
///
/// A function from settings to engine, and nothing else — no lifecycle is entered here, no image is opened for
/// hashing, no claim is made. That limit is the point: <c>M23</c>'s and <c>M24</c>'s rules are that a backend is
/// *selected* by configuration and *reported* by the engine that was selected, so a composition with opinions of
/// its own would be the second voice a reviewer has to reconcile. There is exactly one <see cref="IExecutionEngine"/>
/// registered per process, and it is the one this method returns.
///
/// Three outcomes, and the third is the one that used to be missing:
/// <list type="bullet">
///   <item><c>test-backend</c> — the shipped default, <see cref="Pc5TestBackend"/>, which runs a PC5-authored
///   workload and has never started a guest of any kind.</item>
///   <item><c>qemu-generic-guest</c> — <see cref="EmulatedGuestBackend"/>, the type that booted a real generic
///   guest under CI at <c>c01ef9e</c> and had been reachable only from its own test project. Now reachable from the
///   shipped composition, with its image, marker and serial path supplied by a builder record.</item>
///   <item>anything else — <see cref="UnsupportedBackend"/>, which refuses in its own name. Not a fall-back to
///   the test backend: a typo in a settings file becoming a workload that looks like a chosen lifecycle is the
///   exact confusion this build exists to remove.</item>
/// </list>
/// </summary>
public static class GuestEngineFactory
{
    /// <summary>
    /// The id this factory installs into <see cref="EmulatedGuestOptions.BackendId"/>, which is what the engine
    /// then reports as its own <see cref="IExecutionEngine.Id"/>. The accepted set of names lives in
    /// <see cref="Pc5Settings.KnownBackends"/>, and a test asserts that both strings below are members of it: the
    /// settings validate the id a person typed, this file supplies the id an engine reports, and the two are free
    /// to drift only until that case goes red.
    /// </summary>
    public const string BackendId = "qemu-generic-guest";

    /// <summary>The id <see cref="Pc5TestBackend.Id"/> reports, repeated here because the factory compares against
    /// it before it constructs anything.</summary>
    public const string TestBackendId = "test-backend";

    /// <summary>The serial file the guest's own output is read from, under PC5's state directory. One path, derived
    /// from <see cref="Pc5Paths.Root"/>, so a <c>PC5_HOME</c> of a scratch directory keeps a guest's transcript
    /// with the rest of that install's files instead of in the caller's working directory.</summary>
    public static string SerialLogPath() => System.IO.Path.Combine(Pc5Paths.Root(), "logs", "guest-serial.log");

    /// <summary>Build the engine the settings name, plus the plan it needs — or the reason there is no plan.</summary>
    public static (IExecutionEngine Engine, GuestLaunchPlan? Plan, GuestImageLoadResult? Load) Compose(
        ILog log, Pc5Settings settings, ExecutionStateMachine machine)
    {
        var name = (settings.Backend ?? string.Empty).Trim();
        if (!Pc5Settings.KnownBackends.Contains(name))
        {
            return (new UnsupportedBackend(name, machine, log), null, null);
        }

        if (name.Equals(TestBackendId, StringComparison.OrdinalIgnoreCase))
        {
            return (new Pc5TestBackend(machine, log), null, null);
        }

        var serial = SerialLogPath();
        var load = GuestImageRecordReader.TryLoad(settings.GuestImageRecord ?? string.Empty);
        var options = new EmulatedGuestOptions
        {
            BackendId = BackendId,
            DisplayName = load.Succeeded
                ? "emulated generic guest (not PS5)"
                : "emulated generic backend — no image record read (not PS5)",
            Executable = string.IsNullOrWhiteSpace(settings.EmulatorPath)
                ? "qemu-system-x86_64"
                : settings.EmulatorPath.Trim(),
            SerialLogPath = serial,
            // The monitor is what makes an acknowledged stop possible at all, so it is asked for rather than
            // inferred: `ShutdownWasGraceful` can only be true when a command was written to a channel that
            // answers, and a backend started without it must report a Kill, which it is already built to do.
            MonitorOnStdin = true,
        };

        if (load.Record is { } record)
        {
            var configured = options with
            {
                ArgumentBuilder = configuration => record.BuildArguments(configuration, serial, true),
            };
            return (
                new EmulatedGuestBackend(configured, new ProcessGuestLauncher(), machine, log),
                new GuestLaunchPlan { Options = configured, Record = record, SerialLogPath = serial },
                load);
        }

        // The engine is composed even when its image record was refused, so the window shows the backend the
        // person actually selected and the refusal arrives through `GuestSession` with the builder's own list of
        // what was missing. Replacing it with a working stand-in would hide both facts behind a green-looking
        // lifecycle.
        return (new EmulatedGuestBackend(options, new ProcessGuestLauncher(), machine, log), null, load);
    }
}
