# No network admission or shell capability is granted by this module.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Resolve-FleetWindowsPeer {
    param([Parameter(Mandatory)]$Policy, [Parameter(Mandatory)]$Status)
    # Identifiers are supplied by the authenticated owner, never discovered by name.
    if (($Policy.PSObject.Properties.Name | Sort-Object) -join ',' -cne 'controller_id,controller_name,controller_tag,self_id') {
        throw 'OVERLAY_POLICY_FIELDS'
    }
    foreach ($id in @($Policy.self_id, $Policy.controller_id)) {
        if ($id -isnot [string] -or $id -cnotmatch '\A[A-Za-z0-9_-]{1,128}\z') { throw 'OVERLAY_DEVICE_ID' }
    }
    if ($Policy.self_id -ceq $Policy.controller_id -or
        $Policy.controller_tag -isnot [string] -or $Policy.controller_tag -cnotmatch '\Atag:[a-z][a-z0-9-]{0,62}\z' -or
        $Policy.controller_name -isnot [string] -or $Policy.controller_name.Length -gt 253 -or
        $Policy.controller_name -cnotmatch '\A[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*){2,}\z') {
        throw 'OVERLAY_BINDING_INVALID'
    }
    if ($Status.BackendState -cne 'Running' -or $Status.Self.Online -isnot [bool] -or
        ($Status.Self.PSObject.Properties['Expired'] -and $Status.Self.Expired) -or
        !$Status.Self.Online -or $Status.Self.ID -cne $Policy.self_id) { throw 'OVERLAY_SELF_MISMATCH' }
    $peers = @($Status.Peer.PSObject.Properties | ForEach-Object { $_.Value })
    $matched = @($peers | Where-Object {
        $_.ID -ceq $Policy.controller_id -or ([string]$_.DNSName).TrimEnd('.') -ieq $Policy.controller_name
    })
    if ($matched.Count -ne 1) { throw 'OVERLAY_CONTROLLER_AMBIGUOUS' }
    $peer = $matched[0]
    if ($peer.ID -cne $Policy.controller_id -or ([string]$peer.DNSName).TrimEnd('.') -ine $Policy.controller_name -or
        !$peer.PSObject.Properties['Tags'] -or $peer.Tags -cnotcontains $Policy.controller_tag -or
        $peer.Online -isnot [bool] -or !$peer.Online -or ($peer.PSObject.Properties['Expired'] -and $peer.Expired)) {
        throw 'OVERLAY_CONTROLLER_MISMATCH'
    }
    # Only a unique current IPv4 address from the verified peer may feed the firewall.
    $v4 = @($peer.TailscaleIPs | Where-Object { $_ -is [string] -and $_ -cmatch '\A100\.\d+\.\d+\.\d+\z' })
    if ($v4.Count -ne 1) { throw 'OVERLAY_IPV4_REQUIRED' }
    $ip = $null
    if (![Net.IPAddress]::TryParse($v4[0], [ref]$ip) -or $ip.ToString() -cne $v4[0] -or
        $ip.GetAddressBytes()[1] -lt 64 -or $ip.GetAddressBytes()[1] -gt 127 -or
        $Status.Self.TailscaleIPs -contains $v4[0] -or
        @($peers | Where-Object { $_.TailscaleIPs -contains $v4[0] }).Count -ne 1) {
        throw 'OVERLAY_ADDRESS_CONFLICT'
    }
    return $v4[0]
}

function Get-FleetWindowsOverlay {
    param([Parameter(Mandatory)]$Policy, [switch]$EnsureAutoUpdate)
    $exe = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Tailscale\tailscale.exe'
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'OVERLAY_INSTALL_REQUIRED' }
    try {
        $raw = & $exe status --json 2>$null
        if ($LASTEXITCODE -ne 0) { throw 'unavailable' }
        $status = ($raw -join ' ') | ConvertFrom-Json -ErrorAction Stop
        $scope = Resolve-FleetWindowsPeer $Policy $status
    } catch { throw 'OVERLAY_IDENTITY_NOT_VERIFIED' }
    # Only consume the preference flags. Never return or write the preferences.
    for ($attempt=0; $attempt -le 1; $attempt++) {
        try {
            $raw = & $exe debug prefs 2>$null
            if ($LASTEXITCODE -ne 0) { throw 'unavailable' }
            $update = (($raw -join ' ') | ConvertFrom-Json -ErrorAction Stop).AutoUpdate
            if ($update.Apply -is [bool] -and $update.Apply -and $update.Check -is [bool] -and $update.Check) { return $scope }
        } catch { throw 'OVERLAY_UPDATE_UNKNOWN' }
        if (!$EnsureAutoUpdate -or $attempt -ne 0) { break }
        & $exe set --auto-update *> $null
        if ($LASTEXITCODE -ne 0) { break }
    }
    throw 'OVERLAY_AUTO_UPDATE_REQUIRED'
}

function Get-FleetAuditChannels {
    foreach ($name in @('Security','OpenSSH/Operational','System')) {
        $state = 'UNKNOWN'
        try {
            $channel = Get-WinEvent -ListLog $name -ErrorAction Stop
            if ($channel.IsEnabled -is [bool]) {
                if (!$channel.IsEnabled) { $state='DISABLED' }
                elseif ($null -ne $channel.RecordCount) {
                    $state = if ($channel.RecordCount -gt 0) { 'NONEMPTY' } else { 'EMPTY' }
                }
            }
        } catch { $state='UNKNOWN' }
        [pscustomobject]@{ channel=$name; state=$state }
    }
}

Export-ModuleMember -Function Resolve-FleetWindowsPeer,Get-FleetWindowsOverlay,Get-FleetAuditChannels
