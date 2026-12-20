# Shared helpers for the other scripts.
$ErrorActionPreference = "Stop"

# Windows PowerShell does not stop on a failing .exe (kubectl, kind, docker).
# Invoke-Step runs a command and throws if its exit code is not 0.
function Invoke-Step {
    param([string]$Title, [scriptblock]$Command)
    Write-Host "==> $Title" -ForegroundColor Cyan
    # Tools like kind print progress on stderr; don't treat that as an error, use the exit code.
    $ErrorActionPreference = "Continue"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Step failed (exit $LASTEXITCODE): $Title" }
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ClusterName = "llm-canary"
$Image = "llm-canary:dev"
