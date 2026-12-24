#requires -Version 7.4
# Run a trusted local script once as the SAME user's interactive, limited token.
# No listener, credential, elevated principal, persistent trigger or retry.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ScriptPath,
    [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$SessionId,
    [ValidateRange(5,300)][int]$TimeoutSeconds = 45
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'WINDOWS_REQUIRED' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if ([Security.Principal.WindowsPrincipal]::new($identity).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'LIMITED_USER_REQUIRED' }
$scriptFile = Get-Item -LiteralPath $ScriptPath
if ($scriptFile -isnot [IO.FileInfo] -or $scriptFile.Extension -ne '.ps1' -or
    $scriptFile.FullName.StartsWith('\\') -or $scriptFile.FullName.Contains('"')) {
    throw 'LOCAL_SCRIPT_REQUIRED'
}
$sid = $identity.User.Value
$name = 'GhostFleet-Desktop-' + [guid]::NewGuid().ToString('N')
$dir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) $name
$pwsh = Join-Path $PSHOME 'pwsh.exe'
$registered = $false
$started = $false
$done = $false
[void](New-Item -ItemType Directory -Path $dir)
try {
    # Keep paths and user data out of executable command strings.
    @{ sid=$sid; session=$SessionId; path=$scriptFile.FullName } |
        ConvertTo-Json | Set-Content -LiteralPath "$dir\input.json"
    @'
$ErrorActionPreference = 'Stop'
$req = Get-Content -LiteralPath "$PSScriptRoot\input.json" -Raw | ConvertFrom-Json
$user = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($user.User.Value -ne $req.sid -or (Get-Process -Id $PID).SessionId -ne $req.session -or
    [Security.Principal.WindowsPrincipal]::new($user).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 41 }
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Set-Location -LiteralPath (Split-Path -LiteralPath $req.path)
& "$PSHOME\pwsh.exe" -NoProfile -NonInteractive -File $req.path 1> "$PSScriptRoot\stdout" 2> "$PSScriptRoot\stderr"
if ($null -eq $LASTEXITCODE) { exit 42 }
[IO.File]::WriteAllText("$PSScriptRoot\exit.pending", "exit=$LASTEXITCODE;done")
[IO.File]::Move("$PSScriptRoot\exit.pending", "$PSScriptRoot\exit")
exit 0
'@ | Set-Content -LiteralPath "$dir\run.ps1"
    $action = New-ScheduledTaskAction -Execute $pwsh -WorkingDirectory $dir -Argument '-WindowStyle Hidden -NoProfile -NonInteractive -File .\run.ps1'
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds $TimeoutSeconds) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $task = Register-ScheduledTask -TaskName $name -Principal $principal -Action $action -Settings $settings
    $registered = $true
    $before = ($task | Get-ScheduledTaskInfo).LastRunTime
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $started = $true
    Start-ScheduledTask -InputObject $task
    do {
        Start-Sleep -Milliseconds 250
        $info = Get-ScheduledTaskInfo -TaskName $name
        $done = $info.LastRunTime -gt $before -and (Get-ScheduledTask -TaskName $name).State -eq 'Ready'
        if ($timer.Elapsed.TotalSeconds -ge $TimeoutSeconds) { throw 'DESKTOP_OUTCOME_UNKNOWN' }
    } until ($done)
    if (!(Test-Path -LiteralPath "$dir\exit")) {
        if ($info.LastTaskResult -eq 41) { throw 'DESKTOP_IDENTITY_MISMATCH' }
        throw "DESKTOP_OUTCOME_UNKNOWN:$($info.LastTaskResult)"
    }
    $exitCode = & "$PSScriptRoot/Read-DesktopExit.ps1" -Path "$dir\exit" -TaskResult $info.LastTaskResult
    [Console]::Out.Write([IO.File]::ReadAllText("$dir\stdout"))
    [Console]::Error.Write([IO.File]::ReadAllText("$dir\stderr"))
    exit $exitCode
} finally {
    try {
        if ($registered) {
            try { if ($started -and !$done) { Stop-ScheduledTask -TaskName $name } }
            finally { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
        }
    } finally {
        # Stopping a task can return before Windows has released its streams.
        $cleanup = [Diagnostics.Stopwatch]::StartNew()
        foreach ($file in 'input.json','run.ps1','stdout','stderr','exit.pending','exit') {
            $path = Join-Path $dir $file
            while (Test-Path -LiteralPath $path) {
                try { [IO.File]::Delete($path) }
                catch [IO.IOException] {
                    if ($cleanup.Elapsed.TotalSeconds -ge 5) { throw }
                    Start-Sleep -Milliseconds 100
                }
            }
        }
        [IO.Directory]::Delete($dir)
    }
}
