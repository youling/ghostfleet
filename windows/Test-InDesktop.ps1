#requires -Version 7.4
# Run locally in a non-elevated interactive session, not on a headless CI host.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$session = (Get-Process -Id $PID).SessionId
if ($session -eq 0) { throw 'INTERACTIVE_SESSION_REQUIRED' }
$dir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ('Desktop test ' + [guid]::NewGuid().ToString('N'))
$probe = Join-Path $dir 'check [1].ps1'
$helper = Join-Path $PSScriptRoot 'Invoke-InDesktop.ps1'
$pwsh = Join-Path $PSHOME 'pwsh.exe'
[void](New-Item -ItemType Directory -Path $dir)
try {
    @'
[IO.File]::WriteAllText("$PSScriptRoot\ran", 'yes')
[Console]::Out.Write("ok-$((Get-Process -Id $PID).SessionId)-测试")
[Console]::Error.Write('fixture-error')
exit 17
'@ | Set-Content -LiteralPath $probe
    $denied = & $pwsh -NoProfile -File $helper -ScriptPath $probe -SessionId ($session + 1) 2>&1
    if (!$LASTEXITCODE -or "$denied" -notmatch 'DESKTOP_IDENTITY_MISMATCH' -or
        (Test-Path -LiteralPath "$dir\ran")) { throw "Wrong-session test failed: $denied" }
    $output = & $pwsh -NoProfile -File $helper -ScriptPath $probe -SessionId $session 2> "$dir\err"
    if ($LASTEXITCODE -ne 17 -or $output -cne "ok-$session-测试" -or
        (Get-Content -LiteralPath "$dir\err" -Raw).Trim() -cne 'fixture-error' -or
        !(Test-Path -LiteralPath "$dir\ran")) { throw "Result forwarding failed: $LASTEXITCODE $output err=$(Get-Content -Raw -LiteralPath "$dir\err") len=$($output.Length) cp=$([Console]::OutputEncoding.CodePage)" }
    'Start-Sleep -Seconds 9' | Set-Content -LiteralPath $probe
    $slow = & $pwsh -NoProfile -File $helper -ScriptPath $probe -SessionId $session -TimeoutSeconds 5 2>&1
    if (!$LASTEXITCODE -or "$slow" -notmatch 'DESKTOP_OUTCOME_UNKNOWN') { throw "Timeout test failed: $slow" }
} finally {
    foreach ($file in 'ran','err','check [1].ps1') {
        $path = Join-Path $dir $file
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
    }
    # The finite sleep fixture may still have the test folder open after stop.
    $wait = [Diagnostics.Stopwatch]::StartNew()
    while ([IO.Directory]::Exists($dir)) {
        try { [IO.Directory]::Delete($dir) }
        catch [IO.IOException] {
            if ($wait.Elapsed.TotalSeconds -gt 12) { throw }
            Start-Sleep -Milliseconds 250
        }
    }
}
'PASS: wrong session denied, UTF-8, stderr and exit 17 preserved, timeout unknown'
