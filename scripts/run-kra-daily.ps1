# Installed under LOCALAPPDATA\Keiba; starts prerequisites and records native output/exit codes.
param(
    [string]$Distribution = 'Ubuntu',
    [Parameter(Mandatory=$true)][string]$ProjectPath,
    [string]$RunnerPath = '.runtime/kra/operations/kra_operate.py',
    [int]$MaxCalls = 25,
    [int]$DailyCap = 500,
    [ValidateSet('daily','backfill')][string]$Mode = 'daily',
    [string]$DateFrom,
    [string]$DateTo,
    [string]$DisableTaskOnComplete,
    [switch]$RetryFailed,
    [switch]$PrepareOnly
)
$ErrorActionPreference = 'Stop'
if ($Distribution -notmatch '^[A-Za-z0-9_.-]+$' -or $ProjectPath -notmatch '^/[A-Za-z0-9_./-]+$' -or $RunnerPath -notmatch '^[A-Za-z0-9_./-]+$') {
    throw 'WSL distribution and paths must use supported ASCII names without spaces.'
}
if ($MaxCalls -lt 1 -or $MaxCalls -gt 1000 -or $DailyCap -lt 1 -or $DailyCap -gt 1000) { throw 'Invalid call cap.' }
if ($Mode -eq 'backfill' -and ($DateFrom -notmatch '^\d{4}-\d{2}-\d{2}$' -or $DateTo -notmatch '^\d{4}-\d{2}-\d{2}$')) { throw 'Backfill dates must use YYYY-MM-DD.' }
if ($DisableTaskOnComplete -and $DisableTaskOnComplete -notmatch '^KEIBA-KRA-Backfill-\d{8}-\d{8}$') { throw 'Unexpected completion task name.' }
. (Join-Path $PSScriptRoot 'kra-retry.ps1')
$folder = Join-Path $env:LOCALAPPDATA 'Keiba\logs'
[void][IO.Directory]::CreateDirectory($folder)
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$logPath = Join-Path $folder ($stamp + '.log')
$jsonPath = Join-Path $folder ($stamp + '.json')
$utf8 = New-Object Text.UTF8Encoding($false)
$record = [ordered]@{ StartedAt=(Get-Date).ToString('o'); Mode=$Mode; PrepareOnly=[bool]$PrepareOnly; Status='starting'; Phase='docker'; ExitCode=$null; LogFile=$logPath; Attempt=0; MaxRetries=2; RetryDelaySeconds=300; RetryHistory=@() }

function Save-Record {
    $json = $record | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($jsonPath, $json, $utf8)
    [IO.File]::WriteAllText((Join-Path $folder 'latest.json'), $json, $utf8)
}
function Decode-Output([byte[]]$data) {
    if (-not $data -or $data.Length -eq 0) { return '' }
    $nulls = @($data | Where-Object { $_ -eq 0 }).Count
    if ($nulls -gt $data.Length / 8) { return [Text.Encoding]::Unicode.GetString($data).TrimStart([char]0xFEFF) }
    return [Text.Encoding]::UTF8.GetString($data).TrimStart([char]0xFEFF)
}
function Invoke-Native([string]$file, [string]$argumentText, [int]$timeoutSeconds=120) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $file
    $start.Arguments = $argumentText
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $start
    [void]$process.Start()
    $out = New-Object IO.MemoryStream
    $err = New-Object IO.MemoryStream
    $outTask = $process.StandardOutput.BaseStream.CopyToAsync($out)
    $errTask = $process.StandardError.BaseStream.CopyToAsync($err)
    if (-not $process.WaitForExit($timeoutSeconds * 1000)) {
        $process.Kill()
        $process.WaitForExit()
        throw 'Native process timed out; inspect the last phase.'
    }
    $outTask.Wait(); $errTask.Wait()
    $stdout = Decode-Output $out.ToArray()
    $stderr = Decode-Output $err.ToArray()
    $safe = ($stdout + $stderr) -replace '(?i)((?:servicekey|password|token|jwt_secret)\s*[=:]\s*)[^\s&]+', '$1[REDACTED]'
    [IO.File]::AppendAllText($logPath, ('['+(Get-Date).ToString('o')+'] '+$record.Phase+"`r`n"+$safe+"`r`n"), $utf8)
    $code = $process.ExitCode
    $process.Dispose(); $out.Dispose(); $err.Dispose()
    return [pscustomobject]@{ExitCode=$code;Stdout=$stdout;Stderr=$stderr}
}

Save-Record
try {
    $docker = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'
    if (-not (Test-Path -LiteralPath $docker)) { $docker = (Get-Command docker.exe).Source }
    $probe = Invoke-Native $docker 'info --format {{.ServerVersion}}' 15
    if ($probe.ExitCode -ne 0) {
        $desktop = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'
        if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath $desktop -WindowStyle Hidden
        }
        $ready = $false
        for ($attempt=0; $attempt -lt 60; $attempt++) {
            Start-Sleep -Seconds 2
            $probe = Invoke-Native $docker 'info --format {{.ServerVersion}}' 15
            if ($probe.ExitCode -eq 0) { $ready=$true; break }
        }
        if (-not $ready) { throw 'Docker Desktop did not become ready.' }
    }
    $record.Phase='database'; Save-Record
    $database = Invoke-Native $docker 'start keiba-db-1'
    if ($database.ExitCode -ne 0) { throw 'The existing keiba-db-1 container could not start.' }
    $healthy = $false
    for ($attempt=0; $attempt -lt 60; $attempt++) {
        $probe = Invoke-Native $docker 'inspect --format {{.State.Health.Status}} keiba-db-1'
        if ($probe.ExitCode -eq 0 -and $probe.Stdout.Trim() -eq 'healthy') { $healthy=$true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $healthy) { throw 'The existing database did not become healthy.' }
    $record.Phase='collection'; Save-Record
    # WSL 2.6.3 fails to find a quoted distribution in native/scheduler invocation.
    # The validated ASCII arguments below do not need quotes.
    $wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
    $argumentText = "--distribution $Distribution --cd $ProjectPath --exec python3 -B $RunnerPath --project-root $ProjectPath --daily-cap $DailyCap $Mode --max-calls $MaxCalls"
    if ($Mode -eq 'backfill') { $argumentText += " --from $DateFrom --to $DateTo" }
    if ($RetryFailed) { $argumentText += ' --retry-failed' }
    if ($PrepareOnly) { $argumentText += ' --prepare-only' }
    $collection = Invoke-KraCollectionAttempts -MaxRetries 2 -RetryDelaySeconds 300 -Run {
        param($attempt)
        $record.Attempt=$attempt
        $record.Status='running'
        $record.Phase='collection'
        $record.Remove('NextRetryAt')
        Save-Record
        Invoke-Native $wsl $argumentText 6900
    } -OnRetry {
        param($attempt, $summary)
        $record.Phase='retry_wait'
        $record.Status='retry_wait'
        $record.NextRetryAt=(Get-Date).AddSeconds(300).ToString('o')
        $record.RetryHistory += [pscustomobject]@{ Attempt=$attempt; ObservedAt=(Get-Date).ToString('o'); RequestFailure=$summary.requestFailure; NextRetryAt=$record.NextRetryAt }
        Save-Record
    }
    $record.ExitCode = $collection.ExitCode
    if ($collection.ExitCode -ne 0) { throw 'WSL collection failed; inspect the captured log.' }
    $lastLine = @($collection.Stdout -split "`r?`n" | Where-Object { $_.Trim() })[-1]
    $summary = $lastLine | ConvertFrom-Json
    $record.CollectionStatus = $summary.status
    if ($Mode -eq 'backfill' -and $summary.status -in @('complete','collected_with_holds') -and $DisableTaskOnComplete) {
        Disable-ScheduledTask -TaskName $DisableTaskOnComplete | Out-Null
        $record.CompletedTaskDisabled = $DisableTaskOnComplete
        $record.PendingReview = $summary.heldTasks
    }
    $record.Status='process_succeeded'
} catch {
    if ($null -eq $record.ExitCode) { $record.ExitCode=1 }
    $record.Status='failed'
    $record.Error=$_.Exception.Message
    [IO.File]::AppendAllText($logPath, $record.Error+"`r`n", $utf8)
} finally {
    $record.FinishedAt=(Get-Date).ToString('o')
    Save-Record
}
exit $record.ExitCode
