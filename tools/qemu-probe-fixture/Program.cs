using System.Diagnostics;
using System.Text;

internal static class Program
{
    private const int StreamLimit = 8_192;

    private static int Main(string[] args)
    {
        if (args.Length == 1 && string.Equals(args[0], "--fixture-descendant", StringComparison.Ordinal))
        {
            // A child process with no output; the selector's over-limit refusal must reap the entire tree.
            Thread.Sleep(TimeSpan.FromSeconds(30));
            return 0;
        }

        var processPath = Environment.ProcessPath ?? string.Empty;
        var name = Path.GetFileName(processPath);
        var namedControlPath = processPath.Contains(
            Path.Combine("program-files-x86", "qemu"), StringComparison.OrdinalIgnoreCase);
        if (string.Equals(name, "qemu-system-x86_64.exe", StringComparison.OrdinalIgnoreCase) && namedControlPath)
        {
            // The sole positive control: candidate selection reaches this named location only after rejecting
            // both output floods and the plausible nonzero banner, and this executable answers the real probe.
            Console.WriteLine("QEMU emulator version 9.9.0 fixture-selected");
            Console.Out.Flush();
            return 0;
        }

        if (string.Equals(name, "qemu-system-x86_64.exe", StringComparison.OrdinalIgnoreCase))
        {
            // Two hostile candidates use this same executable under distinct named roots. One floods stdout,
            // the other floods stderr. Both keep a descendant alive so the Windows helper has to kill and reap
            // the actual process tree rather than merely rejecting the banner.
            var stderrCandidate = processPath.Contains(
                Path.Combine("program-files", "qemu"), StringComparison.OrdinalIgnoreCase);
            RecordProcessTree(processPath);
            const string prefix = "QEMU emulator version ";
            var bytes = Encoding.ASCII.GetBytes(prefix + new string('x', StreamLimit + 1 - prefix.Length));
            var output = stderrCandidate ? Console.OpenStandardError() : Console.OpenStandardOutput();
            output.Write(bytes);
            output.Flush();
            Thread.Sleep(TimeSpan.FromSeconds(30));
            return 0;
        }

        if (string.Equals(name, "qemu.exe", StringComparison.OrdinalIgnoreCase))
        {
            // A plausible banner with a failing exit is not an accepted candidate.
            Console.WriteLine("QEMU emulator version 9.9.0 fixture-nonzero");
            Console.Out.Flush();
            return 23;
        }

        // Any path other than the designated Program Files x86 control must fail closed. This prevents an
        // unexpected PATH or install-root candidate from becoming a second valid answer in the selector test.
        Console.WriteLine("QEMU emulator version 9.9.0 fixture-unexpected-path");
        Console.Out.Flush();
        return 29;
    }

    private static void RecordProcessTree(string processPath)
    {
        var pidFile = Environment.GetEnvironmentVariable("PC5_QEMU_PROBE_FIXTURE_PID_FILE");
        if (string.IsNullOrWhiteSpace(pidFile))
        {
            return;
        }

        using var child = Process.Start(new ProcessStartInfo(processPath)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            ArgumentList = { "--fixture-descendant" },
        });
        if (child is null)
        {
            throw new InvalidOperationException("the QEMU probe fixture could not start its descendant");
        }

        var parentPid = Environment.ProcessId;
        File.AppendAllText(
            pidFile,
            parentPid.ToString(System.Globalization.CultureInfo.InvariantCulture) + Environment.NewLine
            + child.Id.ToString(System.Globalization.CultureInfo.InvariantCulture) + Environment.NewLine,
            Encoding.ASCII);
    }
}
