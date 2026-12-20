# Watch a canary release with plain kubectl (no Argo plugin needed).
#   .\scripts\watch.ps1                       # print status every 10s until Healthy or Degraded
#   .\scripts\watch.ps1 -IntervalSeconds 5 -TimeoutMinutes 15
#
# Each line shows: rollout phase, current step, pods per version, and the latest analysis.
param([int]$IntervalSeconds = 10, [int]$TimeoutMinutes = 12)
. "$PSScriptRoot\common.ps1"
$ErrorActionPreference = "Continue"
$ns = "llm-canary"
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
$started = $false

while ((Get-Date) -lt $deadline) {
    $ro = kubectl get rollout support-bot -n $ns -o json | ConvertFrom-Json
    $phase = $ro.status.phase
    $step = "$($ro.status.currentStepIndex)/$($ro.spec.strategy.canary.steps.Count)"
    $stable = $ro.status.stableRS

    # pods per template hash, e.g. "7d86fb4674(stable)x4 5c9b8d7f6x1"
    $pods = kubectl get pods -n $ns -l app=support-bot -o json | ConvertFrom-Json
    $groups = $pods.items | Where-Object { -not $_.metadata.deletionTimestamp } |
        Group-Object { $_.metadata.labels.'rollouts-pod-template-hash' } |
        ForEach-Object { $tag = if ($_.Name -eq $stable) { "(stable)" } else { "(canary)" }; "$($_.Name)$tag x$($_.Count)" }

    $runs = kubectl get analysisrun -n $ns -o json | ConvertFrom-Json
    $latest = $runs.items | Sort-Object { $_.metadata.creationTimestamp } | Select-Object -Last 1
    $analysis = if ($latest) {
        # @(...) | Where-Object: in Windows PowerShell, piping $null runs the loop once; skip that.
        $vals = (@($latest.status.metricResults) | Where-Object { $_ } | ForEach-Object {
            $last = $_.measurements | Select-Object -Last 1
            $v = if ($last.value) { $last.value } else { "-" }
            "$($_.name)=$v"
        }) -join " "
        if (-not $vals) { $vals = "(waiting for first measurement)" }
        "$($latest.status.phase) $vals"
    } else { "none" }

    Write-Host ("{0:HH:mm:ss}  {1,-12} step {2,-4} pods: {3}  | analysis: {4}" -f (Get-Date), $phase, $step, ($groups -join ", "), $analysis)
    if ($ro.status.message) { Write-Host "          message: $($ro.status.message)" -ForegroundColor DarkGray }

    if ($phase -eq "Progressing" -or $phase -eq "Paused") { $started = $true }
    if ($phase -eq "Degraded") { Write-Host "Rollout aborted: traffic is back on the stable version." -ForegroundColor Red; break }
    if ($started -and $phase -eq "Healthy") { Write-Host "Rollout promoted to 100%." -ForegroundColor Green; break }
    Start-Sleep $IntervalSeconds
}
