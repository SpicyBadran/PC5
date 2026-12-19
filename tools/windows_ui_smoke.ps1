[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,

    [Parameter(Mandatory = $true)]
    [string]$Pc5Home
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
    throw "PC5.exe was not found: $Executable"
}

Remove-Item -LiteralPath $Pc5Home -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Pc5Home | Out-Null
$env:PC5_HOME = $Pc5Home
$log = Join-Path $Pc5Home 'logs/pc5.log'
$workingDirectory = Split-Path -Parent $Executable
$process = Start-Process -FilePath $Executable -ArgumentList @('--ui-smoke-test') `
    -WorkingDirectory $workingDirectory -PassThru
$deadline = (Get-Date).AddSeconds(30)
$passed = $false

while ((Get-Date) -lt $deadline) {
    $process.Refresh()
    if (Test-Path -LiteralPath $log -PathType Leaf) {
        $text = Get-Content -LiteralPath $log -Raw
        if ($text.Contains('pc5.ui-smoke.result ok')) {
            $passed = $true
            break
        }
        if ($text.Contains('[app.003]')) { break }
    }
    if ($process.HasExited) { break }
    Start-Sleep -Milliseconds 250
}

if (-not $passed) {
    if (Test-Path -LiteralPath $log -PathType Leaf) {
        Get-Content -LiteralPath $log -Tail 80 | ForEach-Object { Write-Output $_ }
    } else {
        Write-Output 'UI smoke produced no PC5 log.'
    }
    $process.Refresh()
    if (-not $process.HasExited) {
        try { $process.Kill($true); $process.WaitForExit(10000) | Out-Null } catch { }
    }
    throw 'PC5 did not reach the UI smoke success marker; this is a real-window-path failure, not a headless pass.'
}

if (-not $process.WaitForExit(15000)) {
    try { $process.Kill($true); $process.WaitForExit(10000) | Out-Null } catch { }
    throw 'PC5 constructed the WinUI window but did not close cleanly under the UI smoke path.'
}

if ($process.ExitCode -ne 0) {
    Get-Content -LiteralPath $log -Tail 80 | ForEach-Object { Write-Output $_ }
    throw "PC5 UI smoke exited with code $($process.ExitCode)."
}

Write-Output 'PC5 loaded and activated MainWindow.xaml, wrote pc5.ui-smoke.result ok, and exited cleanly.'
Write-Output 'This does not prove a person saw or interacted with a window.'
