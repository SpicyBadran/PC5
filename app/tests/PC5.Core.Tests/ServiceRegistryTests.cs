using Pc5.Core.Errors;
using Pc5.Core.Services;
using Xunit;

namespace Pc5.Core.Tests;

/// <summary>
/// M24's contract line, expressed as an executable: "a service contract registered twice throws at
/// composition time instead of winning by order".
///
/// The reason this file exists is a sentence that was written in `docs/architecture/roadmap.json`
/// before it was checked. The note claimed every line of M24 was asserted by a test in this project;
/// grepping for the assertion found none — the registry does refuse a duplicate
/// (`ServiceRegistry.Register`), but only a Python gate over `App.xaml.cs` spoke about it, and that
/// gate checks the composition root contains no second registration. It cannot see the refusal, so
/// the rule the milestone names was carried by prose. This is the half that was missing, not a
/// restatement of the half that existed.
///
/// `PC5.App`'s composition root itself cannot be executed here: it needs a desktop session, which is
/// M23's host-only line and stays there. What can run on any host is the registry the root uses, so
/// that is what is pinned.
/// </summary>
public class ServiceRegistryTests
{
    private sealed class FirstOwner : IEngine
    {
    }

    private sealed class SecondOwner : IEngine
    {
    }

    private sealed class StorageOwner : IStorage
    {
    }

    /// <summary>Contracts stand in for the real ones on purpose: the registry keys on the type it is
    /// given, and a test that reached through `IExecutionEngine` would couple a unit test to the
    /// execution subsystem's shape for no additional truth.</summary>
    private interface IEngine
    {
    }

    private interface IStorage
    {
    }

    [Fact]
    public void RegisteringTheSameContractTwiceThrowsInsteadOfWinningByOrder()
    {
        var registry = new ServiceRegistry();
        var first = new FirstOwner();
        registry.Register<IEngine>(first);

        var thrown = Assert.Throws<Pc5Exception>(() => registry.Register<IEngine>(new SecondOwner()));

        // The message is part of the contract, because this is the error a developer meets at
        // startup with no debugger attached: it has to name the contract, the current owner and
        // which registration to remove.
        Assert.Contains("IEngine", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("already registered", thrown.Message, StringComparison.Ordinal);
        // Not `Assert.Contains("FirstOwner", …)`: that passes if the sentence merely mentions the
        // existing owner somewhere, including in a clause that blames it for the newcomer. The owner
        // has to be the noun the phrase "already registered by" actually governs — which is the
        // assertion that failed, on the message this file was written against.
        const string phrase = "already registered by ";
        var at = thrown.Message.IndexOf(phrase, StringComparison.Ordinal);
        Assert.True(at >= 0, $"the message does not use the phrase at all: {thrown.Message}");
        // Guarded rather than assumed, because `at` is -1 until the line above throws, and a
        // `Substring` that runs off the end would report an ArgumentOutOfRange instead of this
        // assertion's sentence — which is the whole point of writing the assertion down.
        if (at >= 0)
        {
            // `Assert.StartsWith` is not used: xunit's overloads are (string, string) and
            // (char, string), so the three-argument call below resolved to a Memory<char> overload and
            // failed to compile on the runner (CS1503, EXP-AA). A failing test has to fail with its own
            // message, so the check is spelled out.
            var governed = thrown.Message.Substring(at + phrase.Length);
            Assert.True(governed.StartsWith("FirstOwner", StringComparison.Ordinal),
                        "the refusal named the registration being refused as the existing owner: "
                        + thrown.Message);
        }
        Assert.Contains("SecondOwner", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("remove the duplicate", thrown.NextStep, StringComparison.Ordinal);
        // …and the next step has to say which of the two registrations to delete, because "one
        // contract, one owner" alone does not distinguish removing this line from removing the first.
        Assert.Contains("rather than the first", thrown.NextStep, StringComparison.Ordinal);
        Assert.Equal(Pc5ErrorCategory.Internal, thrown.Category);

        // And the refusal must be a refusal, not a replacement: whoever registered first still owns
        // the contract, so a duplicated line cannot change behaviour by being later in the file.
        Assert.Same(first, registry.Resolve<IEngine>());
    }

    [Fact]
    public void OneContractPerOwnerStillAllowsDistinctContracts()
    {
        var registry = new ServiceRegistry();
        registry.Register<IEngine>(new FirstOwner());
        registry.Register<IStorage>(new StorageOwner());

        Assert.NotNull(registry.Resolve<IEngine>());
        Assert.NotNull(registry.Resolve<IStorage>());
        Assert.Equal(new[] { "IEngine", "IStorage" }, registry.Registered.ToArray());
    }

    [Fact]
    public void ResolvingAMissingContractIsAProgrammingErrorNotANull()
    {
        var registry = new ServiceRegistry();

        var thrown = Assert.Throws<Pc5Exception>(() => registry.Resolve<IEngine>());
        Assert.Contains("no service registered", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("does not substitute a stand-in", thrown.NextStep, StringComparison.Ordinal);
        Assert.Equal(Pc5ErrorCategory.Internal, thrown.Category);

        // The non-throwing form has to agree with the throwing one, or a caller that "checked first"
        // would be reading a different policy than the one the composition root enforces.
        Assert.False(registry.TryResolve<IEngine>(out var missing));
        Assert.Null(missing);
        Assert.Empty(registry.Registered);
    }

    [Fact]
    public void RegisteringNothingIsRefusedBeforeItCanBecomeASilentOwner()
    {
        var registry = new ServiceRegistry();

        Assert.Throws<ArgumentNullException>(() => registry.Register<IEngine>(null!));
        Assert.Empty(registry.Registered);
    }
}
