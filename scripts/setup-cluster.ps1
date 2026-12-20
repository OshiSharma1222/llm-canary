# Creates the local Kubernetes cluster and installs the platform pieces:
# Argo Rollouts (canary controller) and Prometheus (metrics).
#   .\scripts\setup-cluster.ps1
. "$PSScriptRoot\common.ps1"
Set-Location $RepoRoot

$ErrorActionPreference = "Continue"
$existing = kind get clusters 2>$null   # prints "No kind clusters found." on stderr when empty
$ErrorActionPreference = "Stop"
if ($existing -contains $ClusterName) {
    Write-Host "Cluster '$ClusterName' already exists, skipping create." -ForegroundColor Yellow
} else {
    Invoke-Step "Create kind cluster" { kind create cluster --config k8s/kind-config.yaml }
}

Invoke-Step "Create argo-rollouts namespace" {
    kubectl create namespace argo-rollouts --dry-run=client -o yaml | kubectl apply -f -
}
# --server-side: Argo's CRDs are larger than the 256 KB "last-applied-configuration"
# annotation that normal (client-side) apply writes, so the API server rejects them.
# With server-side apply the API server tracks field ownership itself, no annotation needed.
Invoke-Step "Install Argo Rollouts controller" {
    kubectl apply --server-side --force-conflicts -n argo-rollouts -f https://github.com/argoproj/argo-rollouts/releases/latest/download/install.yaml
}
Invoke-Step "Install Prometheus" { kubectl apply -f k8s/monitoring/prometheus.yaml }

Invoke-Step "Wait for Argo Rollouts" { kubectl -n argo-rollouts rollout status deployment/argo-rollouts --timeout=180s }
Invoke-Step "Wait for Prometheus" { kubectl -n monitoring rollout status deployment/prometheus --timeout=180s }

Write-Host "`nCluster ready. Next: .\scripts\deploy.ps1" -ForegroundColor Green
