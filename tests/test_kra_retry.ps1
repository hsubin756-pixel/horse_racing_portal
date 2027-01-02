$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../scripts/kra-retry.ps1')

function Reply([int]$code, [string]$kind='', [int]$http=0) {
    $summary=@{status='failed'}
    if($kind){$summary.requestFailure=@{kind=$kind;httpStatus=$http}}
    [pscustomobject]@{ExitCode=$code;Stdout=($summary | ConvertTo-Json -Compress);Stderr=''}
}
function Check([object[]]$responses, [int]$expectedCalls, [int]$expectedCode) {
    $script:queue=New-Object 'System.Collections.Generic.Queue[object]'
    foreach($response in $responses){$script:queue.Enqueue($response)}
    $script:calls=0; $script:retries=0
    $result=Invoke-KraCollectionAttempts -RetryDelaySeconds 0 -Run {
        param($attempt)
        $script:calls++
        if($attempt -ne $script:calls){throw 'Wrong attempt number.'}
        $script:queue.Dequeue()
    } -OnRetry { param($attempt,$summary) $script:retries++ }
    if($script:calls -ne $expectedCalls -or $result.ExitCode -ne $expectedCode -or
       $result.AttemptCount -ne $expectedCalls -or $script:retries -ne $expectedCalls-1){throw 'Retry contract failed.'}
}
Check @((Reply 0)) 1 0
foreach($http in @(502,503,504)){Check @((Reply 1 'http' $http),(Reply 0)) 2 0}
Check @((Reply 1 'timeout'),(Reply 1 'connection'),(Reply 0)) 3 0
Check @((Reply 1 'http' 504),(Reply 1 'http' 504),(Reply 1 'http' 504),(Reply 0)) 3 1
Check @((Reply 1 'http' 403),(Reply 0)) 1 1
Check @((Reply 1),(Reply 0)) 1 1
Check @([pscustomobject]@{ExitCode=1;Stdout='Not structured JSON';Stderr='gateway timeout'},(Reply 0)) 1 1
Write-Output '9 retry scenarios passed; no API, Docker or scheduler calls.'
