# Opens the web console from the kind cluster at http://localhost:8080 (Ctrl+C to stop).
param([int]$Port = 8080)
. "$PSScriptRoot\common.ps1"

Invoke-Step "Wait for the console pod" { kubectl --context "kind-$ClusterName" rollout status deployment/console -n llm-canary --timeout=120s }
Write-Host "`nConsole: http://localhost:$Port" -ForegroundColor Green
kubectl --context "kind-$ClusterName" port-forward -n llm-canary svc/console "${Port}:80"
