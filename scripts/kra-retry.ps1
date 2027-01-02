# Pure retry policy. Every invocation reruns the quota-accounted Python runner.
function Invoke-KraCollectionAttempts {
    param(
        [Parameter(Mandatory=$true)][scriptblock]$Run,
        [scriptblock]$OnRetry = { param($attempt, $summary) },
        [ValidateRange(0,2)][int]$MaxRetries = 2,
        [ValidateRange(0,3600)][int]$RetryDelaySeconds = 300
    )
    for ($attempt=1; $attempt -le $MaxRetries+1; $attempt++) {
        $result = & $Run $attempt
        $result | Add-Member -NotePropertyName AttemptCount -NotePropertyValue $attempt -Force
        if ($result.ExitCode -eq 0) { return $result }
        $summary = $null
        $lines = @($result.Stdout -split "`r?`n" | Where-Object { $_.Trim() })
        if ($lines.Count) {
            try { $summary = $lines[-1] | ConvertFrom-Json -ErrorAction Stop } catch { }
        }
        $failure = $summary.requestFailure
        $transient = ($summary.status -eq 'failed' -and
            ($failure.kind -in @('timeout','connection') -or
             ($failure.kind -eq 'http' -and $failure.httpStatus -in @(502,503,504))))
        if (-not $transient -or $attempt -gt $MaxRetries) { return $result }
        & $OnRetry $attempt $summary
        Start-Sleep -Seconds $RetryDelaySeconds
    }
}
