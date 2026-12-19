using Pc5.Core.Errors;
using Pc5.Core.Lifecycle;
using Pc5.Core.Logging;

namespace Pc5.Core.Execution;

/// <summary>
/// The engine PC5 composes when the settings name a backend this build does not have.
///
/// It exists so that the refusal is a *state* rather than a crash or a substitution. Two other answers were
/// available and both are worse: throwing from <c>HostComposition</c> would stop the window opening over a typo
/// in a file, and quietly composing <see cref="Pc5TestBackend"/> would show a person a lifecycle they had not
/// asked for — which is how a settings mistake becomes a claim. Here the application starts, the state machine
/// says <see cref="ExecutionState.Unsupported"/>, and every operation that would run something refuses with the
/// name that was asked for.
///
/// The ceiling is <see cref="EvidenceLevel.Research"/>: nothing this type does can be evidence of anything, and
/// declaring it that low is what makes <see cref="GetStatusAsync"/> say so in the same sentence a UI would print.
/// </summary>
public sealed class UnsupportedBackend : IExecutionEngine
{
    private readonly string requested;
    private readonly ExecutionStateMachine machine;
    private readonly ILog? log;

    public UnsupportedBackend(string requested, ExecutionStateMachine? machine = null, ILog? log = null)
    {
        this.requested = string.IsNullOrWhiteSpace(requested) ? "(blank)" : requested.Trim();
        this.machine = machine ?? new ExecutionStateMachine();
        this.log = log;
    }

    /// <summary>The name from the settings, verbatim, so a reader can compare it with what the build composes.</summary>
    public string RequestedBackendId => requested;

    public string Id => $"unsupported:{requested}";

    public string DisplayName => $"backend `{requested}` is not in this build (not PS5)";

    public EvidenceLevel MaximumEvidenceLevel => EvidenceLevel.Research;

    public Task<HostSupportResult> ProbeAsync(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (machine.Current == ExecutionState.NotInitialized)
        {
            machine.MoveTo(
                ExecutionState.Unsupported,
                $"`{requested}` names no engine this build composes; the settings file needs correcting");
        }

        log?.Warn("exec.017", $"refused: no engine named `{requested}`");
        return Task.FromResult(new HostSupportResult(
            false,
            $"no execution backend named `{requested}` is composed by this build",
            EvidenceLevel.Research));
    }

    // Every refusing member below goes through one helper, and the helpers' *throwing* is the point: an
    // engine that returned a faulted task would let a caller await it later, or not at all, and the state
    // machine would be left saying `Unsupported` while the operation's failure sat unread in a task.
    public Task InitializeAsync(ExecutionConfiguration configuration, CancellationToken cancellationToken = default)
        => RefuseAsync<object>("initialize");

    public Task StartAsync(CancellationToken cancellationToken = default) => RefuseAsync<object>("start");

    public Task StopAsync(CancellationToken cancellationToken = default) => RefuseAsync<object>("stop");

    public Task<PauseHandle> PauseAsync(CancellationToken cancellationToken = default)
        => RefuseAsync<PauseHandle>("pause");

    public Task ResumeAsync(PauseHandle handle, CancellationToken cancellationToken = default)
        => RefuseAsync<object>("resume");

    public Task<ExecutionStatus> GetStatusAsync(CancellationToken cancellationToken = default) =>
        Task.FromResult(new ExecutionStatus
        {
            State = machine.Current,
            Guest = GuestKind.None,
            Level = EvidenceLevel.Research,
            BackendId = Id,
            Detail = $"no engine named `{requested}` exists in this build; nothing was started and nothing is "
                     + "running, and the settings file is where to look",
        });

    /// <summary>Refused before a state could be entered, so no status can read as a partial success.</summary>
    private Task<T> RefuseAsync<T>(string verb) => throw new Pc5Exception(
        Pc5ErrorCategory.Configuration,
        $"{verb} refused: this build composes no backend named `{requested}`",
        "set backend to the id of an engine this build has, or add that engine and its tests; PC5 will not run a "
        + "different backend because it was asked for one it does not have");
}
