# Releases a prompt version as a canary.
#   .\scripts\release.ps1 -Prompt v2          # safe change, should be promoted
#   .\scripts\release.ps1 -Prompt v3-risky    # should be caught and rolled back
#
# It edits PROMPT_FILE in k8s/app/rollout.yaml and applies it. Editing the file
# (instead of patching the cluster directly) keeps git as the source of truth:
# the same file is what CI evaluates and what Argo CD would sync in a GitOps setup.
param([Parameter(Mandatory = $true)][string]$Prompt)
. "$PSScriptRoot\common.ps1"
Set-Location $RepoRoot

$promptPath = "prompts/$Prompt.yaml"
if (-not (Test-Path $promptPath)) { throw "No such prompt file: $promptPath" }

$manifest = Join-Path $RepoRoot "k8s/app/rollout.yaml"
$text = [System.IO.File]::ReadAllText($manifest)
$pattern = '(?m)(- name: PROMPT_FILE\r?\n\s+value: )\S+'
if ($text -notmatch $pattern) { throw "PROMPT_FILE not found in $manifest" }
$text = [regex]::Replace($text, $pattern, { param($m) $m.Groups[1].Value + $promptPath })
[System.IO.File]::WriteAllText($manifest, $text)   # UTF-8 without BOM
Write-Host "rollout.yaml now deploys $promptPath" -ForegroundColor Cyan

Invoke-Step "Apply rollout" { kubectl apply -f k8s/app/rollout.yaml }
Write-Host "`nWatch it:  .\scripts\watch.ps1   (or: kubectl argo rollouts get rollout support-bot -n llm-canary --watch)" -ForegroundColor Green
