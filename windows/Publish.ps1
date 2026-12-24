#requires -Version 7.4
# Offline publisher. The caller owns the signing key and verifies the input tree.
function New-WindowsOffer {
    param([string]$Root,[Security.Cryptography.RSA]$Signer,[System.Collections.IDictionary]$Policy,
          [long]$Revision,[version]$Version,[bool]$Desktop,[int]$Timeout,[string]$PackageSha256,
          [long]$Issued=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
    $files=[ordered]@{}
    $manifest=[ordered]@{}
    foreach ($name in 'Invoke-InDesktop.ps1','Read-DesktopExit.ps1','Test-Session.ps1',
        'baseline/WindowsBaseline.psm1','baseline/Read-FleetSecurity.ps1','baseline/events.xml',
        'fixed_job/adapter.py','fixed_job/desktop_cli.py','fixed_job/fixed.py','fixed_job/job_tree.py') {
        $utf8=[Text.UTF8Encoding]::new($false,$true)
        $member=$utf8.GetBytes($utf8.GetString([IO.File]::ReadAllBytes((Join-Path $Root $name))).Replace(
            [Environment]::NewLine,([char]10).ToString()).Replace(([char]13).ToString()+[char]10,([char]10).ToString()))
        $files[$name]=[Convert]::ToBase64String($member)
        $manifest[$name]=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($member)).ToLowerInvariant()
    }
    $text=[Text.Encoding]::UTF8
    $digest=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData(
        $text.GetBytes(($manifest|ConvertTo-Json -Compress)))).ToLowerInvariant()
    if (!$Signer) { return $digest }
    if ($PackageSha256 -cne $digest -or $Signer.KeySize -lt 3072 -or
        [Convert]::ToBase64String($Signer.ExportSubjectPublicKeyInfo()) -cne $Policy.key) {
        throw 'UNAPPROVED_RELEASE'
    }
    $body=[ordered]@{schema='windows-feed/v1';node=$Policy.node;device=$Policy.device;channel=$Policy.channel
        revision=$Revision;version=$Version.ToString();issued=$Issued;expires=$Issued+86400
        config=[ordered]@{desktop=$Desktop;timeout=$Timeout;tailscaleAutoUpdate=$true};files=$files}
    $raw=$text.GetBytes(($body|ConvertTo-Json -Depth 5 -Compress))
    $proof=$Signer.SignData($raw,[Security.Cryptography.HashAlgorithmName]::SHA256,
        [Security.Cryptography.RSASignaturePadding]::Pss)
    [ordered]@{body=[Convert]::ToBase64String($raw);signature=[Convert]::ToBase64String($proof)} | ConvertTo-Json -Compress
}
