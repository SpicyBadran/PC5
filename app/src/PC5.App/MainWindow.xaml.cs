using Microsoft.UI.Xaml;
using Pc5.App.Platform;
using Pc5.App.ViewModels;

namespace Pc5.App;

/// <summary>
/// The window. It contains no lifecycle rule, no capability judgement and no claim of its
/// own: every string it prints comes from the view model, which gets it from PC5.Core. The
/// one decision made here is that a failing operation is shown as text rather than as a
/// silent no-op, because a diagnostics tool that fails quietly is not a diagnostics tool.
/// </summary>
public sealed partial class MainWindow : Window
{
    private readonly LifecycleViewModel viewModel;

    public MainWindow(HostComposition host)
    {
        InitializeComponent();
        viewModel = host.ViewModel;
        viewModel.Changed += () => DispatcherQueue.TryEnqueue(Redraw);
        // The orphan rule, in the one place a window can enforce it: a closed window that leaves a guest process
        // running is a lifecycle the application did not own. `StopOnClose` blocks briefly by design and says so
        // in the log when its bound expires, because the alternative is an `async void` that loses the race with
        // process exit and reports nothing.
        Closed += (_, _) => host.GuestLifecycle.StopOnClose(TimeSpan.FromSeconds(30));
        Subtitle.Text = viewModel.Title;
        Redraw();
    }

    private void Redraw()
    {
        LifecycleLine.Text = $"state: {viewModel.State}";
        StartButton.Content = viewModel.StartActionText;
        StartButton.IsEnabled = viewModel.StartActionEnabled;
        StopButton.IsEnabled = viewModel.StopActionEnabled;
        ProbeButton.IsEnabled = viewModel.ProbeActionEnabled;
        // Two sentences, deliberately not merged. The first is the build's *ceiling* -- a limit on what any run
        // from this binary may claim. The second is what *this session* observed, and it is the engine's own
        // words, so a guest that ran is visible here and a guest that did not is not hidden. Printing only the
        // ceiling, as this line used to, made a window that had just booted a guest look identical to one that had
        // started nothing.
        ClaimLine.Text = $"this build may claim: {Pc5.Core.Versioning.BuildInfo.BuildEvidenceCeiling} " +
                        $"(application builds). {Pc5.Core.Versioning.BuildInfo.TruthStatement}.\n" +
                        $"this session observed: {viewModel.Observation}";
        var firmware = viewModel.Firmware;
        FirmwareLine.Text = $"firmware input: {firmware.Status}" +
                            (firmware.DeclaredPayloadBytes is { } size ? $" (declared {size} bytes)" : string.Empty);
        History.Text = string.Join(Environment.NewLine,
            viewModel.History.Select(change => $"{change.Utc:HH:mm:ss.fff}  {change.From} -> {change.To}  ({change.Reason})"));
        Log.Text = viewModel.LogTail();
    }

    private async void OnProbe(object sender, RoutedEventArgs e)
    {
        Capabilities.Text = await Run("probing host and selected-backend readiness", viewModel.RefreshCapabilitiesAsync);
    }

    private async void OnStart(object sender, RoutedEventArgs e)
    {
        Capabilities.Text = await Run($"starting {viewModel.BackendName}", viewModel.StartAsync);
        Redraw();
    }

    private async void OnStop(object sender, RoutedEventArgs e)
    {
        Capabilities.Text = await Run("stopping", viewModel.StopAsync);
        Redraw();
    }

    private async void OnSaveSettings(object sender, RoutedEventArgs e)
    {
        Capabilities.Text = await Run("writing settings", () => Task.Run(() =>
        {
            new Pc5.Core.Configuration.SettingsStore(
                new WindowsSettingsFileQuarantine(),
                System.IO.Path.GetDirectoryName(Pc5.Core.Configuration.Pc5Paths.SettingsFile()))
                .Save(viewModel.Settings);
            return $"settings written for backend {viewModel.Settings.Backend}";
        }));
        Redraw();
    }

    private void OnExit(object sender, RoutedEventArgs e) => Close();

    /// <summary>Runs an operation and returns either its result or the refusal, as text.</summary>
    private static async Task<string> Run(string what, Func<Task<string>> operation)
    {
        try
        {
            return await operation();
        }
        catch (Exception exception)
        {
            return $"{what} did not complete: {exception.Message}";
        }
    }

    private static string Run(string what, Func<string> operation)
    {
        try
        {
            return operation();
        }
        catch (Exception exception)
        {
            return $"{what} did not complete: {exception.Message}";
        }
    }
}
