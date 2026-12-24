# Only a complete, committed record from a successful wrapper proves an exit.
param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][long]$TaskResult)
$ErrorActionPreference = 'Stop'
if ($TaskResult -ne 0) { throw 'DESKTOP_OUTCOME_UNKNOWN' }
try { $record = [IO.File]::ReadAllText($Path) }
catch { throw 'DESKTOP_OUTCOME_UNKNOWN' }
if ($record -cnotmatch '\Aexit=(0|-?[1-9][0-9]{0,9});done\z') { throw 'DESKTOP_OUTCOME_UNKNOWN' }
$code = 0
if (![int]::TryParse($Matches[1], [ref]$code)) { throw 'DESKTOP_OUTCOME_UNKNOWN' }
$code
