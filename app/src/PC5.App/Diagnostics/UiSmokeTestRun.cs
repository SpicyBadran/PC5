using System;
using System.Linq;

namespace Pc5.App.Diagnostics;

/// <summary>
/// Requests a real WinUI window path for automated Windows smoke testing. This path deliberately
/// initializes and activates <see cref="Pc5.App.MainWindow"/> before closing it; the headless diagnostics
/// path does not load the window XAML and therefore cannot detect XAML runtime failures.
/// </summary>
public static class UiSmokeTestRun
{
    public const string Argument = "--ui-smoke-test";
    public const string ResultMarker = "pc5.ui-smoke.result";
    public const string PassedLine = ResultMarker + " ok";

    public static bool Requested() =>
        Environment.GetCommandLineArgs().Any(a => string.Equals(a, Argument, StringComparison.Ordinal));
}
