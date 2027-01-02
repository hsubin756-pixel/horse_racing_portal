# Run in Windows PowerShell. Starts WSL under the current Windows account.
param(
  [string]$Distribution = "Ubuntu",
  [string]$ProjectPath,
  [string]$At = "20:00",
  [int]$MaxCalls = 25,
  [int]$DailyCap = 500,
  [switch]$Replace,
  [switch]$Remove
)
$ErrorActionPreference = "Stop"
$TaskName = "KEIBA-KRA-Daily"
if ($Remove) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false; exit }
if ($ProjectPath -notmatch '^/[a-zA-Z0-9_./-]+$' -or $Distribution -notmatch '^[a-zA-Z0-9_.-]+$') { throw "Use an ASCII WSL distribution/path without spaces." }
if ($MaxCalls -lt 1 -or $MaxCalls -gt 1000) { throw "MaxCalls must be 1..1000." }
if ($DailyCap -lt 1 -or $DailyCap -gt 1000) { throw "DailyCap must be 1..1000." }
$Time = [datetime]::ParseExact($At, "HH:mm", [System.Globalization.CultureInfo]::InvariantCulture)
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing -and -not $Replace) { throw "Task exists. Use -Replace after reviewing the existing task." }
$install = Join-Path $env:LOCALAPPDATA 'Keiba'
[void][IO.Directory]::CreateDirectory($install)
if ($existing) {
  Export-ScheduledTask -TaskName $TaskName | Set-Content -LiteralPath (Join-Path $install ('task-before-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.xml')) -Encoding UTF8
}
$launcher = Join-Path $install 'run-kra-daily.ps1'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'run-kra-daily.ps1') -Destination $launcher -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'kra-retry.ps1') -Destination (Join-Path $install 'kra-retry.ps1') -Force
# No quotes around validated WSL distribution/root arguments: WSL 2.6.3 otherwise sees a literal quoted name.
& "$env:SystemRoot\System32\wsl.exe" --distribution $Distribution --cd $ProjectPath --exec mkdir -p .runtime/kra/operations
if ($LASTEXITCODE -ne 0) { throw 'WSL runtime directory setup failed.' }
& "$env:SystemRoot\System32\wsl.exe" --distribution $Distribution --cd $ProjectPath --exec cp -- scripts/kra_operate.py .runtime/kra/operations/kra_operate.py
if ($LASTEXITCODE -ne 0) { throw 'WSL operations runner copy failed.' }
& "$env:SystemRoot\System32\wsl.exe" --distribution $Distribution --cd $ProjectPath --exec chmod 700 .runtime/kra/operations .runtime/kra/operations/kra_operate.py
if ($LASTEXITCODE -ne 0) { throw 'WSL runtime permissions setup failed.' }
$Arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`" -Distribution $Distribution -ProjectPath $ProjectPath -MaxCalls $MaxCalls -DailyCap $DailyCap -RetryFailed"
$Action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$Principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description "KRA incremental sync with Docker/DB readiness, durable call cap and captured exit logs. No model promotion." -Force:$Replace
Write-Output "Installed: $TaskName at $At (Windows local time). Logs: $install\logs; Linux status: .runtime/kra/operations"
