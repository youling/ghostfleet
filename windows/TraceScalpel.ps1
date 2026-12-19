#requires -Version 7.4
# GhostFleet Windows x64 pilot. See README.md before enabling this component.
[CmdletBinding()]
param(
    [ValidateSet('Status','Install','Check','SelfTest','Rollback','Disable')]
    [string]$Action = 'Status',
    [string]$Version,
    [string]$Archive,
    [string]$DataRoot = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'GhostFleet\TraceScalpel')
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'WINDOWS_X64_REQUIRED'
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'USE_NON_ELEVATED_ACCOUNT'
}
if ($Action -ne 'Install' -and ($Archive -or $Version)) { throw 'INSTALL_OPTIONS_ONLY' }
. "$PSScriptRoot/Invoke-TraceScalpel.ps1"
$catalog = Get-Content -LiteralPath "$PSScriptRoot/tracescalpel.lock.json" -Raw | ConvertFrom-Json -AsHashtable
$DataRoot = [IO.Path]::GetFullPath($DataRoot, $PWD.Path)
$statePath = Join-Path $DataRoot 'active.json'

function Get-Pin([string]$Release) {
    if ($Release -notmatch '^\d+\.\d+\.\d+$' -or !$catalog.versions.Contains($Release)) {
        throw 'UNREVIEWED_VERSION'
    }
    return $catalog.versions[$Release]
}

function Assert-RegularPath([string]$Path) {
    $file = [IO.FileInfo]::new($Path)
    if ($null -ne $file.LinkTarget -or ($file.Exists -and ($file.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw 'UNSUPPORTED_LINK'
    }
}

function Publish-ComponentFile([string]$Source, [string]$Destination) {
    # A recently closed file can briefly remain locked on Windows. Retry the
    # atomic rename only, never repeat program execution or remove the old file.
    for ($attempt = 0; ; $attempt++) {
        try { [IO.File]::Move($Source, $Destination, $true); return }
        catch [IO.IOException], [UnauthorizedAccessException] {
            if ($attempt -ge 4 -or ($_.Exception.HResult -band 65535) -notin 5,32,33) { throw }
            Start-Sleep -Milliseconds (100 * ($attempt + 1))
        }
    }
}

function Install-Package([string]$Release, $Pin, [string]$Target) {
    $id = [guid]::NewGuid().ToString('N')
    $download = Join-Path $DataRoot "$id.zip"
    $stage = Join-Path $DataRoot "$id.tmp"
    try {
        if ($Archive) {
            $zipPath = (Get-Item -LiteralPath $Archive).FullName
        } else {
            $asset = "TraceScalpel-$Release-windows-x64-$($Pin.source.Substring(0,12)).zip"
            $url = "https://github.com/youling/TraceScalpel/releases/download/v$Release/$asset"
            Invoke-WebRequest -Uri $url -OutFile $download -TimeoutSec 90
            $zipPath = $download
        }
        $stream = [IO.File]::OpenRead($zipPath)
        try {
            if ((Get-FileHash -InputStream $stream).Hash -ne $Pin.archive) { throw 'ARCHIVE_HASH_MISMATCH' }
            $stream.Position = 0
            $zip = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Read)
            try {
                $entry = $zip.GetEntry('tracescalpel.exe')
                if (!$entry) { throw 'MISSING_NORMAL_ENTRY' }
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $stage, $false)
            } finally { $zip.Dispose() }
        } finally { $stream.Dispose() }
        if ((Get-FileHash -LiteralPath $stage).Hash -ne $Pin.executable) { throw 'BINARY_HASH_MISMATCH' }
        Publish-ComponentFile $stage $Target
    } finally {
        [IO.File]::Delete($stage)
        [IO.File]::Delete($download)
    }
}

function Get-PointerStatus($Release, $Digest) {
    if ($null -eq $Release) { return 'NONE' }
    if (!$catalog.versions.Contains($Release)) { return 'RETIRED' }
    if ($null -eq $Digest) { return 'LEGACY' }
    if ($Digest -cne $catalog.versions[$Release].executable) { return 'CHANGED' }
    return 'PINNED'
}

$report = [ordered]@{
    component='TraceScalpel'; action=$Action; preferred=$catalog.preferred
    active=$null; previous=$null; changed=$false; checked=$false
    active_sha256=$null; previous_sha256=$null; active_pin='NONE'; previous_pin='NONE'
}
if ($Action -eq 'Status' -and ![IO.Directory]::Exists($DataRoot)) {
    $report | ConvertTo-Json -Compress
    return
}
[void][IO.Directory]::CreateDirectory($DataRoot)
if ([IO.DirectoryInfo]::new($DataRoot).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'UNSUPPORTED_LINK' }
$lockPath = Join-Path $DataRoot 'component.lock'
Assert-RegularPath $lockPath
$lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
try {
    Assert-RegularPath $statePath
    if ([IO.File]::Exists($statePath)) {
        $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json -AsHashtable
        if ($state -isnot [Collections.IDictionary]) { throw 'BAD_STATE' }
        foreach ($field in 'active','previous') {
            $versionValue = $state[$field]
            $hash = $state["${field}_sha256"]
            if (!$state.Contains($field) -or
                ($null -ne $versionValue -and ($versionValue -isnot [string] -or
                  $versionValue -cnotmatch '\A[0-9]+\.[0-9]+\.[0-9]+\z')) -or
                ($null -ne $hash -and (!$versionValue -or $hash -isnot [string] -or
                  $hash -cnotmatch '\A[a-f0-9]{64}\z'))) { throw 'BAD_STATE' }
            $report[$field] = $versionValue
            $report["${field}_sha256"] = $hash
            $report["${field}_pin"] = Get-PointerStatus $versionValue $hash
        }
    }
    $targetVersion = $report.active
    $targetHash = $report.active_sha256
    switch ($Action) {
        'Install' {
            [Console]::Error.WriteLine('Reverse-engineering tool. Authorized use only. Protect the controller. Read windows/README.md.')
            $targetVersion = if ($Version) { $Version } else { $catalog.preferred }
        }
        'Rollback' {
            if (!$report.previous) { throw 'NO_PREVIOUS_VERSION' }
            $targetVersion = $report.previous
            $targetHash = $report.previous_sha256
        }
        'Disable' { $targetVersion = $null; $targetHash = $null }
    }
    if ($Action -notin 'Status','Disable') {
        if (!$targetVersion) { throw 'COMPONENT_INACTIVE' }
        $pin = Get-Pin $targetVersion
        if ($Action -ne 'Install' -and $targetHash -and $targetHash -cne $pin.executable) {
            throw 'PIN_CHANGED'
        }
        $targetHash = $pin.executable
        $target = Join-Path $DataRoot "$($pin.executable).exe"
        Assert-RegularPath $target
        if ($Action -eq 'Install') {
            if (![IO.File]::Exists($target) -or (Get-FileHash -LiteralPath $target).Hash -ne $pin.executable) {
                Install-Package $targetVersion $pin $target
                $report.changed = $true
            } elseif ($Archive -and (Get-FileHash -LiteralPath $Archive).Hash -ne $pin.archive) {
                throw 'ARCHIVE_HASH_MISMATCH'
            }
        }
        $probe = @{Executable=$target; Digest=$pin.executable; Release=$targetVersion}
        $report.contract = Invoke-TraceScalpel @probe
        $report.checked = $true
        if ($Action -eq 'SelfTest') { $report.fixtureEvents = Invoke-TraceScalpel @probe -Fixture }
    }
    # Do not silently migrate legacy state during read-only checks.
    if ($Action -in 'Install','Disable','Rollback' -and
        ($targetVersion -ne $report.active -or $targetHash -cne $report.active_sha256)) {
        if ($targetVersion -ne $report.active -or $report.active_sha256) {
            $report.previous = $report.active
            $report.previous_sha256 = $report.active_sha256
            $report.previous_pin = $report.active_pin
        }
        $report.active = $targetVersion
        $report.active_sha256 = $targetHash
        $report.active_pin = Get-PointerStatus $targetVersion $targetHash
        $next = @{active=$report.active;previous=$report.previous
                  active_sha256=$report.active_sha256;previous_sha256=$report.previous_sha256} | ConvertTo-Json -Compress
        $tmp = Join-Path $DataRoot "$([guid]::NewGuid()).json"
        try {
            [IO.File]::WriteAllText($tmp, $next)
            Publish-ComponentFile $tmp $statePath
        } finally { [IO.File]::Delete($tmp) }
        $report.changed = $true
    }
    $report | ConvertTo-Json -Compress
} finally { $lock.Dispose() }
