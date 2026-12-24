# Pure receipt regression, no desktop or scheduled task needed.
$ErrorActionPreference = 'Stop'
$read = Join-Path $PSScriptRoot 'Read-DesktopExit.ps1'
$path = [IO.Path]::GetTempFileName()
try {
    foreach ($code in 0, 17, -1, 2147483647, -2147483648) {
        [IO.File]::WriteAllText($path, "exit=$code;done")
        if ((& $read -Path $path -TaskResult 0) -ne $code) { throw 'EXIT_MISMATCH' }
    }
    foreach ($text in '', '0', 'exit=0', 'exit=0;don', "exit=0;done`n", 'exit=2147483648;done',
            'exit=;done', 'exit=0;done', $null) {
        if ($null -eq $text) { [IO.File]::Delete($path) } else { [IO.File]::WriteAllText($path, $text) }
        $taskResult = if ($text -ceq 'exit=0;done') { 42 } else { 0 }
        try { & $read -Path $path -TaskResult $taskResult; throw 'FALSE_SUCCESS' }
        catch { if ($_.Exception.Message -ne 'DESKTOP_OUTCOME_UNKNOWN') { throw } }
    }
    'PASS: 5 complete records, 9 invalid or incomplete outcomes'
} finally { [IO.File]::Delete($path) }
