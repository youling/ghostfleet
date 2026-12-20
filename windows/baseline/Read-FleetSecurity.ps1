# Local triage only. A channel with no matching records is never proof of safety.
[CmdletBinding()]
param([ValidateRange(1,1440)][int]$Minutes=60, [ValidateRange(1,5000)][int]$Limit=500)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$since = [DateTime]::UtcNow.AddMinutes(-$Minutes)
$groups = @(
    @{ LogName='Security'; ProviderName='Microsoft-Windows-Security-Auditing'; Id=4624,4625,4648,4672,4719,4720,4732,4697 },
    @{ LogName='Security'; ProviderName='Microsoft-Windows-Eventlog'; Id=1100,1102 },
    @{ LogName='System'; ProviderName='Microsoft-Windows-Eventlog'; Id=104 },
    @{ LogName='OpenSSH/Operational' }
)
$reports = foreach ($filter in $groups) {
    $filter.StartTime = $since
    $counts = @{}
    $signals = @()
    $state = 'UNKNOWN'
    try {
        $log = Get-WinEvent -ListLog $filter.LogName -ErrorAction Stop
        if ($log.IsEnabled -eq $false) { $state='DISABLED' }
        elseif ($log.IsEnabled -eq $true) {
            $events = @(Get-WinEvent -FilterHashtable $filter -MaxEvents ($Limit+1) -ErrorAction Stop)
            $state = if ($events.Count -gt $Limit) { 'TRUNCATED' } elseif ($events.Count) { 'OBSERVED' } else { 'NO_MATCH' }
            foreach ($event in ($events | Select-Object -First $Limit)) {
                $id = [int]$event.Id
                if ($filter.LogName -eq 'OpenSSH/Operational') {
                    # Event ID alone cannot distinguish login results. Interpret standard
                    # sshd event payloads locally, never serialize the source record.
                    $key = 'SSH_OTHER'
                    try {
                        $data = ([xml]$event.ToXml()).SelectNodes("//*[local-name()='Data' and @Name='payload']")
                        if ($data.Count -eq 1) {
                            $payload = $data[0].InnerText
                            if ($payload -cmatch '^(sshd: )?Accepted (publickey|password|keyboard-interactive) for ') { $key='SSH_ACCEPTED' }
                            elseif ($payload -cmatch '^(sshd: )?Failed (publickey|password|keyboard-interactive) for ') { $key='SSH_FAILED' }
                        }
                    } catch { $key='SSH_OTHER' }
                } else {
                    $key = [string]$id
                    if ($id -in 104,1102) { $signals += 'LOG_CLEARED' }
                    if ($id -eq 1100) { $signals += 'LOG_SERVICE_STOP' }
                    if ($id -eq 4719) { $signals += 'AUDIT_POLICY_CHANGE' }
                    if ($id -in 4720,4732,4697) { $signals += 'ACCOUNT_GROUP_OR_SERVICE_CHANGE' }
                }
                $counts[$key] = 1 + [int]$counts[$key]
            }
            if ($counts['4625'] -ge 5 -or $counts['SSH_FAILED'] -ge 5) { $signals += 'REPEATED_FAILURES' }
        }
    } catch {
        if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound,*') { $state='NO_MATCH' }
        else { $state='UNKNOWN' }
    }
    [pscustomobject]@{
        channel=$filter.LogName; provider=$filter['ProviderName']; state=$state
        counts=$counts; review=@($signals | Sort-Object -Unique)
    }
}
[pscustomobject]@{
    since_utc=$since.ToString('o'); limit_per_query=$Limit; scope='LOCAL_ONLY'
    streams=$reports; external_receipt='UNVERIFIED'
} | ConvertTo-Json -Depth 6
