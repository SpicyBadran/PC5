using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;
using Pc5.Core.Configuration;

namespace Pc5.App.Platform;

/// <summary>
/// Quarantines the exact malformed settings file that <see cref="SettingsStore"/> parsed, without resolving
/// <c>settings.json</c> a second time at the rename operation.
/// </summary>
/// <remarks>
/// The parser's read handle permits delete sharing so this implementation can rename the open file. A path-only
/// <see cref="File.Move(string, string)"/> could therefore move a replacement installed after parsing. Instead,
/// this opens the current source with delete access and no delete sharing, compares its volume/file id with the
/// parse handle, then renames that same handle relative to an open parent-directory handle. A changed or
/// reparse-point source is refused; the replacement is never moved as though it were the parsed bytes.
/// </remarks>
internal sealed class WindowsSettingsFileQuarantine : ISettingsFileQuarantine
{
    private const uint DeleteAccess = 0x00010000;
    private const uint FileReadAttributes = 0x00000080;
    private const uint FileAddFile = 0x00000002;
    private const uint ShareRead = 0x00000001;
    private const uint ShareWrite = 0x00000002;
    private const uint ShareDelete = 0x00000004;
    private const uint OpenExisting = 3;
    private const uint FileAttributeNormal = 0x00000080;
    private const uint FileFlagOpenReparsePoint = 0x00200000;
    private const uint FileFlagBackupSemantics = 0x02000000;
    private const int FileRenameInfo = 3;
    private const int ErrorFileExists = 80;
    private const int ErrorAlreadyExists = 183;
    private const uint FileAttributeDirectory = 0x00000010;
    private const uint FileAttributeReparsePoint = 0x00000400;

    /// <summary>Last refusal detail for the Windows-only handle/rename regression tests.</summary>
    internal string? LastFailure { get; private set; }

    public SettingsQuarantineMoveResult TryMoveOpenedFile(
        FileStream parsedStream, string sourcePath, string destinationPath)
    {
        LastFailure = null;
        try
        {
            var source = Path.GetFullPath(sourcePath);
            var destination = Path.GetFullPath(destinationPath);
            var directory = Path.GetDirectoryName(destination);
            var name = Path.GetFileName(destination);
            if (string.IsNullOrEmpty(directory) || string.IsNullOrEmpty(name))
            {
                LastFailure = "the destination path has no parent directory or filename";
                return SettingsQuarantineMoveResult.Failed;
            }

            // OPEN_REPARSE_POINT lets the identity check refuse a symlink/reparse-point swap rather than
            // rename its target. The new handle denies delete sharing, pinning the checked source path until
            // SetFileInformationByHandle has renamed this exact object.
            using var fileHandle = CreateFileW(source, DeleteAccess | FileReadAttributes, ShareRead,
                IntPtr.Zero, OpenExisting, FileAttributeNormal | FileFlagOpenReparsePoint, IntPtr.Zero);
            if (fileHandle.IsInvalid)
            {
                LastFailure = $"CreateFileW(source) failed with Win32 error {Marshal.GetLastWin32Error()}";
                return SettingsQuarantineMoveResult.Failed;
            }

            if (!GetFileInformationByHandle(parsedStream.SafeFileHandle, out var parsedInfo))
            {
                LastFailure = $"GetFileInformationByHandle(parsed file) failed with Win32 error {Marshal.GetLastWin32Error()}";
                return SettingsQuarantineMoveResult.Failed;
            }

            if (!GetFileInformationByHandle(fileHandle, out var currentInfo))
            {
                LastFailure = $"GetFileInformationByHandle(current source) failed with Win32 error {Marshal.GetLastWin32Error()}";
                return SettingsQuarantineMoveResult.Failed;
            }

            if (!SameFile(parsedInfo, currentInfo)
                || (currentInfo.FileAttributes & (FileAttributeDirectory | FileAttributeReparsePoint)) != 0)
            {
                LastFailure = "the source path no longer names the parsed, non-reparse file";
                return SettingsQuarantineMoveResult.SourceChanged;
            }

            using var directoryHandle = CreateFileW(directory, FileAddFile | FileReadAttributes,
                ShareRead | ShareWrite | ShareDelete, IntPtr.Zero, OpenExisting,
                FileFlagBackupSemantics, IntPtr.Zero);
            if (directoryHandle.IsInvalid)
            {
                LastFailure = $"CreateFileW(destination directory) failed with Win32 error {Marshal.GetLastWin32Error()}";
                return SettingsQuarantineMoveResult.Failed;
            }

            var result = RenameHandleWithoutOverwrite(fileHandle, directoryHandle, name, destination, out var failure);
            LastFailure = failure;
            return result;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException
                                             or ArgumentException or NotSupportedException
                                             or System.Security.SecurityException)
        {
            LastFailure = $"{exception.GetType().Name}: {exception.Message}";
            return SettingsQuarantineMoveResult.Failed;
        }
    }

    private static SettingsQuarantineMoveResult RenameHandleWithoutOverwrite(
        SafeFileHandle fileHandle, SafeFileHandle directoryHandle, string destinationName, string destinationPath,
        out string? failure)
    {
        failure = null;
        var fileName = Encoding.Unicode.GetBytes(destinationName);
        var rootDirectoryOffset = IntPtr.Size;
        var fileNameLengthOffset = rootDirectoryOffset + IntPtr.Size;
        var fileNameOffset = fileNameLengthOffset + sizeof(uint);
        // Leave room beyond the variable filename bytes for the native structure's WCHAR[1] member and
        // trailing alignment. The length field still describes only the UTF-16 filename itself.
        var bufferLength = checked(fileNameOffset + fileName.Length + IntPtr.Size);
        var buffer = Marshal.AllocHGlobal(bufferLength);
        try
        {
            // FILE_RENAME_INFO begins with BOOLEAN ReplaceIfExists, HANDLE RootDirectory, DWORD
            // FileNameLength, then the UTF-16 filename. The name is relative to the open parent handle.
            Marshal.WriteInt32(buffer, 0, 0);
            Marshal.WriteIntPtr(buffer, rootDirectoryOffset, directoryHandle.DangerousGetHandle());
            Marshal.WriteInt32(buffer, fileNameLengthOffset, fileName.Length);
            Marshal.Copy(fileName, 0, IntPtr.Add(buffer, fileNameOffset), fileName.Length);

            var moved = SetFileInformationByHandle(fileHandle, FileRenameInfo, buffer, checked((uint)bufferLength));
            // RootDirectory is embedded as a raw handle in FILE_RENAME_INFO rather than passed as a P/Invoke
            // argument, so keep its SafeFileHandle alive until the native call has consumed the buffer.
            GC.KeepAlive(directoryHandle);
            if (moved)
            {
                return SettingsQuarantineMoveResult.Moved;
            }

            var error = Marshal.GetLastWin32Error();
            var destinationExists = error is ErrorFileExists or ErrorAlreadyExists
                                    || File.Exists(destinationPath) || Directory.Exists(destinationPath);
            failure = $"SetFileInformationByHandle(FileRenameInfo) failed with Win32 error {error}"
                + (destinationExists ? "; the destination already exists" : string.Empty);
            return destinationExists
                ? SettingsQuarantineMoveResult.DestinationExists
                : SettingsQuarantineMoveResult.Failed;
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }

    private static bool SameFile(ByHandleFileInformation left, ByHandleFileInformation right) =>
        left.VolumeSerialNumber == right.VolumeSerialNumber
        && left.FileIndexHigh == right.FileIndexHigh
        && left.FileIndexLow == right.FileIndexLow;

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeFileTime
    {
        public uint Low;
        public uint High;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ByHandleFileInformation
    {
        public uint FileAttributes;
        public NativeFileTime CreationTime;
        public NativeFileTime LastAccessTime;
        public NativeFileTime LastWriteTime;
        public uint VolumeSerialNumber;
        public uint FileSizeHigh;
        public uint FileSizeLow;
        public uint NumberOfLinks;
        public uint FileIndexHigh;
        public uint FileIndexLow;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true, EntryPoint = "CreateFileW")]
    private static extern SafeFileHandle CreateFileW(
        string fileName, uint desiredAccess, uint shareMode, IntPtr securityAttributes,
        uint creationDisposition, uint flagsAndAttributes, IntPtr templateFile);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetFileInformationByHandle(
        SafeFileHandle fileHandle, out ByHandleFileInformation fileInformation);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetFileInformationByHandle(
        SafeFileHandle fileHandle, int fileInformationClass, IntPtr fileInformation, uint bufferSize);
}
