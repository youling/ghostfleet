# Cross-platform. No network, installed component, or Windows account required.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/Invoke-TraceScalpel.ps1"
foreach ($file in Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1') {
    $errors = $null
    [void][Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$null, [ref]$errors)
    if ($errors.Count) { throw "$file has parser errors: $errors" }
}
$catalog = Get-Content "$PSScriptRoot/tracescalpel.lock.json" -Raw | ConvertFrom-Json -AsHashtable
if (!$catalog.versions.Contains($catalog.preferred)) { throw 'missing preferred pin' }
foreach ($pin in $catalog.versions.Values) {
    if ($pin.source -cnotmatch '^[a-f0-9]{40}$' -or $pin.archive -cnotmatch '^[a-f0-9]{64}$' -or
        $pin.executable -cnotmatch '^[a-f0-9]{64}$') { throw 'bad release pin' }
}
$sample = @{
    jsonrpc='2.0'; id='check'
    result=@{
        api_contract='tracescalpel.agent-api.v1'; version='0.1.1'
        runtime=@{ os='windows'; arch='x86_64'; token_elevated=$false }
        methods=@('camera.capabilities','camera.run_fixture','camera.some_future_method')
    }
} | ConvertTo-Json -Depth 5 -Compress
function Assert-Rejection([string]$Body, [string]$Code) {
    try { $null = Read-TraceScalpelReply $Body 'check' '0.1.1' }
    catch { if ($_.Exception.Message -ne $Code) { throw }; return }
    throw "Did not reject $Code"
}
if ((Read-TraceScalpelReply $sample 'check' '0.1.1') -ne 'tracescalpel.agent-api.v1') { throw 'contract' }
Assert-Rejection ($sample.Replace('check','wrong')) 'INVALID_RPC_REPLY'
Assert-Rejection ($sample.Replace('false','true')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('false','null')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('0.1.1','1.0.0')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('api.v1','api.v2')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('run_fixture','missing')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('windows','linux')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ($sample.Replace('x86_64','arm64')) 'INCOMPATIBLE_COMPONENT'
Assert-Rejection ('[' + $sample + ']') 'INVALID_RPC_REPLY'
'PASS TraceScalpel contract'
