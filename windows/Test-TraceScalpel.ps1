#requires -Version 7.4
# Run as a standard Windows user. Optional offline directory holds both official ZIPs.
param([string]$PackageDirectory)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Join-Path ([IO.Path]::GetTempPath()) "gf-windows-$([guid]::NewGuid())"
$entry = Join-Path $PSScriptRoot 'TraceScalpel.ps1'
$pins = Get-Content "$PSScriptRoot/tracescalpel.lock.json" -Raw | ConvertFrom-Json -AsHashtable
function Invoke-TestAction([string]$Operation, [hashtable]$Options = @{}) {
    & $entry -Action $Operation -DataRoot $root @Options | ConvertFrom-Json
}
function Assert-Result([bool]$Condition, [string]$Name) {
    if (!$Condition) { throw "FAILED $Name" }
    "PASS $Name"
}
function Assert-Rejected([scriptblock]$Run, [string]$Code) {
    try { $null = & $Run }
    catch {
        if ($_.Exception.Message -notmatch $Code) { throw }
        "PASS $Code"
        return
    }
    throw "Expected $Code"
}
function Get-Options([string]$Release) {
    $options = @{Version=$Release}
    if ($PackageDirectory) {
        $sha = $pins.versions[$Release].source.Substring(0,12)
        $options.Archive = Join-Path $PackageDirectory "TraceScalpel-$Release-windows-x64-$sha.zip"
    }
    return $options
}
$old = Get-Options '0.1.0'
$new = Get-Options '0.1.1'
try {
    $r = Invoke-TestAction Status
    Assert-Result (!$r.active -and !(Test-Path -LiteralPath $root)) 'empty status'
    Assert-Rejected { Invoke-TestAction Install @{Version='9.9.9'} } 'UNREVIEWED_VERSION'
    Assert-Rejected { Invoke-TestAction Rollback } 'NO_PREVIOUS_VERSION'
    $r = Invoke-TestAction Install $old
    Assert-Result ($r.changed -and $r.checked -and $r.active -eq $old.Version) 'initial install'
    $bad = Join-Path $root 'invalid.zip'
    [IO.File]::WriteAllText($bad, 'invalid')
    Assert-Rejected { Invoke-TestAction Install @{Archive=$bad} } 'ARCHIVE_HASH_MISMATCH'
    Assert-Result ((Invoke-TestAction Check).active -eq $old.Version) 'old active after bad archive'
    $r = Invoke-TestAction Install $new
    Assert-Result ($r.active -eq $new.Version -and $r.previous -eq $old.Version) 'upgrade'
    $r = Invoke-TestAction Install $new
    Assert-Result (!$r.changed -and $r.checked -and $r.previous -eq $old.Version) 'unchanged'
    Assert-Rejected { Invoke-TestAction Install @{Archive=$bad} } 'ARCHIVE_HASH_MISMATCH'
    $r = Invoke-TestAction SelfTest
    Assert-Result ($r.fixtureEvents -eq 5 -and $r.contract -eq 'tracescalpel.agent-api.v1') 'synthetic activity'
    $held = [IO.File]::Open((Join-Path $root 'component.lock'), 'Open', 'ReadWrite', 'None')
    try {
        $blocked = $false
        try { $null = Invoke-TestAction Disable } catch [IO.IOException] { $blocked = $true }
        Assert-Result $blocked 'concurrent writer blocked'
    } finally { $held.Dispose() }
    $exe = Join-Path $root "$($pins.versions[$new.Version].executable).exe"
    [IO.File]::WriteAllText($exe, 'invalid')
    Assert-Rejected { Invoke-TestAction Check } 'BINARY_HASH_MISMATCH'
    $r = Invoke-TestAction Rollback
    Assert-Result ($r.active -eq $old.Version -and $r.checked) 'rollback from damaged active'
    Assert-Rejected { Invoke-TestAction Rollback } 'BINARY_HASH_MISMATCH'
    Assert-Result ((Invoke-TestAction Check).active -eq $old.Version) 'damaged previous rejected'
    $r = Invoke-TestAction Install $new
    Assert-Result ($r.active -eq $new.Version -and $r.checked) 'repair'
    $statePath = Join-Path $root 'active.json'
    $hash = $pins.versions[$new.Version].executable
    Assert-Result ($r.active_pin -eq 'PINNED' -and $r.active_sha256 -ceq $hash) 'digest persisted'
    [IO.File]::WriteAllText($statePath, '{"active":"0.1.1","previous":"9.9.9"}')
    $r = Invoke-TestAction Status
    Assert-Result ($r.active_pin -eq 'LEGACY' -and $r.previous_pin -eq 'RETIRED') 'read legacy and retired previous'
    Assert-Rejected { Invoke-TestAction Rollback } 'UNREVIEWED_VERSION'
    $r = Invoke-TestAction Install $new
    Assert-Result ($r.active_sha256 -ceq $hash -and $r.previous -eq '9.9.9') 'explicit migration'
    $mismatch = @{active='0.1.1';previous='0.1.0';active_sha256=('a'*64)} | ConvertTo-Json
    [IO.File]::WriteAllText($statePath, $mismatch)
    Assert-Result ((Invoke-TestAction Status).active_pin -eq 'CHANGED') 'pin mismatch reported'
    Assert-Rejected { Invoke-TestAction Check } 'PIN_CHANGED'
    Assert-Result ([IO.File]::ReadAllText($statePath) -ceq $mismatch) 'no implicit migration'
    $r = Invoke-TestAction Install $new
    Assert-Result ($r.active_sha256 -ceq $hash -and $r.previous_pin -eq 'CHANGED') 'retain old digest on explicit install'
    Assert-Rejected { Invoke-TestAction Rollback } 'PIN_CHANGED'
    [IO.File]::WriteAllText($statePath, '{"active":"9.9.9","previous":null}')
    Assert-Result ((Invoke-TestAction Status).active_pin -eq 'RETIRED') 'retired status'
    Assert-Rejected { Invoke-TestAction Check } 'UNREVIEWED_VERSION'
    Assert-Result ((Invoke-TestAction Disable).previous_pin -eq 'RETIRED') 'disable retired'
    Assert-Result ((Invoke-TestAction Install $new).checked) 'repair after retirement'
    $r = Invoke-TestAction Disable
    Assert-Result (!$r.active -and $r.changed) 'disable'
    Assert-Rejected { Invoke-TestAction SelfTest } 'COMPONENT_INACTIVE'
    Assert-Result (@(Get-ChildItem $root -Filter '*.exe').Count -eq 2) 'only two ordinary executables'
} finally {
    if ((Split-Path $root -Leaf) -match '^gf-windows-[0-9a-f-]{36}$' -and
        (Split-Path $root -Parent) -eq [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetTempPath()) -and
        (Test-Path -LiteralPath $root -PathType Container)) {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}
