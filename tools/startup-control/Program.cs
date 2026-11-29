using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading;

namespace Pc5.Tools.StartupControl
{
    // PC5's positive control. Everything this program does exists to answer one question in a way that
    // cannot be confused with an answer about PC5: what does a *successful* managed startup look like to
    // the three instruments the launch step uses?
    //
    //   1. the marker line it prints from managed code, which is what "managed entry" means here;
    //   2. the CoreCLR startup log the step asks for with DOTNET_LogFile — read from inside the process
    //      at entry, so the answer does not depend on when the parent happens to look;
    //   3. the module list, taken both from inside (this process's own modules) and, by the parent, from
    //      outside while this process still holds. If the parent's outside view reports coreclr.dll for
    //      a program that has demonstrably entered managed code, the collector works; if it does not, the
    //      collector is the suspect and PC5's silence cannot be blamed on the runtime.
    //
    // It has no reference to PC5, no Windows-only API, and no ability to fail in a way that changes
    // anything outside its own output file.
    //
    // The shape of this file is a decision, not a style: it declares an explicit `Program` class with an
    // explicit `Main` and repeats every `using` its body needs. Run `46253068873` found out why. The
    // first version of this fixture used top-level statements under a file-scoped namespace (CS8803: a
    // file with a namespace declaration cannot hold top-level statements) and named `RuntimeInformation`
    // without importing `System.Runtime.InteropServices` (CS0103) — so `dotnet build` exited 1, the
    // control never started, and the one instrument whose whole job was to say whether the *others* could
    // speak was silent for a reason of its own. No gate on this host can compile C#, so the file is now
    // written in the plainest form that exists and is checked statically by
    // `tests/test_pc5_app_structure.py::LaunchEvidenceTests`.

    internal static class Program
    {
        private static int Main(string[] args)
        {
            var options = ParseArguments(args);
            var controlId = options.GetValueOrDefault("control-id", "unset");
            var recordPath = options.GetValueOrDefault("record", "");
            var holdMs = int.TryParse(options.GetValueOrDefault("hold", "0"), out var parsedHold)
                ? Math.Clamp(parsedHold, 0, 60000)
                : 0;

            // The marker first, and flushed: a program that wrote its record but died before printing would
            // make the marker meaningless as a witness of *entry*.
            Console.Out.WriteLine("pc5.control.entry " + controlId);
            Console.Out.Flush();

            var process = Process.GetCurrentProcess();
            var modules = new List<string>();
            var moduleError = "none";
            var moduleCount = 0;
            try
            {
                foreach (ProcessModule module in process.Modules)
                {
                    moduleCount++;
                    if (modules.Count < 200)
                    {
                        modules.Add(module.ModuleName + "|" + module.FileName);
                    }
                }
            }
            catch (Exception exception)
            {
                moduleError = exception.GetType().Name + ": " + exception.Message;
            }

            var clrLog = Environment.GetEnvironmentVariable("DOTNET_LogFile") ?? "";
            var clrLogState = "not_configured";
            long clrLogBytes = -1;
            if (clrLog.Length > 0)
            {
                if (!File.Exists(clrLog))
                {
                    clrLogState = "absent";
                }
                else
                {
                    try
                    {
                        clrLogBytes = new FileInfo(clrLog).Length;
                        clrLogState = clrLogBytes > 0 ? "populated" : "empty";
                    }
                    catch (Exception exception)
                    {
                        clrLogState = "unreadable: " + exception.GetType().Name;
                    }
                }
            }

            var tpa = AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES") as string ?? "";
            var tpaEntries = tpa.Length == 0
                ? Array.Empty<string>()
                : tpa.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries);

            var record = new Dictionary<string, object>
            {
                ["control_id"] = controlId,
                ["managed_entry"] = true,
                ["marker"] = "pc5.control.entry " + controlId,
                ["process_id"] = process.Id,
                ["framework_description"] = RuntimeInformation.FrameworkDescription,
                ["os_architecture"] = RuntimeInformation.OSArchitecture.ToString(),
                ["process_architecture"] = RuntimeInformation.ProcessArchitecture.ToString(),
                ["assembly_location"] = typeof(Program).Assembly.Location,
                ["main_module"] = SafeMainModule(process),
                ["modules_total"] = moduleCount,
                ["modules_error"] = moduleError,
                ["modules_coreclr"] = ModulesContain(modules, "coreclr.dll") ? "yes" : "no",
                ["modules_hostpolicy"] = ModulesContain(modules, "hostpolicy.dll") ? "yes" : "no",
                ["modules_hostfxr"] = ModulesContain(modules, "hostfxr.dll") ? "yes" : "no",
                ["modules"] = modules,
                ["tpa_entries"] = tpaEntries.Length,
                ["dotnet_log_file"] = clrLog,
                ["dotnet_log_level"] = Environment.GetEnvironmentVariable("DOTNET_LogLevel") ?? "",
                ["clr_log_state_at_entry"] = clrLogState,
                ["clr_log_bytes_at_entry"] = clrLogBytes,
                ["written_at"] = DateTimeOffset.UtcNow.ToString("O"),
            };

            var wrote = true;
            if (recordPath.Length > 0)
            {
                try
                {
                    var directory = Path.GetDirectoryName(Path.GetFullPath(recordPath));
                    if (directory is not null)
                    {
                        Directory.CreateDirectory(directory);
                    }

                    File.WriteAllText(recordPath,
                        JsonSerializer.Serialize(record, new JsonSerializerOptions { WriteIndented = false }));
                }
                catch (Exception exception)
                {
                    wrote = false;
                    Console.Error.WriteLine("pc5.control.record-write-failed "
                        + exception.GetType().Name + ": " + exception.Message);
                }
            }

            if (holdMs > 0)
            {
                // Held so the parent can enumerate this process's modules from outside, which is the exact
                // operation the launch step performs on PC5.exe at its deadline.
                Thread.Sleep(holdMs);
            }

            return wrote ? 0 : 3;
        }

        private static bool ModulesContain(IReadOnlyList<string> moduleLines, string needle)
        {
            for (var index = 0; index < moduleLines.Count; index++)
            {
                if (moduleLines[index].Contains(needle, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }

            return false;
        }

        private static string SafeMainModule(Process process)
        {
            try
            {
                return process.MainModule?.FileName ?? "unknown";
            }
            catch (Exception exception)
            {
                return "unavailable: " + exception.GetType().Name;
            }
        }

        private static Dictionary<string, string> ParseArguments(string[] args)
        {
            var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (var index = 0; index + 1 < args.Length; index += 2)
            {
                if (args[index].StartsWith("--", StringComparison.Ordinal))
                {
                    values[args[index].Substring(2)] = args[index + 1];
                }
            }

            return values;
        }
    }
}
