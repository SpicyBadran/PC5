#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$HarnessPath,
    [Parameter(Mandatory = $true)][string]$TemporaryDirectory
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$HarnessPath = (Resolve-Path -LiteralPath $HarnessPath -ErrorAction Stop).Path
if (-not (Test-Path -LiteralPath $TemporaryDirectory -PathType Container)) {
    New-Item -ItemType Directory -Path $TemporaryDirectory -ErrorAction Stop | Out-Null
}
$testRoot = Join-Path $TemporaryDirectory ('pc5-windows-acceptance-tests-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot -ErrorAction Stop | Out-Null

$script:TestCommit = 'a' * 40
$script:TestRunId = '123456789012'
$script:TestAttempt = 1
$script:FailureCount = 0
$script:TestCount = 0
$script:CreatedJunctions = [System.Collections.Generic.List[string]]::new()
$script:CommandProcessor = Join-Path $env:SystemRoot 'System32/cmd.exe'

function Write-TestFailure {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Details
    )

    $line = "$Name - $Details" -replace '[\r\n]+', ' '
    if ($line.Length -gt 2000) { $line = '…' + $line.Substring($line.Length - 1999) }
    $line = $line.Replace('%', '%25')
    Write-Output "::error title=Windows acceptance regression::$line"
    Write-Host "FAIL: $line"
}

function Assert-Condition {
    param(
        [Parameter(Mandatory = $true)][bool]$Condition,
        [Parameter(Mandatory = $true)][string]$Message
    )

    if (-not $Condition) {
        throw $Message
    }
}

function Get-TestManifestDigest {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

    # Deliberately invalid manifest paths get a dummy digest. The fixture writer must never follow
    # traversal, device, or alternate-stream paths just to construct a refusal case.
    $segments = $RelativePath.Split('/')
    $unsafe = $RelativePath.Contains('\') -or $RelativePath.Contains(':') -or [System.IO.Path]::IsPathRooted($RelativePath)
    foreach ($segment in $segments) {
        if ([string]::IsNullOrWhiteSpace($segment)) {
            $unsafe = $true
        }
        if ($segment -in @('.', '..') -or $segment.EndsWith('.') -or $segment.EndsWith(' ')) {
            $unsafe = $true
        }
        if ($segment -match '(?i)^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|COM[1-9\u00B9\u00B2\u00B3]|LPT[1-9\u00B9\u00B2\u00B3])(?:[ .].*|$)') {
            $unsafe = $true
        }
        foreach ($invalidCharacter in [System.IO.Path]::GetInvalidFileNameChars()) {
            if ($segment.Contains([string]$invalidCharacter)) {
                $unsafe = $true
            }
        }
    }
    if ($unsafe) {
        return ('0' * 64)
    }

    $separator = [System.IO.Path]::DirectorySeparatorChar
    $root = [System.IO.Path]::GetFullPath($Bundle).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar))
    if ($root.Length -eq 2 -and $root[1] -eq ':') {
        $root += $separator
    }
    $rootPrefix = if ($root.EndsWith([string]$separator, [System.StringComparison]::Ordinal)) {
        $root
    }
    else {
        $root + $separator
    }
    $nativeRelativePath = $RelativePath.Replace('/', [string]$separator)
    $path = [System.IO.Path]::GetFullPath((Join-Path $root $nativeRelativePath))
    if (-not $path.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        return ('0' * 64)
    }

    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Write-TestManifest {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [Parameter(Mandatory = $true)][string[]]$RelativePaths
    )

    $lines = [System.Collections.Generic.List[string]]::new()
    foreach ($relativePath in $RelativePaths) {
        $hash = Get-TestManifestDigest -Bundle $Bundle -RelativePath $relativePath
        $lines.Add("$hash  $relativePath") | Out-Null
    }
    [System.IO.File]::WriteAllLines(
        (Join-Path $Bundle 'SHA256SUMS.txt'),
        $lines.ToArray(),
        [System.Text.Encoding]::ASCII)
}

function New-TestBundle {
    param([Parameter(Mandatory = $true)][string]$Bundle)

    New-Item -ItemType Directory -Path $Bundle -ErrorAction Stop | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $Bundle 'runtime') -ErrorAction Stop | Out-Null
    [System.IO.File]::WriteAllBytes(
        (Join-Path $Bundle 'PC5.exe'),
        [System.Text.Encoding]::UTF8.GetBytes('synthetic bytes only; never executed'))
    Copy-Item -LiteralPath $HarnessPath -Destination (Join-Path $Bundle 'PC5-Windows-Acceptance.ps1')
    [System.IO.File]::WriteAllText((Join-Path $Bundle 'runtime/support.bin'), 'synthetic support file')
    [System.IO.File]::WriteAllText((Join-Path $Bundle 'README.txt'), 'synthetic verifier fixture')

    $executable = Get-Item -LiteralPath (Join-Path $Bundle 'PC5.exe')
    $provenance = [ordered]@{
        artifactName = 'pc5-windows-test-build'
        sourceCommitSha = $script:TestCommit
        workflowName = 'windows app'
        workflowRunId = $script:TestRunId
        workflowRunAttempt = [string]$script:TestAttempt
        runtimeIdentifier = 'win-x64'
        deployment = 'self-contained, unpackaged test build'
        executable = [ordered]@{
            relativePath = 'PC5.exe'
            sizeBytes = [long]$executable.Length
            sha256 = (Get-FileHash -LiteralPath $executable.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    $json = $provenance | ConvertTo-Json -Depth 6
    [System.IO.File]::WriteAllText(
        (Join-Path $Bundle 'provenance.json'),
        $json,
        [System.Text.UTF8Encoding]::new($false))
    Write-TestManifest -Bundle $Bundle -RelativePaths @(
        'PC5.exe', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
}

function Invoke-HarnessVerify {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [string]$Commit = $script:TestCommit,
        [string]$RunId = $script:TestRunId,
        [int]$Attempt = $script:TestAttempt
    )

    try {
        $output = @(& $HarnessPath -ExpectedCommit $Commit -ExpectedRunId $RunId `
            -ExpectedRunAttempt $Attempt -ArtifactDirectory $Bundle -VerifyOnly 2>&1)
        return [pscustomobject]@{ succeeded = $true; output = $output; error = $null }
    }
    catch {
        return [pscustomobject]@{ succeeded = $false; output = @(); error = $_.Exception.Message }
    }
}

function Assert-VerificationPass {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $script:TestCount++
    $result = Invoke-HarnessVerify -Bundle $Bundle
    try {
        Assert-Condition -Condition $result.succeeded -Message "$Name was refused: $($result.error)"
        $jsonText = $result.output -join [Environment]::NewLine
        $record = $jsonText | ConvertFrom-Json -ErrorAction Stop
        Assert-Condition -Condition ($record.sourceCommitSha -ceq $script:TestCommit) `
            -Message "$Name returned the wrong source SHA"
        Assert-Condition -Condition ($record.workflowRunId -ceq $script:TestRunId) `
            -Message "$Name returned the wrong run ID"
        Assert-Condition -Condition ([int]$record.workflowRunAttempt -eq $script:TestAttempt) `
            -Message "$Name returned the wrong attempt"
        Assert-Condition -Condition ([int]$record.verifiedRuntimeFileCount -eq 3) `
            -Message "$Name returned the wrong verified-file count"
        Write-Host "PASS: $Name"
    }
    catch {
        $script:FailureCount++
        Write-TestFailure -Name $Name -Details $_.Exception.Message
    }
}

function Assert-VerificationRefusal {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ExpectedMessage,
        [string]$Commit = $script:TestCommit,
        [string]$RunId = $script:TestRunId,
        [int]$Attempt = $script:TestAttempt
    )

    $script:TestCount++
    $result = Invoke-HarnessVerify -Bundle $Bundle -Commit $Commit -RunId $RunId -Attempt $Attempt
    if ($result.succeeded) {
        $script:FailureCount++
        Write-TestFailure -Name $Name -Details 'the harness accepted a bundle that should be refused'
        return
    }
    if ($result.error -notlike "*$ExpectedMessage*") {
        $script:FailureCount++
        Write-TestFailure -Name $Name -Details "expected refusal '$ExpectedMessage', got '$($result.error)'"
        return
    }
    Write-Host "PASS: $Name"
}

function Set-TestProvenanceText {
    param(
        [Parameter(Mandatory = $true)][string]$Bundle,
        [Parameter(Mandatory = $true)][string]$OldText,
        [Parameter(Mandatory = $true)][string]$NewText
    )

    $path = Join-Path $Bundle 'provenance.json'
    $text = [System.IO.File]::ReadAllText($path)
    # Windows PowerShell 5.1 and PowerShell 7 format JSON whitespace differently. Match the
    # property/value tokens while allowing any spacing around the colon; fixture semantics stay exact.
    $tokens = @($OldText -split '\s+' | ForEach-Object { [regex]::Escape($_) })
    $pattern = $tokens -join '\s*'
    $match = [regex]::Match($text, $pattern)
    if (-not $match.Success) {
        throw "Synthetic provenance fixture did not contain expected token: $OldText"
    }
    $text = $text.Substring(0, $match.Index) + $NewText + $text.Substring($match.Index + $match.Length)
    [System.IO.File]::WriteAllText($path, $text, [System.Text.UTF8Encoding]::new($false))
}

function New-Junction {
    param(
        [Parameter(Mandatory = $true)][string]$LinkPath,
        [Parameter(Mandatory = $true)][string]$TargetPath
    )

    $command = 'mklink /J "{0}" "{1}"' -f $LinkPath, $TargetPath
    & $script:CommandProcessor /d /c $command | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $LinkPath -PathType Container)) {
        throw "Could not create test junction (cmd exit $LASTEXITCODE): $LinkPath"
    }
    $script:CreatedJunctions.Add($LinkPath) | Out-Null
}

function Remove-TestJunctions {
    foreach ($junction in $script:CreatedJunctions) {
        if (Test-Path -LiteralPath $junction) {
            $command = 'rmdir "{0}"' -f $junction
            & $script:CommandProcessor /d /c $command | Out-Null
        }
    }
    $script:CreatedJunctions.Clear()
}

function Get-TestRelativePath {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$Path
    )

    # Windows PowerShell 5.1 runs on .NET Framework, whose Path API lacks GetRelativePath.
    $fullRoot = [System.IO.Path]::GetFullPath($Root).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar))
    $rootPrefix = $fullRoot + [System.IO.Path]::DirectorySeparatorChar
    $fullPath = [System.IO.Path]::GetFullPath($Path)
    if (-not $fullPath.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Test path is outside the expected root: $Path"
    }
    return $fullPath.Substring($rootPrefix.Length)
}

$originalPc5Home = [Environment]::GetEnvironmentVariable('PC5_HOME', 'Process')
$preservedPc5Home = 'PC5 acceptance verifier regression test: must not be changed'
[Environment]::SetEnvironmentVariable('PC5_HOME', $preservedPc5Home, 'Process')

try {
    $validBundle = Join-Path $testRoot 'valid'
    New-TestBundle -Bundle $validBundle
    $beforeEntries = @(Get-ChildItem -LiteralPath $validBundle -Force -Recurse | ForEach-Object {
        Get-TestRelativePath -Root $validBundle -Path $_.FullName
    } | Sort-Object)
    Assert-VerificationPass -Bundle $validBundle -Name 'valid bundle passes read-only verification'
    Assert-Condition -Condition ([Environment]::GetEnvironmentVariable('PC5_HOME', 'Process') -ceq $preservedPc5Home) `
        -Message 'VerifyOnly changed the caller process PC5_HOME'
    $afterEntries = @(Get-ChildItem -LiteralPath $validBundle -Force -Recurse | ForEach-Object {
        Get-TestRelativePath -Root $validBundle -Path $_.FullName
    } | Sort-Object)
    Assert-Condition -Condition (($beforeEntries -join "`n") -ceq ($afterEntries -join "`n")) `
        -Message 'VerifyOnly changed the extracted bundle file set'
    Write-Host 'PASS: VerifyOnly preserved caller environment and bundle file set'
    $script:TestCount++

    Assert-VerificationRefusal -Bundle $validBundle -Name 'wrong source SHA is rejected' `
        -ExpectedMessage 'Artifact source SHA mismatch' -Commit ('b' * 40)
    Assert-VerificationRefusal -Bundle $validBundle -Name 'wrong workflow run ID is rejected' `
        -ExpectedMessage 'Artifact workflow run id mismatch' -RunId '123456789013'
    Assert-VerificationRefusal -Bundle $validBundle -Name 'wrong workflow attempt is rejected' `
        -ExpectedMessage 'Artifact workflow run attempt mismatch' -Attempt 2

    $arrayWrappedProvenance = Join-Path $testRoot 'array-wrapped-provenance'
    New-TestBundle -Bundle $arrayWrappedProvenance
    $provenancePath = Join-Path $arrayWrappedProvenance 'provenance.json'
    $provenanceText = [System.IO.File]::ReadAllText($provenancePath)
    [System.IO.File]::WriteAllText($provenancePath, "[$provenanceText]", [System.Text.UTF8Encoding]::new($false))
    Assert-VerificationRefusal -Bundle $arrayWrappedProvenance `
        -Name 'array-wrapped provenance object is rejected' `
        -ExpectedMessage 'provenance.json must contain one JSON object'

    $numericAttempt = Join-Path $testRoot 'numeric-attempt'
    New-TestBundle -Bundle $numericAttempt
    Set-TestProvenanceText -Bundle $numericAttempt -OldText '"workflowRunAttempt": "1"' `
        -NewText '"workflowRunAttempt": 1.5'
    Assert-VerificationRefusal -Bundle $numericAttempt -Name 'fractional numeric attempt is rejected' `
        -ExpectedMessage 'workflowRunAttempt must be a positive decimal JSON string'

    $numericRunId = Join-Path $testRoot 'numeric-run-id'
    New-TestBundle -Bundle $numericRunId
    Set-TestProvenanceText -Bundle $numericRunId -OldText '"workflowRunId": "123456789012"' `
        -NewText '"workflowRunId": 123456789012'
    Assert-VerificationRefusal -Bundle $numericRunId -Name 'numeric run ID is rejected' `
        -ExpectedMessage 'workflowRunId must be a positive decimal JSON string'

    $fractionalSize = Join-Path $testRoot 'fractional-size'
    New-TestBundle -Bundle $fractionalSize
    $size = [long](Get-Item -LiteralPath (Join-Path $fractionalSize 'PC5.exe')).Length
    Set-TestProvenanceText -Bundle $fractionalSize -OldText ('"sizeBytes": {0}' -f $size) `
        -NewText ('"sizeBytes": {0}.5' -f $size)
    Assert-VerificationRefusal -Bundle $fractionalSize -Name 'fractional executable size is rejected' `
        -ExpectedMessage 'positive integer size'

    $traversal = Join-Path $testRoot 'traversal'
    New-TestBundle -Bundle $traversal
    Write-TestManifest -Bundle $traversal -RelativePaths @(
        '../outside.txt', 'PC5.exe', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
    Assert-VerificationRefusal -Bundle $traversal -Name 'parent traversal in manifest is rejected' `
        -ExpectedMessage 'Unsafe checksum-manifest path'

    $alternateStream = Join-Path $testRoot 'alternate-stream'
    New-TestBundle -Bundle $alternateStream
    Write-TestManifest -Bundle $alternateStream -RelativePaths @(
        'PC5.exe:stream', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
    Assert-VerificationRefusal -Bundle $alternateStream -Name 'alternate data stream path is rejected' `
        -ExpectedMessage 'Unsafe checksum-manifest path'

    $reservedDevice = Join-Path $testRoot 'reserved-device'
    New-TestBundle -Bundle $reservedDevice
    Write-TestManifest -Bundle $reservedDevice -RelativePaths @(
        'NUL', 'PC5.exe', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
    Assert-VerificationRefusal -Bundle $reservedDevice -Name 'reserved Windows device path is rejected' `
        -ExpectedMessage 'Unsafe checksum-manifest path segment'

    $duplicate = Join-Path $testRoot 'duplicate'
    New-TestBundle -Bundle $duplicate
    Write-TestManifest -Bundle $duplicate -RelativePaths @(
        'PC5.exe', 'pc5.EXE', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
    Assert-VerificationRefusal -Bundle $duplicate -Name 'case-insensitive duplicate manifest path is rejected' `
        -ExpectedMessage 'Duplicate path in SHA256SUMS.txt'

    $extraFile = Join-Path $testRoot 'extra-file'
    New-TestBundle -Bundle $extraFile
    [System.IO.File]::WriteAllText((Join-Path $extraFile 'runtime/unlisted.bin'), 'not listed')
    Assert-VerificationRefusal -Bundle $extraFile -Name 'unlisted runtime file is rejected' `
        -ExpectedMessage 'Unlisted file is present in the artifact'

    $largeReadme = Join-Path $testRoot 'large-readme'
    New-TestBundle -Bundle $largeReadme
    [System.IO.File]::WriteAllText(
        (Join-Path $largeReadme 'README.txt'),
        ('R' * 70000),
        [System.Text.Encoding]::ASCII)
    Assert-VerificationRefusal -Bundle $largeReadme -Name 'oversized README metadata is rejected' `
        -ExpectedMessage 'README.txt exceeds'

    $largeManifest = Join-Path $testRoot 'large-manifest'
    New-TestBundle -Bundle $largeManifest
    [System.IO.File]::WriteAllText(
        (Join-Path $largeManifest 'SHA256SUMS.txt'),
        ('0' * 1048577),
        [System.Text.Encoding]::ASCII)
    Assert-VerificationRefusal -Bundle $largeManifest -Name 'oversized checksum manifest is rejected' `
        -ExpectedMessage 'SHA256SUMS.txt exceeds'

    $tampered = Join-Path $testRoot 'tampered'
    New-TestBundle -Bundle $tampered
    [System.IO.File]::AppendAllText((Join-Path $tampered 'PC5.exe'), 'tampered')
    Assert-VerificationRefusal -Bundle $tampered -Name 'modified executable is rejected' `
        -ExpectedMessage 'PC5.exe differs from provenance.json'

    $junctionBundle = Join-Path $testRoot 'junction-bundle'
    New-TestBundle -Bundle $junctionBundle
    $outside = Join-Path $testRoot 'outside'
    New-Item -ItemType Directory -Path $outside | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $outside 'payload.bin'), 'outside the bundle')
    $junction = Join-Path $junctionBundle 'redirect'
    New-Junction -LinkPath $junction -TargetPath $outside
    Write-TestManifest -Bundle $junctionBundle -RelativePaths @(
        'PC5.exe', 'PC5-Windows-Acceptance.ps1', 'runtime/support.bin')
    $outsideHash = (Get-FileHash -LiteralPath (Join-Path $outside 'payload.bin') -Algorithm SHA256).Hash.ToLowerInvariant()
    $manifest = Join-Path $junctionBundle 'SHA256SUMS.txt'
    [System.IO.File]::AppendAllText($manifest, "$outsideHash  redirect/payload.bin`r`n", [System.Text.Encoding]::ASCII)
    Assert-VerificationRefusal -Bundle $junctionBundle -Name 'nested junction is rejected before manifest file access' `
        -ExpectedMessage 'reparse point'
    Remove-TestJunctions

    $rootJunction = Join-Path $testRoot 'root-junction'
    New-Junction -LinkPath $rootJunction -TargetPath $validBundle
    $script:TestCount++
    $rootResult = Invoke-HarnessVerify -Bundle $rootJunction
    if ($rootResult.succeeded -or $rootResult.error -notlike '*Artifact root is a reparse point*') {
        $script:FailureCount++
        $rootFailure = if ($rootResult.succeeded) {
            'the harness accepted a root junction'
        } else {
            "expected an Artifact root is a reparse point refusal, got '$($rootResult.error)'"
        }
        Write-TestFailure -Name 'root junction is rejected' -Details $rootFailure
    }
    else {
        Write-Host 'PASS: root junction is rejected'
    }
    Remove-TestJunctions

    Assert-Condition -Condition ([Environment]::GetEnvironmentVariable('PC5_HOME', 'Process') -ceq $preservedPc5Home) `
        -Message 'Verification failure changed the caller process PC5_HOME'
    Write-Host 'PASS: verification failures preserved caller process PC5_HOME'
    $script:TestCount++
}
catch {
    $script:TestCount++
    $script:FailureCount++
    Write-TestFailure -Name 'uncaught regression test failure' -Details $_.Exception.Message
}
finally {
    Remove-TestJunctions
    [Environment]::SetEnvironmentVariable('PC5_HOME', $originalPc5Home, 'Process')
    if (Test-Path -LiteralPath $testRoot) {
        Remove-Item -LiteralPath $testRoot -Recurse -Force
    }
}

Write-Host "Windows acceptance harness regression tests: $($script:TestCount - $script:FailureCount)/$($script:TestCount) passed"
if ($script:FailureCount -ne 0) {
    throw "$($script:FailureCount) Windows acceptance harness regression test(s) failed"
}
