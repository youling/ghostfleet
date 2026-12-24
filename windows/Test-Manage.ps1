#requires -Version 7.4
param([switch]$Hosted)
$ErrorActionPreference='Stop'
$root=Join-Path ([IO.Path]::GetTempPath()) ('win-'+[guid]::NewGuid().ToString('N'))
$null=New-Item -ItemType Directory -Path $root
$original=$PSScriptRoot
. "$original/Publish.ps1"
$key=[Security.Cryptography.RSA]::Create(3072)
$owner=@{node=('node-'+[guid]::NewGuid().ToString());device=('a'*64);channel='canary'
    key=[Convert]::ToBase64String($key.ExportSubjectPublicKeyInfo());source='inbox'}
$package=New-WindowsOffer -Root $original
$baseArgs=@{Root=$original;Signer=$key;Policy=$owner;Version='1.0.0';Revision=1;Desktop=$true;Timeout=30;PackageSha256=$package}
$scriptPath=Join-Path $root 'fixture.ps1'
$programDir=Join-Path $root 'Program'
$dataDir=Join-Path $root 'Data'
$task='GhostFleet-Fixture-'+[guid]::NewGuid().ToString('N')
$source=Get-Content -Raw "$original/Manage.ps1"
$source=$source.Replace("Join-Path "+'$pf'+" 'GhostFleet'","'$($programDir.Replace("'","''"))'").Replace(
    "Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'GhostFleet'","'$($dataDir.Replace("'","''"))'").Replace(
    "'GhostFleet-Windows-Update'","'$task'")
$fixture=@'
function Verify-Device($P,$Repair) { if ($P.device -ne ('a'*64)) { throw 'WRONG_DEVICE' } }
'@
if (!$Hosted) {
    $fixture+=([Environment]::NewLine+@'
function Verify-Tree($Path) { $null=Get-Item -LiteralPath $Path }
function Ensure-Tree($Path) { [void][IO.Directory]::CreateDirectory($Path) }
function Ensure-Task {}
'@)
    $source=$source.Replace("Need "+'$admin'+" 'ADMIN_REQUIRED'","Need (1 -eq 1) 'FIXTURE'")
} elseif ($env:RUNNER_OS -ne 'Windows' -or $env:GITHUB_ACTIONS -ne 'true') { throw 'FRESH_WINDOWS_RUNNER_ONLY' }
$source=$source.TrimEnd()
if (!$source.EndsWith("Invoke-Guardian") -or !$source.Contains($dataDir) -or !$source.Contains($programDir)) { throw 'FIXTURE_ERROR' }
$source=$source.Substring(0,$source.LastIndexOf('Invoke-Guardian'))+$fixture+[Environment]::NewLine+'Invoke-Guardian'
Set-Content $scriptPath $source -Encoding utf8
$path=Join-Path $root 'policy.json'
$owner|ConvertTo-Json -Compress|Set-Content $path
$pin=(Get-FileHash $path).Hash.ToLowerInvariant()
$offer=Join-Path $root 'initial.json'
$inbox="$dataDir\inbox\latest.json"
$active="$dataDir\state\current.json"
$guard="$programDir\guardian\Manage.ps1"
$enroll=@{Action='Enroll';PolicyPath=$path;PolicySha256=$pin;InitialOffer=$offer}
function Assert-Test($Ok,$Message) { if (!$Ok) { throw "FAILED_$Message" } }
function Reject($Operation,$Reason) {
    $before=(Get-FileHash $active).Hash
    try { &$Operation; throw 'EXPECTED_REJECTION' } catch { if ($_.Exception.Message -notmatch $Reason) { throw } }
    Assert-Test ($before -ceq (Get-FileHash $active).Hash) 'CHANGED_ON_REJECTION'
}
try {
    New-WindowsOffer @baseArgs | Set-Content $offer
    $first=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($first.outcome -eq 'ACTIVATED' -and $first.timeout -eq 30) 'FIRST'
    $same=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($same.outcome -eq 'UNCHANGED' -and $same.generation -ceq $first.generation) 'REPEAT'
    Set-Content "$dataDir\config\$($same.generation)\fleet.json" '{}'
    $fix=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($fix.outcome -eq 'ACTIVATED' -and $fix.timeout -eq 30) 'REPAIR_CONFIG'
    Set-Content "$programDir\releases\$($fix.generation)\Test-Session.ps1" 'drift'
    $fixed=& $guard -Action Poll | ConvertFrom-Json
    Assert-Test ($fixed.outcome -eq 'ACTIVATED') 'REPAIR_FILE'
    $test=Get-Content -Raw $offer | ConvertFrom-Json
    $test.signature=$test.body.Substring(0,64)
    $test|ConvertTo-Json|Set-Content $inbox
    Reject { & $guard -Action Poll } 'BAD_SIGNATURE'
    New-WindowsOffer @baseArgs -Issued ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-90000) | Set-Content $inbox
    Reject { & $guard -Action Poll } 'STALE_FEED'
    $owner.channel='stable'
    New-WindowsOffer @baseArgs | Set-Content $inbox
    Reject { & $guard -Action Poll } 'WRONG_TARGET'
    $owner.channel='canary'
    $baseArgs.Timeout=55
    New-WindowsOffer @baseArgs | Set-Content $inbox
    Reject { & $guard -Action Poll } 'REVISION_CONFLICT'
    $baseArgs.Revision=2
    $baseArgs.Version='1.1.0'
    $baseArgs.Desktop=$false
    $candidate=Join-Path $root 'next'
    foreach ($sub in 'baseline','fixed_job') { [void][IO.Directory]::CreateDirectory("$candidate\$sub") }
    foreach ($member in 'Invoke-InDesktop.ps1','Read-DesktopExit.ps1','Test-Session.ps1',
        'baseline/WindowsBaseline.psm1','baseline/Read-FleetSecurity.ps1','baseline/events.xml',
        'fixed_job/adapter.py','fixed_job/desktop_cli.py','fixed_job/fixed.py','fixed_job/job_tree.py') {
        Copy-Item -LiteralPath "$original\$member" -Destination "$candidate\$member"
    }
    Add-Content -LiteralPath "$candidate\Test-Session.ps1" -Value '# synthetic release 2'
    $baseArgs.Root=$candidate
    $baseArgs.PackageSha256=New-WindowsOffer -Root $candidate
    Assert-Test ($baseArgs.PackageSha256 -cne $package) 'CHANGED_BYTES'
    New-WindowsOffer @baseArgs | Set-Content $inbox
    $lock=[IO.File]::Open("$dataDir\state\update.lock",'Open','ReadWrite','None')
    try { Reject { & $guard -Action Poll } 'update\.lock' } finally { $lock.Dispose() }
    if ($Hosted) {
        $last=(Get-ScheduledTaskInfo -TaskName $task).LastRunTime
        for ($i=0;$i -lt 120;$i++) {
            Start-Sleep 1
            $info=Get-ScheduledTaskInfo -TaskName $task
            # Task state and LastTaskResult are independent snapshots. Ready can
            # arrive while the earlier query still reports SCHED_S_TASK_RUNNING.
            if ($info.LastRunTime -gt $last -and $info.LastTaskResult -eq 0 -and
                (Get-ScheduledTask -TaskName $task).State -eq 'Ready' -and
                (Get-Content -Raw "$dataDir\state\last-success.json"|ConvertFrom-Json).action -eq 'Poll' -and
                (Get-Content -Raw $active|ConvertFrom-Json).revision -eq 2) { break }
        }
        Assert-Test ($i -lt 120 -and $info.LastTaskResult -eq 0 -and $info.LastRunTime -gt $last) "SCHEDULED_$($info.LastTaskResult)"
        Write-Output 'WINDOWS_TIMER_NATURAL_OK'
        $result=& $guard -Action Status | ConvertFrom-Json
    } else { $result=& $guard -Action Poll | ConvertFrom-Json }
    Assert-Test ($result.version -eq '1.1.0' -and !$result.desktop -and $result.timeout -eq 55 -and
        $result.bundle -ceq $baseArgs.PackageSha256) 'UPGRADE'
    if ($Hosted) {
        Disable-ScheduledTask -TaskName $task | Out-Null
        $repair=& $scriptPath @enroll | ConvertFrom-Json
        Assert-Test ($repair.outcome -eq 'UNCHANGED' -and (Get-ScheduledTask -TaskName $task).Settings.Enabled) 'TASK_REPAIR'
    }
    $baseArgs.Revision=3
    $baseArgs.Timeout=75
    New-WindowsOffer @baseArgs | Set-Content $inbox
    $changed=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($changed.bundle -ceq $result.bundle -and $changed.timeout -eq 75) 'CONFIG_ONLY'
    $null=Remove-Item -LiteralPath "$programDir\releases\$($changed.generation)\Test-Session.ps1"
    $restore=& $guard -Action Poll | ConvertFrom-Json
    Assert-Test ($restore.outcome -eq 'ACTIVATED') 'MISSING_FILE'
    Rename-Item -LiteralPath "$programDir\releases\$($restore.generation)\baseline" -NewName 'missing'
    $again=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($again.outcome -eq 'ACTIVATED') 'MISSING_DIRECTORY'
    $baseArgs.Revision=4
    New-WindowsOffer @baseArgs | Set-Content $inbox
    $fault=Join-Path $root 'expiry.ps1'
    $source.Replace('Verify-Device $P $false','$Next.body.expires=0') | Set-Content $fault
    Reject { & $fault @enroll } 'EXPIRED_AT_COMMIT'
    $pending=Get-Content -Raw "$dataDir\state\staging.json" | ConvertFrom-Json
    Assert-Test ($pending.generation -ne $again.generation) 'STAGING_IS_ACTIVE'
    Set-Content -LiteralPath "$programDir\releases\$($pending.generation)\Test-Session.ps1.$([guid]::NewGuid().ToString('N')).tmp" 'incomplete'
    $source.Replace('$committed=Read-Record',"throw 'INJECT_READBACK_FAILURE'") | Set-Content $fault
    Reject { & $fault @enroll } 'ACTIVATION_ROLLED_BACK'
    $resumed=& $scriptPath @enroll | ConvertFrom-Json
    Assert-Test ($resumed.generation -eq $pending.generation) 'STAGING_REUSE'
    $pending|ConvertTo-Json|Set-Content "$dataDir\state\staging.json"
    $confirmed=& $guard -Action Poll | ConvertFrom-Json
    Assert-Test ($confirmed.outcome -eq 'UNCHANGED' -and !(Test-Path "$dataDir\state\staging.json")) 'RECOVER_COMMITTED'
    Write-Output 'WINDOWS_COMMIT_GUARD_OK'
    Copy-Item $offer $inbox -Force
    Reject { & $scriptPath @enroll } 'ROLLBACK_DENIED'
    Assert-Test ((Get-FileHash $path).Hash -eq (Get-FileHash "$dataDir\identity\owner.json").Hash) 'IDENTITY'
    Write-Output "WINDOWS_CONVERGED hosted=$Hosted pin=$package"
} finally {
    $key.Dispose()
    if ($Hosted -and (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue)) {
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
    }
    if ((Split-Path $root -Parent) -eq [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetTempPath()) -and
        (Split-Path $root -Leaf) -match '^win-[a-f0-9]{32}$') { Remove-Item -LiteralPath $root -Recurse -Force }
}
