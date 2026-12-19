using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using Microsoft.UI.Xaml;
using Pc5.App.Diagnostics;
using Pc5.App.Platform;
using Pc5.App.ViewModels;
using Pc5.Core.Configuration;
using Pc5.Core.Diagnostics;
using Pc5.Core.Execution;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Pc5.Core.Services;

namespace Pc5.App;

/// <summary>
/// Application composition. Everything that could be decided in PC5.Core is decided there;
/// this class only builds the object graph, opens the log, and hands the window a view model.
///
/// A crash during initialization is written to the log file before it is rethrown, because an
/// application that dies on someone else's machine and leaves nothing behind cannot be
/// diagnosed by the person who has the machine.
/// </summary>
public sealed partial class App : Application
{
    /// <summary>
    /// The one window PC5 opens, held for the life of the process.
    ///
    /// A field rather than a local, and named rather than reached through the base class:
    /// `Microsoft.UI.Xaml.Application` has no `MainWindow` property, because that is WPF's.
    /// Run `46156820577` is what found it - the first run in which `PC5.App` was compiled at
    /// all, which reported `'MainWindow' is a type but is used like a variable` and, on the next
    /// line, `An object reference is required for ... 'Window.Activate()'`. Both sentences are
    /// the same mistake seen twice: `MainWindow` resolved to the *type* generated from
    /// `MainWindow.xaml`, and `MainWindow.Activate()` then read as a static call on it.
    /// </summary>
    private MainWindow? window;

    /// <summary>
    /// Set when the process was started with <c>--diagnostics</c>. It is checked in three places,
    /// which is the whole difference between "the process started" and "the application initialized":
    /// the constructor must not build a window, <see cref="OnLaunched"/> must not be reached at all,
    /// and the exit code the CI step reads must be the self-check's verdict rather than 0.
    /// </summary>
    private static bool headless;

    /// <summary>Set when the process was started with <c>--guest-boot</c>: the other headless path, and the one
    /// that owns a guest lifecycle instead of only composing the objects that could. Both modes decline the window
    /// for the same reason and report through the same log, so the difference between them is what they did with
    /// the composition and not how they were started.</summary>
    private static bool guestBoot;
    private static bool uiSmokeTest;
    private static int headlessExit = StartupSelfCheck.ExitCrashed;

    public App()
    {
        headless = StartupSelfCheck.Requested();
        guestBoot = GuestBootRun.Requested();
        uiSmokeTest = UiSmokeTestRun.Requested();
        if (headless || guestBoot)
        {
            // Deliberately before InitializeComponent(), and deliberately synchronous. The argument
            // exists so that a host with no interactive desktop can still exercise the composition,
            // which is the part of startup that does not need XAML; and the check must finish *inside*
            // the constructor because nothing else keeps this process alive: with no window activated,
            // the message loop is free to return at any moment, and a fire-and-forget `async void`
            // would then exit 0 with no marker written. Run `46209871954` is what distinguished those
            // two explanations — it recorded a launch step that could not tell whether the process
            // died early or died before it had said anything, and only a blocking call removes the race.
            RunSelfCheck();
            return;
        }

        InitializeComponent();
        UnhandledException += (_, args) =>
        {
            Host?.Log.Error("app.002", $"unhandled: {args.Message}");
            args.Handled = false;
        };
    }

    /// <summary>
    /// The headless branch, executed to completion before the constructor returns. It composes the
    /// same <see cref="HostComposition"/> the window gets and writes its result into the log PC5
    /// already owns, because a <c>WinExe</c> attached to a CI step has no console to write to.
    ///
    /// <see cref="Environment.Exit(int)"/> rather than a return: with no window there is nothing to keep
    /// the process alive and nothing to close it, so exiting is the only way for the *self-check's*
    /// verdict, and not the message loop's mood, to become the process's exit code. The log is disposed
    /// first so the marker line is on disk before the exit is observable. Every async member the check
    /// uses ends its awaits with <c>ConfigureAwait(false)</c>, which is what makes blocking here safe
    /// on the UI thread rather than a deadlock waiting to be filed as a Windows defect.
    /// </summary>
    private void RunSelfCheck()
    {
        var settingsPath = Pc5Paths.SettingsFile();
        FileLog? log = null;
        try
        {
            System.IO.Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Pc5Paths.LogFile())!);
            log = new FileLog(Pc5Paths.LogFile(), LogLevel.Debug);
            var settings = new SettingsStore(new WindowsSettingsFileQuarantine(),
                System.IO.Path.GetDirectoryName(settingsPath), log).Load();
            var host = new HostComposition(log, settings);
            Host = host;
            host.Log.Info("app.004", $"headless {(guestBoot ? "guest boot" : "self-check")} requested; "
                                    + $"settings read from {settingsPath}");
            // The two headless modes share everything above this line -- the log, the settings, the composition --
            // and differ only in whether the lifecycle is then driven. Reusing the plumbing is the point: a
            // headless path with its own composition would be testing an object graph nobody ships.
            headlessExit = guestBoot
                ? GuestBootRun.RunAsync(host).GetAwaiter().GetResult()
                : StartupSelfCheck.RunAsync(host).GetAwaiter().GetResult();
        }
        catch (Exception exception)
        {
            // Composition itself failed. The log may be the failure, so the reason goes to the log if
            // one is open and to the default sink as well; a non-zero exit is what the step reads.
            log?.Error("app.005", $"headless initialization failed: {exception}");
            Console.Error.WriteLine($"pc5 self-check could not initialise: {exception}");
            headlessExit = StartupSelfCheck.ExitCrashed;
        }
        finally
        {
            log?.Dispose();
        }

        Environment.Exit(headlessExit);
    }

    /// <summary>The composed host. Null before OnLaunched completes.</summary>
    public static HostComposition? Host { get; private set; }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        if (headless || guestBoot)
        {
            // The window is the thing a headless host cannot prove, so the proof path declines to
            // ask for it. Returning here is not a pass and not a failure: it leaves the exit code to
            // RunSelfCheck, which is the only thing that measured anything.
            return;
        }

        FileLog? log = null;
        var settingsPath = Pc5Paths.SettingsFile();
        try
        {
            System.IO.Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Pc5Paths.LogFile())!);
            log = new FileLog(Pc5Paths.LogFile(), LogLevel.Debug);
            var settings = new SettingsStore(new WindowsSettingsFileQuarantine(),
                System.IO.Path.GetDirectoryName(settingsPath), log).Load();
            Host = new HostComposition(log, settings);
            Host.Log.Info("app.001", $"PC5 launched; settings read from {settingsPath}");
            if (uiSmokeTest)
            {
                Host.Log.Debug("ui-smoke.context", DescribeStartupContext());
            }

            window = new MainWindow(Host);
            window.Activate();
            if (uiSmokeTest)
            {
                Host.Log.Info("ui-smoke", UiSmokeTestRun.PassedLine);
                var smokeWindow = window;
                if (smokeWindow is null)
                {
                    throw new InvalidOperationException("UI smoke test lost its window reference after activation");
                }
                if (!smokeWindow.DispatcherQueue.TryEnqueue(() => smokeWindow.Close()))
                {
                    throw new InvalidOperationException("UI smoke test could not queue a clean window close");
                }
            }
        }
        catch (Exception exception)
        {
            log?.Error("app.003", $"initialization failed: {exception}; diagnostic={DescribeException(exception)}");
            throw;
        }
    }

    /// <summary>
    /// Captures the host and WinUI resource state immediately before the smoke path constructs
    /// MainWindow. This makes a runner-context difference visible without changing the XAML or
    /// suppressing a parser failure.
    /// </summary>
    private string DescribeStartupContext()
    {
        var details = new List<string>();
        try
        {
            using var process = Process.GetCurrentProcess();
            details.Add($"os=\"{Environment.OSVersion.VersionString}\"");
            details.Add($"userInteractive={Environment.UserInteractive}");
            details.Add($"sessionId={process.SessionId}");
            details.Add($"processPath=\"{Environment.ProcessPath ?? "<unknown>"}\"");
            details.Add($"baseDirectory=\"{AppContext.BaseDirectory}\"");
            details.Add($"currentDirectory=\"{Environment.CurrentDirectory}\"");
            details.Add($"process64Bit={Environment.Is64BitProcess}");
            details.Add($"winuiAssemblyVersion={typeof(Application).Assembly.GetName().Version?.ToString() ?? "<unknown>"}");
            details.Add($"applicationResourceCount={Resources.Count}");

            try
            {
                var merged = new List<string>();
                foreach (var dictionary in Resources.MergedDictionaries)
                {
                    merged.Add(dictionary.GetType().FullName ?? dictionary.GetType().Name);
                }

                details.Add($"mergedResourceDictionaries=[{string.Join(",", merged)}]");
            }
            catch (Exception exception)
            {
                details.Add($"mergedResourceDictionariesUnavailable={exception.GetType().FullName}: {exception.Message}");
            }
        }
        catch (Exception exception)
        {
            details.Add($"startupContextUnavailable={exception.GetType().FullName}: {exception.Message}");
        }

        return details.Count == 0 ? "startup context unavailable" : string.Join("; ", details);
    }

    /// <summary>
    /// Adds XAML parser context not included in Exception.ToString() on some WinUI failures.
    /// In particular, LineNumber, LinePosition, and BaseUri are exposed by some XamlParseException
    /// versions but are not printed by the default exception formatter.
    /// </summary>
    private static string DescribeException(Exception exception)
    {
        var chain = new List<string>();
        for (var current = exception; current is not null; current = current.InnerException)
        {
            var detail = $"{current.GetType().FullName} HResult=0x{current.HResult:X8}";
            foreach (var propertyName in new[]
                     {
                         "LineNumber", "LinePosition", "BaseUri", "SourceUri", "ResourceUri", "XamlFile", "Position", "Line", "Column"
                     })
            {
                try
                {
                    var property = current.GetType().GetProperty(propertyName,
                        BindingFlags.Instance | BindingFlags.Public);
                    var value = property?.GetValue(current);
                    if (value is not null)
                    {
                        detail += $" {propertyName}={value}";
                    }
                }
                catch (Exception)
                {
                    // Diagnostics must never mask the initialization failure they are describing.
                }
            }

            try
            {
                foreach (DictionaryEntry entry in current.Data)
                {
                    var key = entry.Key?.ToString() ?? "<null-key>";
                    string value;
                    try
                    {
                        value = entry.Value?.ToString() ?? "<null>";
                    }
                    catch (Exception dataException)
                    {
                        value = $"<ToString failed: {dataException.GetType().FullName}>";
                    }

                    if (value.Length > 512)
                    {
                        value = value.Substring(0, 512) + "…[truncated]";
                    }

                    detail += $" data[{key}]=\"{value}\"";
                }
            }
            catch (Exception dataException)
            {
                detail += $" exception-data-unavailable={dataException.GetType().FullName}";
            }

            detail += $" message=\"{current.Message}\"";
            chain.Add(detail);
        }

        return string.Join(" --> ", chain);
    }
}

/// <summary>
/// The service boundary, assembled once. PC5.Core contracts are registered here and only
/// here, so a second component cannot quietly install a competing implementation. The
/// lifecycle state machine is shared by the backend and the view, so the window and the
/// engine cannot report two different truths about the same attempt.
/// </summary>
public sealed class HostComposition
{
    private LifecycleViewModel? viewModel;
    private GuestSession? session;

    public HostComposition(FileLog log, Pc5Settings settings)
    {
        Log = log;
        Settings = settings;
        Machine = new ExecutionStateMachine();
        Services.Register<ILog>(log);
        Services.Register(settings);
        Services.Register(Machine);

        // One engine per process, chosen by the settings and named by the engine itself. The decision is here and
        // not inside the view model because this is the only place PC5's object graph is assembled: a second
        // registration would let two components hold different truths about what is running, which is the failure
        // the shared `Machine` two lines above already exists to prevent.
        var (engine, plan, load) = GuestEngineFactory.Compose(log, settings, Machine);
        Services.Register<IExecutionEngine>(engine);
        GuestPlan = plan;
        GuestRecordLoad = load;
        if (load is { Succeeded: false } unread)
        {
            // Filed at composition, before anyone asks for a lifecycle: the reason a guest cannot start is worth
            // more in the log at startup than in a line of text after a click. The engine stays the real one, so
            // the window shows the backend that was selected with nothing to run, rather than a stand-in.
            Log.Warn("app.006", $"no guest image record: {string.Join("; ", unread.Problems)}");
        }

        // The configured firmware path goes to the probe as an argument, not as a constant read later:
        // `FirmwareInput()` used to call `Describe(null)` here, which meant the capability report of a
        // packaged app that *had* a package configured still said none was configured. A report that
        // cannot see the setting is not a conservative report, it is a blind one.
        Services.Register<IHostCapabilityProbe>(
            new Platform.WindowsHostProbe(settings.FirmwarePath, settings.FirmwareExpectedSha256,
                settings.FirmwareExpectedSizeBytes));
    }

    /// <summary>The guest this process could run — an image, a marker and a serial path, all from the builder's own
    /// record — or null when none was readable. The session reads it; the window never does.</summary>
    public GuestLaunchPlan? GuestPlan { get; }

    /// <summary>The reader's verdict on the configured image record, kept so the refusal a session reports is the
    /// builder's own list of problems and not a paraphrase of them.</summary>
    public GuestImageLoadResult? GuestRecordLoad { get; }

    /// <summary>
    /// The application's ownership of one guest lifecycle. One instance, shared by the window and by the headless
    /// run, so the gate that keeps a start and a stop from overlapping is the same gate on both paths. Created on
    /// first use, like the view model, so no constructor of a service sees a half-composed host.
    ///
    /// The type lives in PC5.Core and this is the only line that wires it: the composition's job is to hand the
    /// session the four things it works on, and the session's job is the lifecycle. That split is what lets the
    /// real-guest job drive the same session over a real image, which no GUI-bound type could do.
    ///
    /// It is process-lifetime and never disposed, which is a decision rather than an oversight. The one moment a
    /// window could ask for the release — <c>Closed</c> — is the moment the guest is already being stopped, and a
    /// session disposed there would leave the headless run holding a closed gate. <c>Dispose</c> exists for a
    /// caller that builds its own session and finishes with it, which is what a test and the real-guest harness
    /// do; nothing that shares this one may call it.
    /// </summary>
    public GuestSession GuestLifecycle => session ??= new GuestSession(
        Services.Resolve<IExecutionEngine>(), GuestPlan, Settings, Machine, Log, GuestRecordLoad);

    public ServiceRegistry Services { get; } = new();

    public FileLog Log { get; }

    public Pc5Settings Settings { get; }

    public ExecutionStateMachine Machine { get; }

    /// <summary>Created on first use, after every service it resolves has been registered.</summary>
    public LifecycleViewModel ViewModel => viewModel ??= new LifecycleViewModel(this);
}
