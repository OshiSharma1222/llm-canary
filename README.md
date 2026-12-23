# llm-canary: eval-gated canary releases for LLM apps

[![ci](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml)

Ship prompt and model changes like production releases. A new prompt goes to ~20% of
traffic first; every answer is graded live; **Argo Rollouts promotes it or rolls it back
automatically based on answer quality**, not just HTTP errors.

![The console after a rollback: v3-risky was rolled back because only 70% of its answers passed the checks](docs/images/console-rollback.jpg)

**See it in one minute, no cluster needed.** The console replays releases recorded on a real cluster:

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn console.main:app --port 8080     # then open http://localhost:8080
```

## How it works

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

## The console

A small web page (`console/`) that shows what the pipeline is doing in plain language:

- **Release:** one bird per pod (blue is stable, yellow is the canary), the four gates with
  their limits, pass rate over time, and the actual answers the canary got wrong.
- **Playground:** ask every prompt version the same question and see which answers fail and why.
- **Recordings:** replay a real rollback or promotion without a cluster.

![The playground: the same refund question answered by each prompt version, with v3-risky failing](docs/images/console-playground.jpg)

It is read-only by design: its Kubernetes role can only `get` and `list`, and releases still
go through git. Gate limits are read from the live analysis run, so the page can't disagree with Argo.

## Results

Measured on a local kind cluster (5 replicas, load generator at 5 req/s, mock LLM):

| Release (from stable) | Eval pass rate | Errors | p95 latency | Cost vs stable | Outcome |
|---|---|---|---|---|---|
| `v2` (from v1) | 100% | 0% | 0.24 s | ~1.1x | **Promoted** 20% -> 60% -> 100% in ~5.5 min, 253 graded answers at the final gate |
| `v3-risky` (from v2) | **69%, then 65%** | 0% | 0.24 s | ~0.8x | **Rolled back** ~90 s after the canary started |
| `v5-expensive` (from v2) | 100% | 0% | 0.24 s | **3.06x, then 3.00x** | **Rolled back** ~90 s after the canary started |
| `v1` (from v2) | 100% | 0% | 0.24 s | 0.75x to 0.93x | **Promoted**, 307 graded answers at the final gate |

Offline in CI: `v1`, `v2`, `v3-risky` and `v5-expensive` pass at 100%; `v4-broken` scores 64% and is blocked.

Both rollbacks happened while error rate and latency looked perfect, so a classic
canary that only watches HTTP errors would have promoted both bad releases.

### With a real model (`llama3.2:3b` via Ollama, CPU only)

| Prompt | Offline dataset | Production-like traffic | Cost per answer vs v1 | Gate result |
|---|---|---|---|---|
| v1 | 100% | 90% | 1.0x | passes |
| v2 | 93% | 90% | 1.0x | passes |
| v3-risky | 21% | 25% | 1.9x | blocked in CI |
| v4-broken | 43% | 50% | 1.4x | blocked in CI |
| v5-expensive | 93% | 80% | 2.8x | cost gate |

Switching from the mock to a real model took v1 from **71% to 100%** offline, and the
evals found four real problems along the way: two over-literal graders, a model that sent
off-topic questions to outside websites, and a **retrieval bug the mock had hidden**
(fixed with IDF weighting). The LLM judge scored 3/7 on a calibration set until its prompt
was fixed (6/7). Full case study: [docs/LEARN.md, Lesson 12](docs/LEARN.md#lesson-12---use-a-real-llm-free-local-with-ollama).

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
.\scripts\console.ps1                # watch it all at http://localhost:8080
```

Local lab without Kubernetes: `docker compose up --build`, then open the console at
<http://localhost:8080> or Grafana at <http://localhost:3000>.

**New to any of this? Start with the step-by-step guide: [docs/LEARN.md](docs/LEARN.md).**

## Stack

Python 3.12 · FastAPI · Prometheus client · Docker · Kubernetes (kind) · Argo Rollouts ·
Prometheus · Grafana · GitHub Actions · plain HTML/CSS/JS console (no build step) · any OpenAI-compatible LLM (Ollama, OpenAI, vLLM) or
the built-in deterministic mock.
