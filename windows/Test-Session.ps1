# A fixed, offline smoke check. No input, screenshots or application access.
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent()
$session = (Get-Process -Id $PID).SessionId
if ($session -lt 1 -or [Security.Principal.WindowsPrincipal]::new($user).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 41 }
[Console]::Out.Write("GF_DESKTOP_LIMITED:$session")
exit 0
