$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot WindowsBaseline.psm1) -Force
$policy = [pscustomobject]@{ self_id='desktop'; controller_id='manager'; controller_name='operator.lab.example'; controller_tag='tag:management' }
function Fixture {
    '{"BackendState":"Running","Self":{"ID":"desktop","Online":true,"TailscaleIPs":["100.64.0.3"]},"Peer":{"synthetic":{"ID":"manager","DNSName":"operator.lab.example.","Online":true,"Tags":["tag:management"],"TailscaleIPs":["100.64.0.7","fd00::1"]}}}' | ConvertFrom-Json
}
if ((Resolve-FleetWindowsPeer $policy (Fixture)) -ne '100.64.0.7') { throw 'positive' }
foreach ($change in @(
    { $s.BackendState='Stopped' }, { $s.Self.ID='other' }, { $s.Self.Online=$false },
    { $p.ID='MANAGER' }, { $p.DNSName='other.lab.example' }, { $p.Tags=@('tag:other') },
    { $p.Online='false' }, { $p | Add-Member Expired $true }, { $p.TailscaleIPs=@('100.128.1.2') },
    { $p.TailscaleIPs=@('100.64.0.7','100.64.0.8') }, { $p.TailscaleIPs=@('100.64.0.3') },
    { $s.Peer | Add-Member duplicate $p },
    { $s.Peer | Add-Member other ([pscustomobject]@{ID='other';DNSName='other.lab.example';TailscaleIPs=@('100.64.0.7')}) }
)) {
    $s=Fixture
    $p=$s.Peer.synthetic
    & $change
    try { $null=Resolve-FleetWindowsPeer $policy $s } catch { continue }
    throw "unexpected admission $change"
}
[xml]$query = Get-Content (Join-Path $PSScriptRoot events.xml) -Raw
function Get-WinEvent {
    [CmdletBinding()]
    param($ListLog,$FilterHashtable,$MaxEvents)
    if ($ListLog) { return [pscustomobject]@{ IsEnabled=($ListLog -ne 'System') } }
    if ($FilterHashtable.LogName -eq 'OpenSSH/Operational') {
        foreach ($verb in 'Accepted','Failed','Other') {
            $event=[pscustomobject]@{Id=4;Raw="<Event><Data Name='payload'>$verb publickey for SENSITIVE</Data></Event>"}
            $event | Add-Member ScriptMethod ToXml {return $this.Raw}
            $event
        }
        return
    }
    foreach ($id in $FilterHashtable.Id) {
        if ($query.OuterXml -notmatch "EventID=$id\b") { throw 'query drift' }
    }
    if ($FilterHashtable.Id -contains 1102) { return [pscustomobject]@{Id=1102;Message='SENSITIVE'} }
    if ($noAccess) { throw 'SENSITIVE' }
    1..$MaxEvents | ForEach-Object { [pscustomobject]@{Id=4625} }
}
$noAccess=$false
$json=& (Join-Path $PSScriptRoot Read-FleetSecurity.ps1) -Limit 5
$r=$json|ConvertFrom-Json
if ($json -match 'SENSITIVE' -or $r.external_receipt -ne 'UNVERIFIED' -or
    $r.streams[0].state -ne 'TRUNCATED' -or $r.streams[0].review -notcontains 'REPEATED_FAILURES' -or
    $r.streams[1].review -notcontains 'LOG_CLEARED' -or $r.streams[2].state -ne 'DISABLED' -or
    $r.streams[3].counts.SSH_ACCEPTED -ne 1 -or $r.streams[3].counts.SSH_FAILED -ne 1 -or
    $r.streams[3].counts.SSH_OTHER -ne 1) { throw 'triage failure' }
$noAccess=$true
$r=(& (Join-Path $PSScriptRoot Read-FleetSecurity.ps1)) | ConvertFrom-Json
if ($r.streams[0].state -ne 'UNKNOWN') { throw 'missing events must not pass' }
'Windows baseline and event fixtures passed'
