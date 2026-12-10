#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('(?i)^[0-9a-f]{40}$')]
    [string]$ExpectedCommit,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[1-9][0-9]{0,19}$')]
    [string]$ExpectedRunId,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 2147483647)]
    [int]$ExpectedRunAttempt,

    [string]$ArtifactDirectory = $PSScriptRoot,

    [switch]$VerifyOnly,

    [string]$EvidenceParent
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Published output is currently about 65 MiB. These generous ceilings keep a corrupt or hostile
# extracted folder from making Windows PowerShell allocate unbounded metadata or hash arbitrary data.
$script:MaximumArtifactEntries = 8192
$script:MaximumArtifactFiles = 4096
$script:MaximumArtifactBytes = [long](1GB)
$script:MaximumManifestBytes = 1MB
$script:MaximumMetadataBytes = 64KB
$script:MaximumManifestPathCharacters = 2048

function Assert-PlainFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Label
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Label is missing: $Path"
    }

    $item = Get-Item -LiteralPath $Path -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "$Label is a reparse point; refusing to follow it: $Path"
    }

    return $item
}

function Get-SafeArtifactFiles {
    param([Parameter(Mandatory = $true)][string]$Root)

    $pending = [System.Collections.Generic.Stack[string]]::new()
    $files = [System.Collections.Generic.List[object]]::new()
    $entryCount = 0
    $totalBytes = [long]0
    $pending.Push($Root)

    while ($pending.Count -gt 0) {
        $directory = $pending.Pop()
        Get-ChildItem -LiteralPath $directory -Force -ErrorAction Stop | ForEach-Object {
            $entry = $_
            $entryCount++
            if ($entryCount -gt $script:MaximumArtifactEntries) {
                throw "Artifact contains more than $($script:MaximumArtifactEntries) filesystem entries"
            }
            if (($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "The artifact contains a reparse point; refusing to follow it: $($entry.FullName)"
            }

            if ($entry.PSIsContainer) {
                $pending.Push($entry.FullName)
            }
            else {
                if ($files.Count -ge $script:MaximumArtifactFiles) {
                    throw "Artifact contains more than $($script:MaximumArtifactFiles) files"
                }
                $length = [long]$entry.Length
                if ($length -lt 0 -or $length -gt ($script:MaximumArtifactBytes - $totalBytes)) {
                    throw "Artifact exceeds the $($script:MaximumArtifactBytes)-byte uncompressed size limit"
                }
                $totalBytes += $length
                $files.Add($entry) | Out-Null
            }
        }
    }

    return $files.ToArray()
}

function Get-ArtifactRoot {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        throw "Artifact directory does not exist: $Path"
    }

    $item = Get-Item -LiteralPath $Path -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "Artifact root is a reparse point; refusing to follow it: $Path"
    }

    $root = [System.IO.Path]::GetFullPath($item.FullName).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar))
    if ($root.Length -eq 2 -and $root[1] -eq ':') {
        $root += [System.IO.Path]::DirectorySeparatorChar
    }

    return $root
}

function Get-RootPrefix {
    param([Parameter(Mandatory = $true)][string]$Root)

    if ($Root.EndsWith([string][System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::Ordinal)) {
        return $Root
    }

    return $Root + [System.IO.Path]::DirectorySeparatorChar
}

function Test-ManifestPath {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$RootPrefix,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

    if ([string]::IsNullOrWhiteSpace($RelativePath)) {
        throw "Unsafe checksum-manifest path: '$RelativePath'"
    }
    if ($RelativePath.Length -gt $script:MaximumManifestPathCharacters -or $RelativePath.Contains('\') -or $RelativePath.Contains(':') -or [System.IO.Path]::IsPathRooted($RelativePath)) {
        throw "Unsafe checksum-manifest path: '$RelativePath'"
    }

    $segments = $RelativePath.Split('/')
    foreach ($segment in $segments) {
        if ([string]::IsNullOrWhiteSpace($segment)) {
            throw "Unsafe checksum-manifest path segment in '$RelativePath'"
        }
        if ($segment.Length -gt 255 -or $segment -in @('.', '..') -or $segment.EndsWith('.') -or $segment.EndsWith(' ')) {
            throw "Unsafe checksum-manifest path segment in '$RelativePath'"
        }
        if ($segment -match '(?i)^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|COM[1-9\u00B9\u00B2\u00B3]|LPT[1-9\u00B9\u00B2\u00B3])(?:[ .].*|$)') {
            throw "Unsafe checksum-manifest path segment in '$RelativePath'"
        }

        foreach ($invalidCharacter in [System.IO.Path]::GetInvalidFileNameChars()) {
            if ($segment.Contains([string]$invalidCharacter)) {
                throw "Unsafe checksum-manifest path character in '$RelativePath'"
            }
        }
    }

    $nativeRelativePath = $RelativePath.Replace('/', [string][System.IO.Path]::DirectorySeparatorChar)
    $fullPath = [System.IO.Path]::GetFullPath((Join-Path $Root $nativeRelativePath))
    if (-not $fullPath.StartsWith($RootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Checksum-manifest path escapes the artifact directory: '$RelativePath'"
    }

    return $fullPath
}

function Read-AndVerifyArtifact {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$ExpectedSourceCommit,
        [Parameter(Mandatory = $true)][string]$ExpectedRunId,
        [Parameter(Mandatory = $true)][int]$ExpectedRunAttempt
    )

    $provenancePath = Join-Path $Root 'provenance.json'
    $checksumsPath = Join-Path $Root 'SHA256SUMS.txt'
    $readmePath = Join-Path $Root 'README.txt'
    $executablePath = Join-Path $Root 'PC5.exe'
    $acceptancePath = Join-Path $Root 'PC5-Windows-Acceptance.ps1'

    # Walk the complete tree before opening any file named by the manifest. In particular, a
    # junction below the bundle must be refused before Get-FileHash can follow it outside Root.
    $artifactFiles = @(Get-SafeArtifactFiles -Root $Root)
    $provenanceFile = Assert-PlainFile -Path $provenancePath -Label 'provenance.json'
    $checksumsFile = Assert-PlainFile -Path $checksumsPath -Label 'SHA256SUMS.txt'
    $readmeFile = Assert-PlainFile -Path $readmePath -Label 'README.txt'
    $executable = Assert-PlainFile -Path $executablePath -Label 'PC5.exe'
    $acceptanceFile = Assert-PlainFile -Path $acceptancePath -Label 'PC5-Windows-Acceptance.ps1'

    foreach ($metadata in @($provenanceFile, $readmeFile)) {
        if ([long]$metadata.Length -gt $script:MaximumMetadataBytes) {
            throw "$($metadata.Name) exceeds the $($script:MaximumMetadataBytes)-byte metadata limit"
        }
    }
    if ([long]$checksumsFile.Length -gt $script:MaximumManifestBytes) {
        throw "SHA256SUMS.txt exceeds the $($script:MaximumManifestBytes)-byte manifest limit"
    }

    $utf8Strict = [System.Text.UTF8Encoding]::new($false, $true)
    $provenanceText = [System.IO.File]::ReadAllText($provenancePath, $utf8Strict)
    # ConvertFrom-Json writes arrays to the PowerShell pipeline and can unwrap a one-element
    # array into its object. Pin the root token before conversion so the schema really is an object.
    if ($provenanceText -notmatch '^\s*\{') {
        throw 'provenance.json must contain one JSON object'
    }
    $provenance = $provenanceText | ConvertFrom-Json -ErrorAction Stop
    if ($null -eq $provenance -or $provenance -is [string] -or $provenance -is [System.Array]) {
        throw 'provenance.json must contain one JSON object'
    }
    if ($provenance.sourceCommitSha -isnot [string]) {
        throw 'provenance.json sourceCommitSha must be a JSON string'
    }
    $sourceCommit = $provenance.sourceCommitSha
    if ($sourceCommit -notmatch '^[0-9A-Fa-f]{40}$') {
        throw 'provenance.json sourceCommitSha is not a full 40-digit commit SHA'
    }
    if (-not [string]::Equals($sourceCommit, $ExpectedSourceCommit, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Artifact source SHA mismatch: expected $ExpectedSourceCommit, found $sourceCommit"
    }
    if ($provenance.artifactName -isnot [string] -or $provenance.artifactName -cne 'pc5-windows-test-build') {
        throw "Unexpected artifact name in provenance: '$($provenance.artifactName)'"
    }
    if ($provenance.workflowName -isnot [string] -or $provenance.workflowName -cne 'windows app') {
        throw 'provenance.json does not identify the Windows app workflow'
    }
    if ($provenance.workflowRunId -isnot [string] -or $provenance.workflowRunId -notmatch '^[1-9][0-9]{0,18}$') {
        throw 'provenance.json workflowRunId must be a positive decimal JSON string'
    }

    $runAttemptText = $provenance.workflowRunAttempt
    if ($runAttemptText -isnot [string] -or $runAttemptText -notmatch '^[1-9][0-9]{0,9}$') {
        throw 'provenance.json workflowRunAttempt must be a positive decimal JSON string'
    }
    $runAttemptValue = [long]0
    if (-not [long]::TryParse($runAttemptText, [System.Globalization.NumberStyles]::None, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$runAttemptValue) -or $runAttemptValue -gt 2147483647) {
        throw 'provenance.json workflowRunAttempt is outside the supported positive integer range'
    }
    if (-not [string]::Equals($provenance.workflowRunId, $ExpectedRunId, [System.StringComparison]::Ordinal)) {
        throw "Artifact workflow run id mismatch: expected $ExpectedRunId, found $($provenance.workflowRunId)"
    }
    if ($runAttemptValue -ne $ExpectedRunAttempt) {
        throw "Artifact workflow run attempt mismatch: expected $ExpectedRunAttempt, found $runAttemptText"
    }
    if ($provenance.runtimeIdentifier -isnot [string] -or $provenance.deployment -isnot [string] -or $provenance.runtimeIdentifier -cne 'win-x64' -or $provenance.deployment -cne 'self-contained, unpackaged test build') {
        throw 'The artifact is not the expected self-contained, unpackaged win-x64 test build'
    }
    if ($null -eq $provenance.executable -or $provenance.executable -is [string] -or $provenance.executable -is [System.Array]) {
        throw 'provenance.json does not identify one PC5.exe with a full SHA-256 and positive integer size'
    }
    if ($provenance.executable.relativePath -isnot [string] -or $provenance.executable.relativePath -cne 'PC5.exe') {
        throw 'provenance.json does not identify one PC5.exe with a full SHA-256 and positive integer size'
    }
    if ($provenance.executable.sha256 -isnot [string] -or $provenance.executable.sha256 -notmatch '^[0-9A-Fa-f]{64}$') {
        throw 'provenance.json does not identify one PC5.exe with a full SHA-256 and positive integer size'
    }
    if ($null -eq $provenance.executable.sizeBytes) {
        throw 'provenance.json does not identify one PC5.exe with a full SHA-256 and positive integer size'
    }

    # Windows PowerShell 5.1 may materialize a small JSON integer as Int32 and a large one as
    # Int64. Accept integer CLR types, but not strings, booleans, floating-point or decimals.
    $executableSizeValue = $provenance.executable.sizeBytes
    $integerTypeNames = @(
        'System.SByte', 'System.Byte', 'System.Int16', 'System.UInt16',
        'System.Int32', 'System.UInt32', 'System.Int64', 'System.UInt64'
    )
    if ($executableSizeValue.GetType().FullName -notin $integerTypeNames) {
        throw 'provenance.json executable sizeBytes must be a positive integer size'
    }
    $executableSizeBytes = [long]0
    $sizeText = [System.Convert]::ToString($executableSizeValue, [System.Globalization.CultureInfo]::InvariantCulture)
    if (-not [long]::TryParse($sizeText, [System.Globalization.NumberStyles]::None, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$executableSizeBytes) -or $executableSizeBytes -le 0) {
        throw 'provenance.json executable sizeBytes must be a positive integer size within the signed 64-bit range'
    }

    $actualExecutableHash = (Get-FileHash -LiteralPath $executable.FullName -Algorithm SHA256).Hash
    if (-not [string]::Equals($actualExecutableHash, [string]$provenance.executable.sha256, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "PC5.exe differs from provenance.json: expected $($provenance.executable.sha256), measured $actualExecutableHash"
    }
    if ([long]$executable.Length -ne $executableSizeBytes) {
        throw "PC5.exe size differs from provenance.json: expected $executableSizeBytes, measured $($executable.Length)"
    }

    $rootPrefix = Get-RootPrefix -Root $Root
    $manifestPaths = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    $expectedHashes = [System.Collections.Generic.Dictionary[string, string]]::new(
        [System.StringComparer]::OrdinalIgnoreCase)
    $manifestBytes = [System.IO.File]::ReadAllBytes($checksumsPath)
    if ($manifestBytes.Length -eq 0) {
        throw 'SHA256SUMS.txt is empty'
    }
    foreach ($byte in $manifestBytes) {
        if ($byte -gt 127) {
            throw 'SHA256SUMS.txt must be plain ASCII without a byte-order mark'
        }
    }
    $manifestText = [System.Text.Encoding]::ASCII.GetString($manifestBytes)
    $rawChecksumLines = [regex]::Split($manifestText, "`r`n|`n")
    $checksumLines = [System.Collections.Generic.List[string]]::new()
    for ($lineIndex = 0; $lineIndex -lt $rawChecksumLines.Length; $lineIndex++) {
        $line = $rawChecksumLines[$lineIndex]
        $isFinalLineTerminator = ($lineIndex -eq ($rawChecksumLines.Length - 1) -and $line.Length -eq 0 -and $manifestText.EndsWith("`n", [System.StringComparison]::Ordinal))
        if ($isFinalLineTerminator) {
            continue
        }
        if ($line.Length -eq 0) {
            throw 'SHA256SUMS.txt contains a blank line'
        }
        if ($checksumLines.Count -ge $script:MaximumArtifactFiles) {
            throw "SHA256SUMS.txt contains more than $($script:MaximumArtifactFiles) entries"
        }
        $checksumLines.Add($line) | Out-Null
    }

    foreach ($line in $checksumLines) {
        if ($line -match '^(?<sha256>[0-9A-Fa-f]{64})  (?<path>.+)$') {
            $expectedHash = [string]$Matches['sha256']
            $relativePath = [string]$Matches['path']
        }
        else {
            throw "Malformed SHA256SUMS.txt line: '$line'"
        }

        $fullPath = Test-ManifestPath -Root $Root -RootPrefix $rootPrefix -RelativePath $relativePath
        if ($relativePath -in @('README.txt', 'provenance.json', 'SHA256SUMS.txt')) {
            throw "SHA256SUMS.txt must not list excluded root metadata: '$relativePath'"
        }
        if (-not $manifestPaths.Add($relativePath)) {
            throw "Duplicate path in SHA256SUMS.txt: '$relativePath'"
        }
        $expectedHashes[$relativePath] = $expectedHash

        $file = Assert-PlainFile -Path $fullPath -Label "checksum entry '$relativePath'"
        $measuredHash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        if (-not [string]::Equals($measuredHash, $expectedHash, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "SHA-256 mismatch for '$relativePath': expected $expectedHash, measured $measuredHash"
        }
    }

    if (-not $manifestPaths.Contains('PC5.exe')) {
        throw 'SHA256SUMS.txt has no PC5.exe entry'
    }
    if (-not $manifestPaths.Contains('PC5-Windows-Acceptance.ps1')) {
        throw 'SHA256SUMS.txt does not cover the acceptance harness itself'
    }
    if (-not [string]::Equals($actualExecutableHash, $expectedHashes['PC5.exe'], [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'PC5.exe hash differs from its SHA256SUMS.txt entry'
    }
    $actualAcceptanceHash = (Get-FileHash -LiteralPath $acceptancePath -Algorithm SHA256).Hash
    if (-not [string]::Equals($actualAcceptanceHash, $expectedHashes['PC5-Windows-Acceptance.ps1'], [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'The acceptance harness hash differs from its SHA256SUMS.txt entry'
    }

    # Exclude only the exact metadata names validated above. A case-sensitive NTFS directory can
    # contain an extra case-variant file; treating it as metadata would silently omit it from coverage.
    $metadataNames = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
    foreach ($name in @('README.txt', 'provenance.json', 'SHA256SUMS.txt')) {
        $metadataNames.Add($name) | Out-Null
    }

    $actualRuntimePaths = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($file in $artifactFiles) {
        $relativePath = $file.FullName.Substring($rootPrefix.Length).Replace('\', '/')
        $isRootMetadata = [string]::Equals($file.DirectoryName, $Root, [System.StringComparison]::OrdinalIgnoreCase) -and $metadataNames.Contains($file.Name)
        if ($isRootMetadata) {
            continue
        }
        if (-not $manifestPaths.Contains($relativePath)) {
            throw "Unlisted file is present in the artifact: '$relativePath'"
        }
        if (-not $actualRuntimePaths.Add($relativePath)) {
            throw "Case-insensitive duplicate file path is present in the artifact: '$relativePath'"
        }
    }

    if ($actualRuntimePaths.Count -ne $manifestPaths.Count) {
        $missing = @($manifestPaths | Where-Object { -not $actualRuntimePaths.Contains($_) })
        throw "Artifact file set differs from SHA256SUMS.txt; unlisted/missing file count=$($manifestPaths.Count - $actualRuntimePaths.Count); missing=$($missing -join ', ')"
    }

    return [pscustomobject]@{
        Root = $Root
        Provenance = $provenance
        ExecutablePath = $executable.FullName
        ExecutableSha256 = $actualExecutableHash
        ExecutableSizeBytes = [long]$executable.Length
        VerifiedFileCount = $manifestPaths.Count
        ProvenanceSha256 = (Get-FileHash -LiteralPath $provenancePath -Algorithm SHA256).Hash
        ChecksumManifestSha256 = (Get-FileHash -LiteralPath $checksumsPath -Algorithm SHA256).Hash
        ReadmeSha256 = (Get-FileHash -LiteralPath $readmePath -Algorithm SHA256).Hash
        AcceptanceHarnessPath = $acceptancePath
        ReadmePath = $readmePath
        ChecksumsPath = $checksumsPath
    }
}

function Assert-ArtifactStillVerified {
    param([Parameter(Mandatory = $true)]$Artifact)

    # Re-hash the bundle immediately before each launch. This detects changes between the initial
    # read-only verification and later GUI sessions; it does not claim immunity to a concurrent
    # local writer replacing a file after the final check.
    $fresh = Read-AndVerifyArtifact -Root $Artifact.Root `
        -ExpectedSourceCommit ([string]$Artifact.Provenance.sourceCommitSha) `
        -ExpectedRunId ([string]$Artifact.Provenance.workflowRunId) `
        -ExpectedRunAttempt ([int]$Artifact.Provenance.workflowRunAttempt)
    foreach ($field in @('ExecutableSha256', 'ProvenanceSha256', 'ChecksumManifestSha256', 'ReadmeSha256')) {
        if (-not [string]::Equals([string]$Artifact.$field, [string]$fresh.$field, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "The verified bundle changed after initial verification ($field differs); refusing to launch PC5.exe"
        }
    }
    if ($Artifact.VerifiedFileCount -ne $fresh.VerifiedFileCount) {
        throw 'The verified bundle file count changed after initial verification; refusing to launch PC5.exe'
    }

    return $fresh
}

function Write-NewJsonFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)]$Value
    )

    if (Test-Path -LiteralPath $Path) {
        throw "Refusing to overwrite existing evidence: $Path"
    }

    $json = $Value | ConvertTo-Json -Depth 16
    $encoding = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($Path, $json + [Environment]::NewLine, $encoding)
}

function New-EvidenceParent {
    param([Parameter(Mandatory = $true)][string]$RequestedParent)

    $fullPath = [System.IO.Path]::GetFullPath($RequestedParent)
    if (-not (Test-Path -LiteralPath $fullPath -PathType Container)) {
        if (Test-Path -LiteralPath $fullPath) {
            throw "Evidence parent exists but is not a directory: $fullPath"
        }
        New-Item -ItemType Directory -Path $fullPath -ErrorAction Stop | Out-Null
    }
    return $fullPath
}

function Read-Outcome {
    param([Parameter(Mandatory = $true)][string]$Question)

    while ($true) {
        $answer = (Read-Host "$Question [yes/no/unknown]").Trim().ToLowerInvariant()
        if ($answer -in @('yes', 'no', 'unknown')) {
            return $answer
        }
        Write-Host 'Please enter yes, no, or unknown.'
    }
}

function Read-ScreenshotEvidence {
    param(
        [Parameter(Mandatory = $true)][string]$EvidenceDirectory,
        [Parameter(Mandatory = $true)][string]$SuggestedName
    )

    $name = (Read-Host "Optional: save a screenshot showing only PC5 as '$SuggestedName' in $EvidenceDirectory, then enter its filename (or press Enter)").Trim()
    if ([string]::IsNullOrWhiteSpace($name)) {
        return [pscustomobject]@{ status = 'not_provided'; relativePath = $null; sha256 = $null }
    }
    if ([System.IO.Path]::GetFileName($name) -cne $name) {
        return [pscustomobject]@{ status = 'invalid_filename'; relativePath = $null; sha256 = $null }
    }
    if ([System.IO.Path]::GetExtension($name).ToLowerInvariant() -notin @('.png', '.jpg', '.jpeg')) {
        return [pscustomobject]@{ status = 'invalid_filename'; relativePath = $null; sha256 = $null }
    }

    $path = Join-Path $EvidenceDirectory $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ status = 'named_but_not_found'; relativePath = $name; sha256 = $null }
    }
    $item = Assert-PlainFile -Path $path -Label 'screenshot'
    $hash = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
    return [pscustomobject]@{ status = 'present'; relativePath = $name; sha256 = $hash }
}

function Get-SettingsSnapshot {
    param([Parameter(Mandatory = $true)][string]$Home)

    $path = Join-Path $Home 'settings.json'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ exists = $false; validJson = $false; sha256 = $null }
    }

    $item = Assert-PlainFile -Path $path -Label 'settings.json'
    $validJson = $false
    $parseError = $null
    try {
        $null = (Get-Content -LiteralPath $item.FullName -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop)
        $validJson = $true
    }
    catch {
        $parseError = $_.Exception.Message
    }

    return [pscustomobject]@{
        exists = $true
        validJson = $validJson
        sha256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
        parseError = $parseError
    }
}

function Save-LogSnapshot {
    param(
        [Parameter(Mandatory = $true)][string]$Home,
        [Parameter(Mandatory = $true)][string]$EvidenceDirectory,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $logPath = Join-Path $Home 'logs/pc5.log'
    if (-not (Test-Path -LiteralPath $logPath -PathType Leaf)) {
        return [pscustomobject]@{ status = 'not_found'; relativePath = $null; sha256 = $null }
    }

    $item = Assert-PlainFile -Path $logPath -Label 'PC5 log'
    $logsDirectory = Join-Path $EvidenceDirectory 'captured-logs'
    if (-not (Test-Path -LiteralPath $logsDirectory -PathType Container)) {
        New-Item -ItemType Directory -Path $logsDirectory -ErrorAction Stop | Out-Null
    }
    $destination = Join-Path $logsDirectory $Name
    if (Test-Path -LiteralPath $destination) {
        throw "Refusing to overwrite a captured log: $destination"
    }
    Copy-Item -LiteralPath $item.FullName -Destination $destination -ErrorAction Stop
    return [pscustomobject]@{
        status = 'copied'
        relativePath = "captured-logs/$Name"
        sha256 = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash
    }
}

function Invoke-GuiObservation {
    param(
        [Parameter(Mandatory = $true)][int]$Number,
        [Parameter(Mandatory = $true)][string]$Purpose,
        [Parameter(Mandatory = $true)][string]$Home,
        [Parameter(Mandatory = $true)][string]$CloseMethod,
        [Parameter(Mandatory = $true)]$Artifact,
        [Parameter(Mandatory = $true)][string]$EvidenceDirectory
    )

    $Artifact = Assert-ArtifactStillVerified -Artifact $Artifact
    $settingsBefore = Get-SettingsSnapshot -Home $Home
    [Environment]::SetEnvironmentVariable('PC5_HOME', $Home, 'Process')
    $startAttemptUtc = [DateTime]::UtcNow.ToString('o')
    $processStartUtc = $null
    $process = $null
    $startError = $null
    try {
        $process = Start-Process -FilePath $Artifact.ExecutablePath `
            -WorkingDirectory $Artifact.Root -PassThru -ErrorAction Stop
        $processStartUtc = $process.StartTime.ToUniversalTime().ToString('o')
    }
    catch {
        $startError = $_.Exception.Message
    }

    $observations = [ordered]@{}
    if ($null -eq $process) {
        $observations.windowAppeared = 'unknown'
        $observations.noUnexpectedDialog = 'unknown'
        $observations.titleAndClaimAccurate = 'unknown'
        $observations.capabilityUnknownsRemainHonest = 'unknown'
        $observations.lifecycleControlsWorkWithoutClaimingAPlayStationGuest = 'unknown'
        $observations.settingsWriteActionWorked = 'unknown'
        $observations.navigationAndStateTransitionsSatisfyM23 = 'unknown'
        $observations.windowCanBeMovedAndResized = 'unknown'
        $screenshot = [pscustomobject]@{ status = 'not_applicable'; relativePath = $null; sha256 = $null }
        $exit = [pscustomobject]@{ exited = $false; exitCode = $null; exitTimeUtc = $null; waitLimitSeconds = 35 }
    }
    else {
        Write-Host ''
        Write-Host "PC5 launch $Number ($Purpose) started with PID $($process.Id)."
        Write-Host 'Use the PC5 window now. Do not run this harness as administrator, do not use --diagnostics for the GUI check, and do not close the window until you have completed the questions.'
        if ($Purpose -eq 'initial') {
            $observations.windowAppeared = Read-Outcome 'Did a visible, usable PC5 window appear without a modal error dialog?'
            $observations.titleAndClaimAccurate = Read-Outcome 'Did the window identify this as PC5 and clearly keep the genuine-PS5-OS claim unproven?'
            $observations.capabilityUnknownsRemainHonest = Read-Outcome 'After Probe runtime readiness, did host findings preserve unknowns with evidence/does-not wording, and did the report identify the selected backend and blockers without claiming a boot?'
            $observations.lifecycleControlsWorkWithoutClaimingAPlayStationGuest = Read-Outcome 'Did the selected-operation button label match the configured backend, and did Start then Stop report only the workload or guest that actually ran without claiming any PlayStation guest?'
            $observations.settingsWriteActionWorked = Read-Outcome 'Did Write settings report success and create valid settings.json in the fresh PC5_HOME?'
            $observations.navigationAndStateTransitionsSatisfyM23 = Read-Outcome 'Did every required screen/navigation destination and state transition work? Answer no if this single-window build lacks required navigation.'
            $observations.windowCanBeMovedAndResized = Read-Outcome 'Could you move, focus, and resize the window without a crash?'
            $screenshot = Read-ScreenshotEvidence -EvidenceDirectory $EvidenceDirectory -SuggestedName 'pc5-window-initial.png'
        }
        elseif ($Purpose -eq 'settings-restart') {
            $observations.windowAppeared = Read-Outcome 'Did the same PC5 window reopen visibly with no settings parse warning?'
            $observations.savedSettingsWereLoaded = Read-Outcome 'Did the visible application show the saved settings state after restart?'
            $observations.navigationAndStateTransitionsSatisfyM23 = Read-Outcome 'Did the required screens and state transitions remain usable after restart?'
            $screenshot = Read-ScreenshotEvidence -EvidenceDirectory $EvidenceDirectory -SuggestedName 'pc5-window-restart.png'
        }
        else {
            $observations.windowAppeared = Read-Outcome 'After the corrupt-file quarantine run, did a normal PC5 window open visibly?'
            $observations.defaultsUsedAfterQuarantine = Read-Outcome 'Did the application start using defaults only after the malformed settings file had been preserved as a .bad sibling?'
            $observations.noSettingsParseWarning = Read-Outcome 'Did the normal startup avoid a settings parse warning after quarantine?'
            $observations.navigationAndStateTransitionsSatisfyM23 = 'unknown'
            $screenshot = Read-ScreenshotEvidence -EvidenceDirectory $EvidenceDirectory -SuggestedName 'pc5-window-after-quarantine.png'
        }

        Write-Host "Close PC5 using $CloseMethod. Do not force-terminate it. Return here and press Enter after the window is closed."
        $null = Read-Host 'Press Enter after closing PC5 normally'
        $exited = $process.WaitForExit(35000)
        $process.Refresh()
        $exitCode = $null
        $exitTime = $null
        if ($exited) {
            $exitCode = $process.ExitCode
            $exitTime = $process.ExitTime.ToUniversalTime().ToString('o')
        }
        else {
            Write-Warning "PC5 PID $($process.Id) was still running after the 35-second observation bound. The harness will not kill it; close it manually and retain this result."
        }
        $exit = [pscustomobject]@{
            exited = [bool]$exited
            exitCode = $exitCode
            exitTimeUtc = $exitTime
            waitLimitSeconds = 35
        }
    }

    $settingsAfter = Get-SettingsSnapshot -Home $Home
    $log = Save-LogSnapshot -Home $Home -EvidenceDirectory $EvidenceDirectory -Name ("launch-{0}-pc5.log" -f $Number)
    $record = [ordered]@{
        number = $Number
        purpose = $Purpose
        pc5Home = [System.IO.Path]::GetFileName($Home)
        processStarted = ($null -ne $process)
        processId = if ($null -ne $process) { $process.Id } else { $null }
        processStartUtc = $processStartUtc
        processStartAttemptUtc = $startAttemptUtc
        startError = $startError
        observations = $observations
        screenshot = $screenshot
        settingsBefore = $settingsBefore
        settingsAfter = $settingsAfter
        log = $log
        processExit = $exit
    }

    $recordPath = Join-Path $EvidenceDirectory ("launch-{0}.json" -f $Number)
    Write-NewJsonFile -Path $recordPath -Value $record
    return [pscustomobject]$record
}

function Invoke-CorruptSettingsCheck {
    param(
        [Parameter(Mandatory = $true)][string]$Home,
        [Parameter(Mandatory = $true)]$Artifact,
        [Parameter(Mandatory = $true)][string]$EvidenceDirectory
    )

    $Artifact = Assert-ArtifactStillVerified -Artifact $Artifact
    if (Test-Path -LiteralPath $Home) {
        throw "Refusing to reuse a corrupt-test home that already exists: $Home"
    }
    New-Item -ItemType Directory -Path $Home -ErrorAction Stop | Out-Null

    $settingsPath = Join-Path $Home 'settings.json'
    $sentinelPath = $settingsPath + '.bad'
    $malformedBytes = [System.Text.Encoding]::UTF8.GetBytes('{ invalid JSON')
    $sentinelBytes = [System.Text.Encoding]::UTF8.GetBytes('PC5 acceptance collision sentinel; preserve these bytes')
    [System.IO.File]::WriteAllBytes($settingsPath, $malformedBytes)
    [System.IO.File]::WriteAllBytes($sentinelPath, $sentinelBytes)
    $inputHash = (Get-FileHash -LiteralPath $settingsPath -Algorithm SHA256).Hash
    $sentinelHash = (Get-FileHash -LiteralPath $sentinelPath -Algorithm SHA256).Hash

    [Environment]::SetEnvironmentVariable('PC5_HOME', $Home, 'Process')
    $startAttemptUtc = [DateTime]::UtcNow.ToString('o')
    $processStartUtc = $null
    $process = $null
    $startError = $null
    try {
        $process = Start-Process -FilePath $Artifact.ExecutablePath `
            -ArgumentList @('--diagnostics') -WorkingDirectory $Artifact.Root -PassThru -ErrorAction Stop
        $processStartUtc = $process.StartTime.ToUniversalTime().ToString('o')
    }
    catch {
        $startError = $_.Exception.Message
    }

    $timedOut = $false
    $exitCode = $null
    $exitTime = $null
    if ($null -ne $process) {
        $exited = $process.WaitForExit(60000)
        $process.Refresh()
        $timedOut = -not $exited
        if ($exited) {
            $exitCode = $process.ExitCode
            $exitTime = $process.ExitTime.ToUniversalTime().ToString('o')
        }
        else {
            Write-Warning "Corrupt-settings headless process PID $($process.Id) did not exit within 60 seconds. The harness will not kill it or launch another process against this home."
        }
    }

    $quarantinePath = $settingsPath + '.bad.1'
    $quarantineExists = Test-Path -LiteralPath $quarantinePath -PathType Leaf
    $quarantineHash = $null
    if ($quarantineExists) {
        $quarantineHash = (Get-FileHash -LiteralPath $quarantinePath -Algorithm SHA256).Hash
    }
    $sentinelAfterHash = $null
    if (Test-Path -LiteralPath $sentinelPath -PathType Leaf) {
        $sentinelAfterHash = (Get-FileHash -LiteralPath $sentinelPath -Algorithm SHA256).Hash
    }
    $originalStillExists = Test-Path -LiteralPath $settingsPath -PathType Leaf
    $logPath = Join-Path $Home 'logs/pc5.log'
    $logText = ''
    if (Test-Path -LiteralPath $logPath -PathType Leaf) {
        $logText = Get-Content -LiteralPath $logPath -Raw -Encoding UTF8
    }

    $result = [ordered]@{
        purpose = 'headless corrupt-settings quarantine and no-overwrite control; not a GUI acceptance result'
        pc5Home = [System.IO.Path]::GetFileName($Home)
        processStarted = ($null -ne $process)
        processId = if ($null -ne $process) { $process.Id } else { $null }
        processStartUtc = $processStartUtc
        processStartAttemptUtc = $startAttemptUtc
        startError = $startError
        argument = '--diagnostics'
        timedOut = $timedOut
        exitCode = $exitCode
        exitTimeUtc = $exitTime
        malformedInputSha256 = $inputHash
        expectedQuarantineRelativePath = 'settings.json.bad.1'
        quarantineExists = $quarantineExists
        quarantineSha256 = $quarantineHash
        originalSettingsStillExists = $originalStillExists
        collisionSentinelSha256Before = $sentinelHash
        collisionSentinelSha256After = $sentinelAfterHash
        collisionSentinelPreserved = [string]::Equals($sentinelHash, [string]$sentinelAfterHash, [System.StringComparison]::OrdinalIgnoreCase)
        logContainsConfigurationQuarantine = $logText.Contains('cfg.002')
        logContainsHeadlessInitializationFailure = $logText.Contains('app.005')
    }

    $processEndedWithExpectedCode = $result.processStarted -and -not $timedOut -and $exitCode -eq 3
    $quarantineMatchesInput = [string]::Equals($inputHash, [string]$quarantineHash, [System.StringComparison]::OrdinalIgnoreCase)
    $quarantineAndSentinelPreserved = $quarantineExists -and $quarantineMatchesInput -and -not $originalStillExists -and $result.collisionSentinelPreserved
    $expectedFailureLogged = $result.logContainsConfigurationQuarantine -and $result.logContainsHeadlessInitializationFailure
    $result.verdict = if ($processEndedWithExpectedCode -and $quarantineAndSentinelPreserved -and $expectedFailureLogged) {
        'measured-pass-for-this-disposable-Windows-home'
    }
    else {
        'failed-or-incomplete; inspect every field and preserve the evidence'
    }

    $log = Save-LogSnapshot -Home $Home -EvidenceDirectory $EvidenceDirectory -Name 'corrupt-headless-pc5.log'
    $result.log = $log
    $recordPath = Join-Path $EvidenceDirectory 'corrupt-settings-headless.json'
    Write-NewJsonFile -Path $recordPath -Value $result
    return [pscustomobject]$result
}

$artifactRoot = Get-ArtifactRoot -Path $ArtifactDirectory
$artifact = Read-AndVerifyArtifact -Root $artifactRoot -ExpectedSourceCommit $ExpectedCommit `
    -ExpectedRunId $ExpectedRunId -ExpectedRunAttempt $ExpectedRunAttempt

$verification = [ordered]@{
    artifactName = [string]$artifact.Provenance.artifactName
    sourceCommitSha = [string]$artifact.Provenance.sourceCommitSha
    workflowRunId = [string]$artifact.Provenance.workflowRunId
    workflowRunAttempt = [int]$artifact.Provenance.workflowRunAttempt
    executableSha256 = $artifact.ExecutableSha256
    executableSizeBytes = $artifact.ExecutableSizeBytes
    verifiedRuntimeFileCount = $artifact.VerifiedFileCount
    check = 'bundle files match provenance.json and SHA256SUMS.txt'
    authenticityLimit = 'SHA-256 manifests detect mismatches; this unsigned artifact is not a publisher signature'
}

if ($VerifyOnly) {
    [pscustomobject]$verification | ConvertTo-Json -Depth 6
    return
}

if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'The interactive acceptance harness requires Windows x64. No files were changed by the verification phase.'
}

$os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
$nativeArchitecture = [string]$env:PROCESSOR_ARCHITEW6432
if ([string]::IsNullOrWhiteSpace($nativeArchitecture)) {
    $nativeArchitecture = [string]$env:PROCESSOR_ARCHITECTURE
}
if ([int]$os.ProductType -ne 1 -or [int]$os.BuildNumber -lt 22000 -or $nativeArchitecture -cne 'AMD64') {
    throw "The interactive acceptance target is Windows 11 x64 client. Observed '$($os.Caption)', build $($os.BuildNumber), architecture '$nativeArchitecture'. No app process was started."
}

$desktop = [System.Environment]::GetFolderPath('DesktopDirectory')
if ([string]::IsNullOrWhiteSpace($EvidenceParent)) {
    if ([string]::IsNullOrWhiteSpace($desktop)) {
        throw 'Windows did not provide a Desktop folder; choose an evidence parent with -EvidenceParent.'
    }
    $EvidenceParent = Join-Path $desktop 'PC5-Acceptance'
}

$rootPrefix = Get-RootPrefix -Root $artifactRoot
$evidenceParentFull = [System.IO.Path]::GetFullPath($EvidenceParent)
$evidenceParentIsArtifactRoot = [string]::Equals($evidenceParentFull.TrimEnd('\'), $artifactRoot.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)
$evidenceParentIsInsideArtifact = $evidenceParentFull.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)
if ($evidenceParentIsArtifactRoot -or $evidenceParentIsInsideArtifact) {
    throw 'Evidence must be kept outside the downloaded artifact folder so the verified bundle remains unchanged.'
}
$evidenceParentFull = New-EvidenceParent -RequestedParent $evidenceParentFull
$sessionName = 'session-' + [guid]::NewGuid().ToString('N')
$evidenceDirectory = Join-Path $evidenceParentFull $sessionName
if (Test-Path -LiteralPath $evidenceDirectory) {
    throw "Refusing to reuse an existing evidence directory: $evidenceDirectory"
}
New-Item -ItemType Directory -Path $evidenceDirectory -ErrorAction Stop | Out-Null

$primaryHome = Join-Path $evidenceDirectory 'PC5_HOME'
New-Item -ItemType Directory -Path $primaryHome -ErrorAction Stop | Out-Null
$corruptHome = Join-Path $evidenceDirectory 'PC5_HOME-corrupt-test'
$originalPc5Home = [Environment]::GetEnvironmentVariable('PC5_HOME', 'Process')
$primaryLaunches = [System.Collections.Generic.List[object]]::new()
$corruptCheck = $null
$afterQuarantineLaunch = $null
$overallError = $null
$hostFacts = $null
$startedUtc = [DateTime]::UtcNow.ToString('o')

try {
    Copy-Item -LiteralPath $artifact.ReadmePath -Destination (Join-Path $evidenceDirectory 'README.txt') -ErrorAction Stop
    Copy-Item -LiteralPath $artifact.ChecksumsPath -Destination (Join-Path $evidenceDirectory 'SHA256SUMS.txt') -ErrorAction Stop
    Copy-Item -LiteralPath (Join-Path $artifactRoot 'provenance.json') `
        -Destination (Join-Path $evidenceDirectory 'provenance.json') -ErrorAction Stop
    Write-NewJsonFile -Path (Join-Path $evidenceDirectory 'artifact-verification.json') -Value $verification

    $hostFacts = [ordered]@{
        capturedUtc = [DateTime]::UtcNow.ToString('o')
        windowsProductName = [string]$os.Caption
        windowsVersion = [string]$os.Version
        windowsBuildNumber = [string]$os.BuildNumber
        windowsArchitecture = [string]$os.OSArchitecture
        powershellProcessArchitecture = [string]$env:PROCESSOR_ARCHITECTURE
        nativeArchitecture = $nativeArchitecture
        is64BitOperatingSystem = [bool][Environment]::Is64BitOperatingSystem
        isWindows11ClientX64 = $true
        windowsAppRuntimePackagesForCurrentUser = 'not queried; this harness does not install or uninstall machine packages'
        cleanHostEligibility = 'not established by this harness; use a fresh disposable Windows 11 VM for a clean-host deployment claim'
    }
    Write-NewJsonFile -Path (Join-Path $evidenceDirectory 'host-facts.json') -Value $hostFacts

    Write-Host ''
    Write-Host "Artifact integrity passed: $($artifact.VerifiedFileCount) runtime/support files verified."
    Write-Host "PC5.exe: $($artifact.ExecutableSizeBytes) bytes, SHA-256 $($artifact.ExecutableSha256)"
    Write-Host "Source commit: $($artifact.Provenance.sourceCommitSha); Windows run $($artifact.Provenance.workflowRunId), attempt $($artifact.Provenance.workflowRunAttempt)"
    Write-Host "Evidence: $evidenceDirectory"
    Write-Host 'A new disposable PC5_HOME is used for every application run. Existing settings are not read, overwritten, or deleted.'

    $primaryLaunches.Add((Invoke-GuiObservation -Number 1 -Purpose 'initial' -Home $primaryHome `
        -CloseMethod 'the Exit button' -Artifact $artifact -EvidenceDirectory $evidenceDirectory)) | Out-Null

    $first = $primaryLaunches[0]
    if (-not $first.processExit.exited -or $first.processExit.exitCode -ne 0) {
        throw 'The first PC5 process did not exit cleanly within the observation bound; no second instance was started.'
    }
    if ($first.settingsAfter.exists -and $first.settingsAfter.validJson) {
        $primaryLaunches.Add((Invoke-GuiObservation -Number 2 -Purpose 'settings-restart' -Home $primaryHome `
            -CloseMethod 'the title-bar close button' -Artifact $artifact -EvidenceDirectory $evidenceDirectory)) | Out-Null
    }
    else {
        Write-Warning 'No valid settings.json was saved in the first session; the restart/persistence check is not run.'
    }

    $corruptCheck = Invoke-CorruptSettingsCheck -Home $corruptHome -Artifact $artifact `
        -EvidenceDirectory $evidenceDirectory
    if ($corruptCheck.verdict -eq 'measured-pass-for-this-disposable-Windows-home') {
        $afterQuarantineLaunch = Invoke-GuiObservation -Number 3 -Purpose 'after-quarantine' `
            -Home $corruptHome -CloseMethod 'the title-bar close button' -Artifact $artifact `
            -EvidenceDirectory $evidenceDirectory
    }
    else {
        Write-Warning 'The quarantine/no-overwrite check did not pass; preserving its home and skipping the follow-up GUI launch.'
    }
}
catch {
    $overallError = $_.Exception.Message
    Write-Warning "Acceptance run is incomplete: $overallError"
}
finally {
    [Environment]::SetEnvironmentVariable('PC5_HOME', $originalPc5Home, 'Process')
}

$settingsPersisted = $false
if ($primaryLaunches.Count -ge 2) {
    $firstSettingsAfter = $primaryLaunches[0].settingsAfter
    $secondSettingsBefore = $primaryLaunches[1].settingsBefore
    $secondSettingsAfter = $primaryLaunches[1].settingsAfter
    $firstSettingsMatch = [string]::Equals([string]$firstSettingsAfter.sha256, [string]$secondSettingsBefore.sha256, [System.StringComparison]::OrdinalIgnoreCase)
    $secondSettingsStable = [string]::Equals([string]$secondSettingsAfter.sha256, [string]$firstSettingsAfter.sha256, [System.StringComparison]::OrdinalIgnoreCase)
    $settingsPersisted = $firstSettingsAfter.exists -and $firstSettingsAfter.validJson -and $secondSettingsBefore.exists -and $secondSettingsBefore.validJson -and $firstSettingsMatch -and $secondSettingsStable
}

$screenshots = @()
foreach ($file in (Get-ChildItem -LiteralPath $evidenceDirectory -File -Force)) {
    if ($file.Extension.ToLowerInvariant() -in @('.png', '.jpg', '.jpeg')) {
        $screenshots += [pscustomobject]@{
            relativePath = $file.Name
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        }
    }
}

$finalRecord = [ordered]@{
    schema = 'pc5-windows-acceptance/1'
    startedUtc = $startedUtc
    recordedUtc = [DateTime]::UtcNow.ToString('o')
    artifact = $verification
    host = $hostFacts
    evidenceDirectoryName = $sessionName
    isolatedHomes = @('PC5_HOME', 'PC5_HOME-corrupt-test')
    normalWindowSessions = $primaryLaunches.ToArray()
    settingsPersistedByteForByteAcrossTwoLaunches = [bool]$settingsPersisted
    corruptSettingsCheck = $corruptCheck
    postQuarantineGuiSession = $afterQuarantineLaunch
    screenshots = $screenshots
    harnessError = $overallError
    m23Disposition = 'not accepted by this harness; human review must reconcile every roadmap acceptance criterion and inspect the saved screen evidence'
    evidenceCeiling = 'application builds (E1); this process does not demonstrate any guest OS or Sony PS5 system software execution'
    genuineSonyPs5OperatingSystemExecution = 'not demonstrated'
    cleanup = 'none; all generated homes and evidence are retained for review'
}
$finalRecordPath = Join-Path $evidenceDirectory 'acceptance-record.json'
Write-NewJsonFile -Path $finalRecordPath -Value $finalRecord

Write-Host ''
Write-Host "Evidence record: $finalRecordPath"
Write-Host 'The harness does not mark M23 accepted and does not claim genuine Sony PS5 operating-system execution.'
if (-not [string]::IsNullOrWhiteSpace($overallError)) {
    throw "Acceptance harness ended incomplete: $overallError"
}
