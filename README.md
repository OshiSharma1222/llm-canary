# llm-canary: eval-gated canary releases for LLM apps

[![ci](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml)

Ship prompt and model changes like production releases. A new prompt goes to ~20% of
traffic first; every answer is graded live; **Argo Rollouts promotes it or rolls it back
automatically based on answer quality**, not just HTTP errors.

```mermaid
flowchart LR
  PR[Pull request] --> CI[GitHub Actions<br/>tests + offline evals]
  CI -->|pass rate >= 90%| IMG[Build image]
  CI -->|below 90%| BLOCK[PR blocked]
  IMG --> AR[Argo Rollouts]
  AR --> C[Canary pods 20% -> 60% -> 100%]
  AR --> S[Stable pods]
  C -->|graded answers as metrics| P[Prometheus]
  S --> P
  P -->|eval pass rate, errors, p95, cost| AR
  AR -->|quality < 85% or cost > 1.5x| RB[Abort + roll back]
```

## Why

An LLM can return `200 OK` with a confident, wrong answer. Classic canaries watch error
rates and latency, so they miss it. This project adds **AI quality as a release metric**:

| Gate | When | What it catches |
|---|---|---|
| Offline evals (`evals/`) | every PR, in CI | regressions on a known test set |
| Online evals (`app/online_eval.py`) | every live answer | failures your test set doesn't cover |
| Argo Rollouts analysis (`k8s/app/analysis-templates.yaml`) | during the canary | pass rate < 85%, errors > 5%, p95 > 2s, cost per answer > 1.5x stable, too little evidence |

## The demo scenarios

| Prompt | Offline CI | Canary |
|---|---|---|
| `v2` (friendlier tone) | pass | promoted to 100% |
| `v3-risky` (makes up billing answers) | **pass**: the dataset has no billing questions | **rolled back automatically** |
| `v4-broken` | **blocked** | never deployed |
| `v5-expensive` (same quality, ~3x cost per answer) | pass | **rolled back by the cost gate** |

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
python -m evals.run_offline --prompt prompts/v3-risky.yaml   # passes offline...

.\scripts\setup-cluster.ps1          # kind + Argo Rollouts + Prometheus
.\scripts\deploy.ps1                 # build, load, deploy v1
.\scripts\release.ps1 -Prompt v2       # canary -> promoted
.\scripts\release.ps1 -Prompt v3-risky # ...but the canary catches it and rolls back
kubectl argo rollouts get rollout support-bot -n llm-canary --watch
```

Local dashboard lab without Kubernetes: `docker compose up --build`, then open Grafana at
<http://localhost:3000>.

**New to any of this? Start with the step-by-step guide: [docs/LEARN.md](docs/LEARN.md).**

## Stack

Python 3.12 · FastAPI · Prometheus client · Docker · Kubernetes (kind) · Argo Rollouts ·
Prometheus · Grafana · GitHub Actions · any OpenAI-compatible LLM (Ollama, OpenAI, vLLM) or
the built-in deterministic mock.
