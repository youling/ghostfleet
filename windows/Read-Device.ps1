#requires -Version 7.4
# Run locally on the intended Windows device. Does not install or modify state.
$ErrorActionPreference='Stop'
if (!$IsWindows -or ![Environment]::Is64BitProcess -or
    [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') { throw 'WINDOWS_X64_REQUIRED' }
$pf=[Environment]::GetFolderPath('ProgramFiles')
$cli=Join-Path $pf 'Tailscale\tailscale.exe'
$raw=& $cli status --json 2>$null
if ($LASTEXITCODE -ne 0) { throw 'OVERLAY_UNAVAILABLE' }
$state=($raw -join ' ') | ConvertFrom-Json
if ($state.BackendState -cne 'Running' -or $state.Self.Online -isnot [bool] -or !$state.Self.Online -or
    $state.Self.Expired -or $state.Self.ID -isnot [string] -or $state.Self.ID -cnotmatch '\A[a-zA-Z0-9_-]{1,128}\z') {
    throw 'IDENTITY_UNCONFIRMED'
}
$exe=Join-Path $pf 'PowerShell\7\pwsh.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf) -or
    [version](Get-Item -LiteralPath $exe).VersionInfo.FileVersionRaw -lt [version]'7.4') { throw 'MACHINE_PWSH_REQUIRED' }
$digest=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData(
    [Text.Encoding]::UTF8.GetBytes($state.Self.ID))).ToLowerInvariant()
[ordered]@{schema='windows-device/v1';device=$digest;observed=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    build=[Environment]::OSVersion.Version.Build;engine=$PSVersionTable.PSVersion.ToString()} | ConvertTo-Json -Compress
