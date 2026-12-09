namespace Pc5.Core.Configuration;

/// <summary>The outcome of attempting to move malformed settings without replacing prior evidence.</summary>
public enum SettingsQuarantineMoveResult
{
    Moved,
    DestinationExists,
    SourceChanged,
    Failed,
}

/// <summary>
/// Moves malformed settings to a non-overwriting quarantine destination. Windows app composition supplies a
/// handle-bound implementation; the interface keeps that platform behavior out of the portable core.
/// </summary>
public interface ISettingsFileQuarantine
{
    SettingsQuarantineMoveResult TryMoveOpenedFile(
        FileStream parsedStream, string sourcePath, string destinationPath);
}

/// <summary>The path-based implementation used by non-Windows core tests.</summary>
internal sealed class PathSettingsFileQuarantine : ISettingsFileQuarantine
{
    public SettingsQuarantineMoveResult TryMoveOpenedFile(
        FileStream parsedStream, string sourcePath, string destinationPath)
    {
        try
        {
            File.Move(sourcePath, destinationPath);
            return SettingsQuarantineMoveResult.Moved;
        }
        catch (IOException) when (File.Exists(destinationPath) || Directory.Exists(destinationPath))
        {
            return SettingsQuarantineMoveResult.DestinationExists;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                             or ArgumentException or NotSupportedException
                                             or System.Security.SecurityException)
        {
            return SettingsQuarantineMoveResult.Failed;
        }
    }
}
