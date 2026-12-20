# Deletes the whole local cluster (everything inside it is gone; your code is untouched).
#   .\scripts\teardown.ps1
. "$PSScriptRoot\common.ps1"
Invoke-Step "Delete kind cluster" { kind delete cluster --name $ClusterName }
