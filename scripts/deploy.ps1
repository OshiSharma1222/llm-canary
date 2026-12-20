# Builds the image, loads it into the kind cluster, and applies the app manifests.
#   .\scripts\deploy.ps1
. "$PSScriptRoot\common.ps1"
Set-Location $RepoRoot

Invoke-Step "Build image $Image" { docker build -t $Image . }
# kind nodes can't see your local Docker images; this copies the image into the node.
Invoke-Step "Load image into kind" { kind load docker-image $Image --name $ClusterName }
Invoke-Step "Apply app manifests" { kubectl apply -f k8s/app/ }

Write-Host "`nWatch it:  .\scripts\watch.ps1   (or: kubectl argo rollouts get rollout support-bot -n llm-canary --watch)" -ForegroundColor Green
