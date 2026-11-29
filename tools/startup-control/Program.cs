using System.Diagnostics;
using System.Text.Json;

namespace Pc5.Tools.StartupControl;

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

var options = Parse(args);
var controlId = options.GetValueOrDefault("control-id", "unset");
var recordPath = options.GetValueOrDefault("record", "");
var holdMs = int.TryParse(options.GetValueOrDefault("hold", "0"), out var parsed) ? Math.Clamp(parsed, 0, 60000) : 0;

// The marker first, and flushed: a program that wrote its record but died before printing would make
// the marker meaningless as a witness of *entry*.
Console.Out.WriteLine($"pc5.control.entry {controlId}");
Console.Out.Flush();

var process = Process.GetCurrentProcess();
var modules = new List<string>();
string moduleError = "none";
int moduleCount = 0;
try
{
    foreach (ProcessModule module in process.Modules)
    {
        moduleCount++;
        if (modules.Count < 200)
        {
            modules.Add($"{module.ModuleName}|{module.FileName}");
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

var tpa = (AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES") as string) ?? "";
var tpaEntries = tpa.Length == 0 ? Array.Empty<string>() : tpa.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries);

var record = new Dictionary<string, object>
{
    ["control_id"] = controlId,
    ["managed_entry"] = true,
    ["marker"] = $"pc5.control.entry {controlId}",
    ["process_id"] = process.Id,
    ["framework_description"] = RuntimeInformation.FrameworkDescription,
    ["os_architecture"] = RuntimeInformation.OSArchitecture.ToString(),
    ["process_architecture"] = RuntimeInformation.ProcessArchitecture.ToString(),
    ["assembly_location"] = typeof(Program).Assembly.Location,
    ["main_module"] = SafeMainModule(process),
    ["modules_total"] = moduleCount,
    ["modules_error"] = moduleError,
    ["modules_coreclr"] = modules.Any(name => Contains(name, "coreclr.dll")) ? "yes" : "no",
    ["modules_hostpolicy"] = modules.Any(name => Contains(name, "hostpolicy.dll")) ? "yes" : "no",
    ["modules_hostfxr"] = modules.Any(name => Contains(name, "hostfxr.dll")) ? "yes" : "no",
    ["modules"] = modules,
    ["tpa_entries"] = tpaEntries.Length,
    ["dotnet_log_file"] = clrLog,
    ["dotnet_log_level"] = Environment.GetEnvironmentVariable("DOTNET_LogLevel") ?? "",
    ["clr_log_state_at_entry"] = clrLogState,
    ["clr_log_bytes_at_entry"] = clrLogBytes,
    ["written_at"] = DateTimeOffset.UtcNow.ToString("O"),
};

var wrote = true;
var writeError = "";
if (recordPath.Length > 0)
{
    try
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(recordPath))!);
        File.WriteAllText(recordPath, JsonSerializer.Serialize(record, new JsonSerializerOptions { WriteIndented = false }));
    }
    catch (Exception exception)
    {
        wrote = false;
        writeError = exception.GetType().Name + ": " + exception.Message;
        Console.Error.WriteLine("pc5.control.record-write-failed " + writeError);
    }
}

if (holdMs > 0)
{
    // Held so the parent can enumerate this process's modules from outside, which is the exact
    // operation the launch step performs on PC5.exe at its deadline.
    Thread.Sleep(holdMs);
}

return wrote ? 0 : 3;

static string SafeMainModule(Process process)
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

static bool Contains(string moduleLine, string needle)
    => moduleLine.Contains(needle, StringComparison.OrdinalIgnoreCase);

static Dictionary<string, string> Parse(string[] args)
{
    var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    for (var index = 0; index + 1 < args.Length; index += 2)
    {
        if (args[index].StartsWith("--", StringComparison.Ordinal))
        {
            values[args[index][2..]] = args[index + 1];
        }
    }
    return values;
}
