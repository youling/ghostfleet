#requires -Version 7.4
# This bootstrap is distributed independently of the application feed.
[CmdletBinding()]
param(
    [ValidateSet('Enroll','Poll','Status','Desktop')][string]$Action='Status',
    [string]$PolicyPath, [string]$PolicySha256, [string]$InitialOffer
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
$utf8=[Text.UTF8Encoding]::new($false,$true)
$pf=[Environment]::GetFolderPath('ProgramFiles')
$program=Join-Path $pf 'GhostFleet'
$data=Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'GhostFleet'
$guardian=Join-Path $program 'guardian\Manage.ps1'
$pwsh=Join-Path $pf 'PowerShell\7\pwsh.exe'
$taskName='GhostFleet-Windows-Update'
$identity=Join-Path $data 'identity\owner.json'
$current=Join-Path $data 'state\current.json'
$names=@('Invoke-InDesktop.ps1','Read-DesktopExit.ps1','Test-Session.ps1',
    'baseline/WindowsBaseline.psm1','baseline/Read-FleetSecurity.ps1','baseline/events.xml',
    'fixed_job/adapter.py','fixed_job/desktop_cli.py','fixed_job/fixed.py','fixed_job/job_tree.py')
function Digest([byte[]]$Bytes) {
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($Bytes)).ToLowerInvariant()
}
function Need($Ok,[string]$Code) { if ($Ok -isnot [bool] -or !$Ok) { throw $Code } }
function Fields($Object,$Keys) {
    Need ($Object -is [Collections.IDictionary] -and $Object.Count -eq $Keys.Count) 'BAD_SCHEMA'
    foreach ($field in $Keys) { Need ($Object.Keys -ccontains $field) 'BAD_FIELDS' }
}
function Read-Bytes($Path,$Limit=1048576) {
    $file=Get-Item -Force -LiteralPath $Path
    Need (!$file.PSIsContainer -and !$file.LinkType -and !($file.Attributes -band 1024) -and
          $file.Length -gt 0 -and $file.Length -le $Limit) 'INVALID_FILE'
    return ,([IO.File]::ReadAllBytes($file.FullName))
}
function Store($Path,[byte[]]$Bytes) {
    $temp=$Path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    $stream=[IO.File]::Open($temp,'CreateNew','Write','None')
    try { $stream.Write($Bytes); $stream.Flush($true) } finally { $stream.Dispose() }
    [IO.File]::Move($temp,$Path,$true)
}
function Parse([byte[]]$Bytes) {
    ConvertFrom-Json -InputObject $utf8.GetString($Bytes) -AsHashtable -Depth 8 -NoEnumerate
}
function Encode($Value) { return ,$utf8.GetBytes((ConvertTo-Json -InputObject $Value -Depth 8 -Compress)) }
function Verify-Policy($P) {
    Fields $P @('node','device','channel','key','source')
    foreach ($v in $P.Values) { Need ($v -is [string]) 'POLICY_TYPES' }
    Need ($P.node -cmatch '\Anode-[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}\z' -and
          $P.device -cmatch '\A[0-9a-f]{64}\z' -and $P.channel -cin 'canary','stable') 'POLICY_BINDING'
    if ($P.source -cne 'inbox') {
        $uri=[uri]$P.source
        Need ($uri.Scheme -ceq 'https' -and !$uri.UserInfo -and !$uri.Fragment -and !$uri.Query -and
            $uri.IsDefaultPort -and $uri.HostNameType -eq 'Dns') 'HTTPS_REQUIRED'
    }
}
function Get-Envelope($P) {
    if ($P.source -ceq 'inbox') { return ,(Read-Bytes (Join-Path $data 'inbox\latest.json')) }
    $handler=[Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect=$false
    $client=[Net.Http.HttpClient]::new($handler)
    try {
        $client.Timeout=[TimeSpan]::FromSeconds(30)
        $client.MaxResponseContentBufferSize=1048576
        $client.DefaultRequestHeaders.Add('Cache-Control','no-cache')
        $response=$client.GetAsync([uri]$P.source).GetAwaiter().GetResult()
        try {
            Need ([int]$response.StatusCode -eq 200) 'FEED_UNAVAILABLE'
            return ,$response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult()
        } finally { $response.Dispose() }
    } finally { $client.Dispose() }
}
function Open-Release($P,[byte[]]$Raw) {
    $outer=Parse $Raw
    Fields $outer @('body','signature')
    $bytes=[Convert]::FromBase64String($outer.body)
    $proof=[Convert]::FromBase64String($outer.signature)
    $key=[Convert]::FromBase64String($P.key)
    $rsa=[Security.Cryptography.RSA]::Create()
    try {
        $read=0
        $rsa.ImportSubjectPublicKeyInfo($key,[ref]$read)
        Need ($read -eq $key.Length -and $rsa.KeySize -ge 3072 -and
            $rsa.VerifyData($bytes,$proof,[Security.Cryptography.HashAlgorithmName]::SHA256,
                [Security.Cryptography.RSASignaturePadding]::Pss)) 'BAD_SIGNATURE'
    } finally { $rsa.Dispose() }
    $body=Parse $bytes
    Fields $body @('schema','node','device','channel','issued','expires','revision','version','config','files')
    foreach ($k in 'node','device','channel') {
        Need ($body[$k] -is [string] -and $body[$k] -ceq $P[$k]) 'WRONG_TARGET'
    }
    foreach ($k in 'revision','issued','expires') { Need ($body[$k] -is [long] -and $body[$k] -gt 0) 'BAD_COUNTER' }
    Need ($body.schema -ceq 'windows-feed/v1' -and $body.version -is [string] -and
        $body.version -cmatch '\A(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}\z') 'BAD_VERSION'
    $now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    Need ($body.issued -le $now -and $now -lt $body.expires -and $body.expires-$body.issued -le 86400) 'STALE_FEED'
    $c=$body.config
    Fields $c @('desktop','timeout','tailscaleAutoUpdate')
    Need ($c.desktop -is [bool] -and $c.timeout -is [long] -and $c.timeout -ge 5 -and $c.timeout -le 120 -and
        $c.tailscaleAutoUpdate -is [bool] -and $c.tailscaleAutoUpdate) 'INVALID_CONFIG'
    Fields $body.files $names
    $manifest=[ordered]@{}
    foreach ($name in $names) {
        $value=$body.files[$name]
        Need ($value -is [string]) 'INVALID_MEMBER'
        $member=[Convert]::FromBase64String($value)
        Need ($member.Length -gt 0 -and $member.Length -le 262144) 'INVALID_SIZE'
        if ($name -match '\.ps(m)?1$') {
            $errors=$null
            [void][Management.Automation.Language.Parser]::ParseInput($utf8.GetString($member),[ref]$null,[ref]$errors)
            Need ($errors.Count -eq 0) 'INVALID_SCRIPT'
        }
        $manifest[$name]=Digest $member
    }
    $settings=Encode ([ordered]@{desktop=$c.desktop;timeout=$c.timeout;tailscaleAutoUpdate=$true})
    return @{body=$body;manifest=$manifest;bundle=(Digest (Encode $manifest));settings=$settings;config=(Digest $settings)}
}
function Verify-Order($Next,$Old) {
    if (!$Old) { return }
    $b=$Next.body
    Need ($b.revision -ge $Old.revision -and [version]$b.version -ge [version]$Old.version) 'ROLLBACK_DENIED'
    if ($b.version -ceq $Old.version) { Need ($Next.bundle -ceq $Old.bundle) 'REPACK_DENIED' }
    if ($b.revision -eq $Old.revision) {
        Need ($Next.config -ceq $Old.config -and $b.version -ceq $Old.version) 'REVISION_CONFLICT'
    }
}
function Verify-Tree($Path) {
    $item=Get-Item -LiteralPath $Path -Force
    Need ($item.PSIsContainer -and !($item.Attributes -band 1024)) 'UNSAFE_DIRECTORY'
    $acl=Get-Acl -LiteralPath $Path
    $trusted=@('S-1-5-18','S-1-5-32-544','S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
    Need ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -in $trusted) 'UNTRUSTED_OWNER'
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin $trusted -and
            !($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly)) {
            Need (!(($rule.FileSystemRights -band 0x000d0156))) 'UNSAFE_DIRECTORY_ACL'
        }
    }
}
function Ensure-Tree($Path) {
    if (!(Test-Path -LiteralPath $Path)) {
        $acl=[Security.AccessControl.DirectorySecurity]::new()
        $acl.SetSecurityDescriptorSddlForm('O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)')
        [void][IO.FileSystemAclExtensions]::CreateDirectory($acl,$Path)
    }
    Verify-Tree $Path
}
function Verify-Device($P,[bool]$Repair) {
    $ts=Join-Path $pf 'Tailscale\tailscale.exe'
    $json=& $ts status --json 2>$null
    Need ($LASTEXITCODE -eq 0) 'OVERLAY_UNAVAILABLE'
    $s=($json -join ' ') | ConvertFrom-Json
    Need ($s.BackendState -ceq 'Running' -and $s.Self.Online -is [bool] -and $s.Self.Online -and
        !($s.Self.PSObject.Properties['Expired'] -and $s.Self.Expired) -and $s.Self.ID -is [string] -and
        $s.Self.ID.Length -gt 0 -and (Digest $utf8.GetBytes($s.Self.ID)) -ceq $P.device) 'WRONG_DEVICE'
    for ($i=0;$i -lt 2;$i++) {
        $raw=& $ts debug prefs 2>$null
        Need ($LASTEXITCODE -eq 0) 'UPDATE_UNKNOWN'
        $auto=(($raw -join ' ') | ConvertFrom-Json).AutoUpdate
        if ($auto.Apply -is [bool] -and $auto.Apply -and $auto.Check -is [bool] -and $auto.Check) { return }
        if (!$Repair -or $i -gt 0) { break }
        & $ts set --auto-update *> $null
        Need ($LASTEXITCODE -eq 0) 'UPDATE_SETTING_FAILED'
    }
    throw 'UPDATE_REQUIRED'
}
function Verify-Task {
    $task=Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop
    $trigger=@($task.Triggers)
    $user=$task.Principal.UserId
    Need ($task.Description -ceq 'GhostFleet Windows update v1' -and $task.Settings.Enabled -and
        $task.Settings.StartWhenAvailable -and !$task.Settings.DisallowStartIfOnBatteries -and
        !$task.Settings.StopIfGoingOnBatteries -and $task.Settings.MultipleInstances -eq 'IgnoreNew' -and
        $task.Settings.ExecutionTimeLimit -eq 'PT5M' -and $task.Principal.LogonType -eq 'ServiceAccount' -and
        $user -in 'SYSTEM','S-1-5-18','NT AUTHORITY\SYSTEM' -and
        @($task.Actions).Count -eq 1 -and $task.Actions[0].Execute -ieq $pwsh -and
        $task.Actions[0].Arguments -ceq $taskArgs -and $trigger.Count -eq 2 -and
        @($trigger | Where-Object { $_.Enabled -and $_.CimClass.CimClassName -eq 'MSFT_TaskBootTrigger' -and
            !$_.EndBoundary }).Count -eq 1 -and
        @($trigger | Where-Object { $_.Enabled -and $_.CimClass.CimClassName -eq 'MSFT_TaskTimeTrigger' -and
            $_.Repetition.Interval -ceq 'PT15M' -and !$_.Repetition.Duration -and !$_.EndBoundary -and
            [datetime]$_.StartBoundary -le (Get-Date).AddMinutes(2) }).Count -eq 1) 'TASK_DRIFT'
}
function Ensure-Task {
    try { Verify-Task; return } catch {}
    $existing=Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -eq $taskName
    if ($existing) { Need ($existing.Description -ceq 'GhostFleet Windows update v1') 'TASK_CONFLICT' }
    $op=New-ScheduledTaskAction -Execute $pwsh -Argument $taskArgs
    $boot=New-ScheduledTaskTrigger -AtStartup
    $repeat=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
    $options=New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $op -Trigger @($boot,$repeat) -User 'SYSTEM' -Settings $options -Description 'GhostFleet Windows update v1' -Force | Out-Null
    Verify-Task
}
function Resolve-Active($Record) {
    $generation=$Record.generation
    Need ($generation -is [string] -and $generation -cmatch '\A[0-9a-f]{32}\z') 'INVALID_GENERATION'
    $dir=Join-Path $program "releases\$generation"
    $cfg=Join-Path $data "config\$generation"
    foreach ($folder in $cfg,$dir,"$dir\baseline","$dir\fixed_job") { Verify-Tree $folder }
    $config=Read-Bytes "$cfg\fleet.json" 4096
    Need ((Digest $config) -ceq $Record.config) 'CONFIG_DRIFT'
    $manifest=[ordered]@{}
    foreach ($name in $names) { $manifest[$name]=Digest (Read-Bytes (Join-Path $dir $name)) }
    Need ((Digest (Encode $manifest)) -ceq $Record.bundle) 'PROGRAM_DRIFT'
    Need (@(Get-ChildItem -LiteralPath $dir -Recurse -Force).Count -eq $names.Count+2 -and
        @(Get-ChildItem -LiteralPath $cfg -Force).Count -eq 1) 'UNEXPECTED_CONTENT'
    return @{dir=$dir;settings=(Parse $config)}
}
function Read-Record {
    $r=Parse (Read-Bytes $current 4096)
    Fields $r @('generation','previous','bundle','version','revision','config','binding')
    Need ($r.binding -ceq $binding -and $r.revision -is [long] -and $r.revision -gt 0 -and
        $r.bundle -cmatch '\A[a-f0-9]{64}\z' -and $r.config -cmatch '\A[a-f0-9]{64}\z') 'STATE_INVALID'
    return $r
}
function Sync-Release($P,$Next) {
    $old=$null
    $previous=''
    $staging=Join-Path $data 'state\staging.json'
    $generation=$null
    if (Test-Path -LiteralPath $staging) {
        $pending=Parse (Read-Bytes $staging 4096)
        Fields $pending @('binding','generation')
        Need ($pending.binding -ceq $binding -and $pending.generation -is [string] -and
            $pending.generation -cmatch '\A[a-f0-9]{32}\z') 'STAGE_CONFLICT'
        $generation=$pending.generation
    }
    if (Test-Path -LiteralPath $current) {
        $old=Read-Record
        $previous=$old.generation
        if ($generation -and $generation -eq $previous) {
            # A crash after pointer commit leaves a receipt, never a writable target.
            [IO.File]::Delete($staging)
            $generation=$null
        }
        Need (!$generation -or $generation -cne $old.previous) 'STAGE_CONFLICT'
        Verify-Order $Next $old
        if ($Next.body.revision -eq $old.revision) {
            try {
                $null=Resolve-Active $old
                return 'UNCHANGED'
            } catch {
                if ($_.Exception.Message -notin 'PROGRAM_DRIFT','CONFIG_DRIFT','INVALID_FILE','UNEXPECTED_CONTENT' -and
                    $_.CategoryInfo.Category -ne 'ObjectNotFound') { throw }
            }
        }
    } else {
        Need (!(Test-Path -LiteralPath "$data\state\initialized")) 'MISSING_STATE'
    }
    if (!$generation) {
        $generation=[guid]::NewGuid().ToString('N')
        Store $staging (Encode @{binding=$binding;generation=$generation})
    }
    $dir=Join-Path $program "releases\$generation"
    $cfg=Join-Path $data "config\$generation"
    foreach ($folder in $dir,$cfg,"$dir\baseline","$dir\fixed_job") { Ensure-Tree $folder }
    foreach ($folder in $dir,$cfg,"$dir\baseline","$dir\fixed_job") {
        foreach ($entry in Get-ChildItem -LiteralPath $folder -Force -File) {
            if ($entry.Name -cmatch '\A(.+)\.[a-f0-9]{32}\.tmp\z' -and !$entry.LinkType -and
                ($Matches[1] -ceq 'fleet.json' -or $Matches[1] -cin ($names | ForEach-Object { Split-Path $_ -Leaf }))) {
                [IO.File]::Delete($entry.FullName)
            }
        }
    }
    foreach ($name in $names) { Store (Join-Path $dir $name) ([Convert]::FromBase64String($Next.body.files[$name])) }
    Store "$cfg\fleet.json" $Next.settings
    $record=[ordered]@{generation=$generation;previous=$previous;bundle=$Next.bundle;config=$Next.config
        version=$Next.body.version;revision=$Next.body.revision;binding=$binding}
    $null=Resolve-Active $record
    Verify-Device $P $false
    Need ((Digest (Read-Bytes $identity 8192)) -ceq $binding) 'BINDING_CHANGED'
    Need ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $Next.body.expires) 'EXPIRED_AT_COMMIT'
    $saved=if ($old) { ,(Read-Bytes $current 4096) }
    Store $current (Encode $record)
    try {
        $committed=Read-Record
        Need ($committed.generation -ceq $generation) 'COMMIT_UNCONFIRMED'
        $null=Resolve-Active $committed
    } catch {
        if ($old) { Store $current $saved }
        else { [IO.File]::Delete($current) }
        throw 'ACTIVATION_ROLLED_BACK'
    }
    [IO.File]::Delete($staging)
    return 'ACTIVATED'
}

function Invoke-Guardian {
    Need ($IsWindows -and [Environment]::Is64BitProcess -and
        [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq 'X64') 'WINDOWS_X64_REQUIRED'
    $admin=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    $write=$Action -in 'Enroll','Poll'
    if ($write) { Need $admin 'ADMIN_REQUIRED' }
    if ($Action -eq 'Desktop') { Need (!$admin) 'LIMITED_USER_REQUIRED' }
    if ($Action -eq 'Enroll') {
        $incoming=Read-Bytes $PolicyPath 8192
        Need ((Digest $incoming) -ceq $PolicySha256) 'UNAPPROVED_POLICY'
        $p=Parse $incoming
        Verify-Policy $p
        foreach ($folder in $program,$data,"$program\guardian","$program\releases","$data\config",
            "$data\identity","$data\state","$data\inbox") { Ensure-Tree $folder }
    }
    foreach ($folder in $program,$data,"$program\guardian","$program\releases","$data\config",
        "$data\identity","$data\state","$data\inbox") { Verify-Tree $folder }
    if ($write) {
        $lock=[IO.File]::Open("$data\state\update.lock",'OpenOrCreate','ReadWrite','None')
    }
    try {
        if (Test-Path -LiteralPath $identity) {
            $policyBytes=Read-Bytes $identity 8192
            $binding=Digest $policyBytes
            if ($Action -eq 'Enroll') { Need ($binding -ceq $PolicySha256) 'BINDING_CONFLICT' }
            $p=Parse $policyBytes
            Verify-Policy $p
        } else {
            Need ($Action -eq 'Enroll' -and !(Test-Path -LiteralPath $current) -and
                !(Test-Path -LiteralPath "$data\state\initialized")) 'IDENTITY_RECOVERY_REQUIRED'
            $binding=$PolicySha256
        }
        $outcome='LOCAL_ONLY'
        if ($write) {
            $seed=$Action -eq 'Enroll' -and $InitialOffer -and $p.source -ceq 'inbox' -and
                !(Test-Path -LiteralPath "$data\inbox\latest.json") -and !(Test-Path -LiteralPath $current)
            $bytes=if ($seed) { ,(Read-Bytes $InitialOffer) } else { ,(Get-Envelope $p) }
            $next=Open-Release $p $bytes
            if (Test-Path -LiteralPath $current) { Verify-Order $next (Read-Record) }
            Verify-Device $p $true
            if ($Action -eq 'Enroll') {
                if (!(Test-Path -LiteralPath $identity)) { Store $identity $incoming }
                if ($seed) { Store "$data\inbox\latest.json" $bytes }
                $sourceBytes=Read-Bytes $PSCommandPath
                if (!(Test-Path -LiteralPath $guardian) -or
                    (Digest (Read-Bytes $guardian)) -cne (Digest $sourceBytes)) { Store $guardian $sourceBytes }
            }
            Need ($PSCommandPath -ieq $guardian -or $Action -eq 'Enroll') 'NOT_INSTALLED_GUARDIAN'
            Ensure-Task
            $outcome=Sync-Release $p $next
        }
        $record=Read-Record
        $effective=Resolve-Active $record
        if ($write -and !(Test-Path -LiteralPath "$data\state\initialized")) {
            Store "$data\state\initialized" $utf8.GetBytes('v1')
        }
        $lastCheck=$null
        $stamp="$data\state\last-success.json"
        if ($write) {
            $lastCheck=[ordered]@{utc=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();expires=$next.body.expires
                outcome=$outcome;generation=$record.generation;action=$Action}
            Store $stamp (Encode $lastCheck)
        } elseif (Test-Path -LiteralPath $stamp) { $lastCheck=Parse (Read-Bytes $stamp 4096) }
        if ($Action -eq 'Desktop') {
            Need ($effective.settings.desktop -eq $true) 'DESKTOP_DISABLED'
            Verify-Device $p $false
            $session=(Get-Process -Id $PID).SessionId
            Need ($session -gt 0) 'LOGIN_REQUIRED'
            $dir=$effective.dir
            $proof=& $pwsh -NoProfile -NonInteractive -File "$dir\Invoke-InDesktop.ps1" -ScriptPath "$dir\Test-Session.ps1" -SessionId $session -TimeoutSeconds $effective.settings.timeout
            Need ($LASTEXITCODE -eq 0 -and ($proof -join '') -ceq "GF_DESKTOP_LIMITED:$session") 'DESKTOP_UNKNOWN'
            Need ((Read-Record).generation -ceq $record.generation) 'GENERATION_CHANGED'
            $outcome='SAME_USER_LIMITED'
        }
        [ordered]@{outcome=$outcome;version=$record.version;revision=$record.revision;generation=$record.generation
            bundle=$record.bundle;config=$record.config;desktop=$effective.settings.desktop;timeout=$effective.settings.timeout
            lastSuccess=$lastCheck;remote='UNVERIFIED'} | ConvertTo-Json -Compress
    } finally { if ($write) { $lock.Dispose() } }
}
$taskArgs='-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "'+$guardian+'" -Action Poll'
Invoke-Guardian
