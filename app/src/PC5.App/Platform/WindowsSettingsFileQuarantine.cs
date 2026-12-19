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
/// parse handle, then renames that same handle to a non-overwriting, fully-qualified quarantine path. A changed
/// or reparse-point source is refused; the replacement is never moved as though it were the parsed bytes.
/// </remarks>
internal sealed class WindowsSettingsFileQuarantine : ISettingsFileQuarantine
{
    private const uint DeleteAccess = 0x00010000;
    private const uint FileReadAttributes = 0x00000080;
    private const uint ShareRead = 0x00000001;
    private const uint OpenExisting = 3;
    private const uint FileAttributeNormal = 0x00000080;
    private const uint FileFlagOpenReparsePoint = 0x00200000;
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

            var result = RenameHandleWithoutOverwrite(fileHandle, destination, out var failure);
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
        SafeFileHandle fileHandle, string destinationPath, out string? failure)
    {
        failure = null;
        var fileName = Encoding.Unicode.GetBytes(destinationPath);
        var rootDirectoryOffset = Marshal.OffsetOf<FileRenameInfoHeader>(nameof(FileRenameInfoHeader.RootDirectory)).ToInt32();
        var fileNameLengthOffset = Marshal.OffsetOf<FileRenameInfoHeader>(nameof(FileRenameInfoHeader.FileNameLength)).ToInt32();
        var fileNameOffset = fileNameLengthOffset + sizeof(uint);
        // FileName is NUL-terminated even though FileNameLength excludes that terminator. Zero the native buffer
        // first so its final WCHAR is NUL and any structure padding is deterministic.
        var bufferLength = Math.Max(Marshal.SizeOf<FileRenameInfoHeader>(),
            checked(fileNameOffset + fileName.Length + sizeof(char)));
        var buffer = Marshal.AllocHGlobal(bufferLength);
        try
        {
            Marshal.Copy(new byte[bufferLength], 0, buffer, bufferLength);
            // FILE_RENAME_INFO begins with BOOLEAN ReplaceIfExists, HANDLE RootDirectory, DWORD
            // FileNameLength, then the UTF-16 filename. A null RootDirectory requires a fully-qualified path.
            Marshal.WriteInt32(buffer, 0, 0);
            Marshal.WriteIntPtr(buffer, rootDirectoryOffset, IntPtr.Zero);
            Marshal.WriteInt32(buffer, fileNameLengthOffset, fileName.Length);
            Marshal.Copy(fileName, 0, IntPtr.Add(buffer, fileNameOffset), fileName.Length);

            var moved = SetFileInformationByHandle(fileHandle, FileRenameInfo, buffer, checked((uint)bufferLength));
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
    private struct FileRenameInfoHeader
    {
        public uint ReplaceIfExists;
        public IntPtr RootDirectory;
        public uint FileNameLength;
    }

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
