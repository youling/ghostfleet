# Native stdio contract from youling/TraceScalpel docs/AGENT-API.md.
# Only the two fixed, unprivileged operations below are exposed.
function Invoke-TraceScalpel {
    param([string]$Executable, [string]$Digest, [string]$Release, [switch]$Fixture)
    $handle = [IO.File]::OpenRead($Executable)
    $proc = [Diagnostics.Process]::new()
    try {
        if ((Get-FileHash -InputStream $handle).Hash -ne $Digest) { throw 'BINARY_HASH_MISMATCH' }
        $info = $proc.StartInfo
        $info.FileName = $Executable
        $info.WorkingDirectory = Split-Path $Executable
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.RedirectStandardInput = $true
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $info.StandardInputEncoding = [Text.UTF8Encoding]::new($false)
        $info.Environment.Clear()
        foreach ($key in 'SystemRoot','WINDIR','TEMP','TMP','LOCALAPPDATA','USERPROFILE') {
            $info.Environment[$key] = [Environment]::GetEnvironmentVariable($key)
        }
        $info.Environment['TRACESCALPEL_FIXTURE_DIR'] = $info.WorkingDirectory
        $method = if ($Fixture) { 'camera.run_fixture' } else { 'camera.capabilities' }
        $id = [guid]::NewGuid().ToString('N')
        $request = @{jsonrpc='2.0';id=$id;method=$method} | ConvertTo-Json -Compress
        if (!$proc.Start()) { throw 'START_FAILED' }
        $response = $proc.StandardOutput.ReadToEndAsync()
        $diagnostics = $proc.StandardError.ReadToEndAsync()
        $proc.StandardInput.WriteLine($request)
        $proc.StandardInput.Close()
        if (!$proc.WaitForExit(15000)) {
            # Best-effort descendant cleanup. A root exit cannot prove that
            # detached children or effects are gone. Never retry the operation.
            try { $proc.Kill($true) } catch { }
            [void]$proc.WaitForExit(3000)
            throw 'TIMEOUT_OUTCOME_UNKNOWN'
        }
        if ($proc.ExitCode -ne 0 -or !$response.Wait(2000) -or !$diagnostics.Wait(2000)) {
            throw 'COMPONENT_FAILED'
        }
        Read-TraceScalpelReply -ResponseText $response.Result -RequestId $id -Release $Release -Fixture:$Fixture
    } finally { $proc.Dispose(); $handle.Dispose() }
}

function Read-TraceScalpelReply {
    param([string]$ResponseText, [string]$RequestId, [string]$Release, [switch]$Fixture)
    $msg = $ResponseText | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($msg -isnot [Collections.IDictionary] -or $msg.id -isnot [string] -or
        $msg.id -cne $RequestId -or $msg.jsonrpc -isnot [string] -or $msg.jsonrpc -cne '2.0' -or
        $msg.Contains('error') -or !$msg.Contains('result')) { throw 'INVALID_RPC_REPLY' }
    $r = $msg.result
    if ($Fixture) {
        if ($r.schema_version -cne 'camera-fixture.v1' -or !$r.capture_id -or
            $r.events -isnot [array] -or $r.events.Count -ne 5) {
            throw 'FIXTURE_FAILED'
        }
        return $r.events.Count
    }
    if ($r.methods -isnot [array] -or $r.api_contract -cne 'tracescalpel.agent-api.v1' -or $r.version -cne $Release -or
        $r.runtime.os -cne 'windows' -or $r.runtime.arch -cne 'x86_64' -or
        $r.runtime.token_elevated -isnot [bool] -or $r.runtime.token_elevated -or
        'camera.run_fixture' -cnotin $r.methods -or 'camera.capabilities' -cnotin $r.methods) {
        throw 'INCOMPATIBLE_COMPONENT'
    }
    return $r.api_contract
}
