using Pc5.Core.Configuration;
using Pc5.Core.Diagnostics;
using Pc5.Core.Errors;
using Pc5.Core.Execution;
using Pc5.Core.Firmware;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;
using Pc5.Core.Versioning;

namespace Pc5.App.ViewModels;

/// <summary>
/// Everything the window shows, computed outside the window. This is the one place where
/// PC5's lifecycle, host report and status string meet, which keeps the claim surface in a
/// single file a reviewer can read: the line at the bottom is what this build may assert, and
/// it comes from <see cref="ExecutionStatus.AllowableClaim"/>, never from the UI.
/// </summary>
public sealed class LifecycleViewModel
{
    private readonly HostComposition host;

    public LifecycleViewModel(HostComposition host)
    {
        this.host = host;
        host.Machine.Changed += _ => Changed?.Invoke();
    }

    /// <summary>The view raises this instead of polling; the values still come from the core.</summary>
    public event Action? Changed;

    public Pc5Settings Settings => host.Settings;

    public string Title => BuildInfo.Describe();

    public ExecutionState State => host.Machine.Current;

    public IReadOnlyList<StateChange> History => host.Machine.History;

    public FirmwareArtifactReport Firmware => FirmwareArtifactProbe.DescribePresence(host.Settings.FirmwarePath);

    public async Task<string> RefreshCapabilitiesAsync()
    {
        var probe = host.Services.Resolve<IHostCapabilityProbe>();
        var capabilities = await probe.DetectAsync();
        var directory = Pc5Paths.ReportsDirectory();
        System.IO.Directory.CreateDirectory(directory);
        var path = System.IO.Path.Combine(directory, $"host-capabilities-{DateTime.UtcNow:yyyyMMdd-HHmmss}.txt");
        await File.WriteAllTextAsync(path, HostCapabilityReport.ToText(capabilities));
        host.Log.Info("ui.001", $"host capability report written to {path}");
        return await File.ReadAllTextAsync(path);
    }

    /// <summary>The engine the settings selected, for a button label that cannot lie about what it starts.</summary>
    public string BackendName => host.Services.Resolve<IExecutionEngine>().DisplayName;

    /// <summary>
    /// What this session observed, in the engine's own claim sentence, or the words for having observed nothing.
    /// The window prints it; this type does not compose it.
    /// </summary>
    public string Observation => host.GuestLifecycle.ClaimLine;

    /// <summary>
    /// Start what the settings selected and return the claim its status supports.
    ///
    /// The method used to be called `StartTestBackendAsync` and to build the configuration itself, which were both
    /// true of the previous build and are both false of this one: the engine is now whichever the settings name, and
    /// a guest run needs an image, a marker and a timeout that belong to a plan, not to a view model. The
    /// lifecycle is entered through <see cref="Pc5.Core.Execution.GuestSession"/>, which owns the one-at-a-time gate
    /// and the cancellation, and this method keeps only what a view model is for: asking, and returning text.
    /// </summary>
    public Task<string> StartAsync() => host.GuestLifecycle.StartAsync();

    /// <summary>
    /// Stop the lifecycle, and report the engine's status afterwards rather than a sentence written here.
    ///
    /// The previous version returned the literal <c>"stopped. no guest of any kind is running"</c>. That was true
    /// of every run this build had ever had, which is exactly why it was safe to hard-code and why it cannot
    /// survive: after the application has started a guest, the same words would be a falsehood printed by the
    /// button that stopped it. What is true now is the status's own claim, and the state it was taken in.
    /// </summary>
    public async Task<string> StopAsync()
    {
        var claim = await host.GuestLifecycle.StopAsync();
        Changed?.Invoke();
        return claim;
    }

    public string LogTail(int lines = 40) => host.Log.Tail(lines);
}
