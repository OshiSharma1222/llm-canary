# llm-canary

**Canary releases that check what the LLM actually says.**

[![ci](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OshiSharma1222/llm-canary/actions/workflows/ci.yml)

A wrong answer still returns HTTP 200, so a normal canary never notices it. llm-canary sends a
new prompt to 20% of traffic, grades every answer, and lets Argo Rollouts promote the prompt or
roll it back.

![The console after a rollback: v3-risky was rolled back because its eval pass rate was 70% and the limit is 85%](docs/images/console-rollback.jpg)

In this release, errors (0%), latency (0.24 s) and cost (0.80x) all looked fine. The prompt was
inventing refund policies, and it was rolled back in under two minutes.

[Quick start](#quick-start) · [How it works](#how-it-works) · [Results](#results) · [Documentation](#documentation)

## Quick start

**Watch a recorded release.** Needs only Python 3.12:

```powershell
git clone https://github.com/OshiSharma1222/llm-canary; cd llm-canary
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn console.main:app --port 8080     # then open http://localhost:8080
```

**Run real canary releases.** Needs Docker, [kind](https://kind.sigs.k8s.io) and kubectl:

```powershell
.\scripts\setup-cluster.ps1            # kind + Argo Rollouts + Prometheus
.\scripts\deploy.ps1                   # build, load and deploy v1
.\scripts\console.ps1                  # leave running, open http://localhost:8080
.\scripts\release.ps1 -Prompt v3-risky  # in a second terminal: caught and rolled back
.\scripts\release.ps1 -Prompt v1        # back to the stable version
.\scripts\release.ps1 -Prompt v2        # promoted
```

No Kubernetes? `docker compose up --build` compares two versions side by side.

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

| Gate | When | What it catches |
|---|---|---|
| Offline evals | every pull request | regressions on known questions (limit 90%) |
| Online evals | every live answer | failures the test set doesn't cover |
| Argo analysis | every 30 s during the canary | pass rate under 85%, errors over 5%, p95 over 2 s, cost over 1.5x stable |
| Evidence check | before 100% | canaries with fewer than 50 graded answers |

Four prompts show each path:

| Prompt | In CI | In the cluster |
|---|---|---|
| `v2`: friendlier tone | passes | promoted |
| `v3-risky`: makes up billing answers | **passes**, the test set has no billing questions | **rolled back** on quality |
| `v4-broken`: refuses and improvises | **blocked** | never deployed |
| `v5-expensive`: same quality, about 3x the cost | passes | **rolled back** on cost |

## The console

- **Rollout:** pods, canary steps, every measurement next to its limit, and the answers the canary got wrong.
- **Compare prompts:** one question, answered and graded by every prompt version.
- **Recordings:** real releases you can replay without a cluster.

![Compare prompts: the same refund question answered by each prompt version, with v3-risky failing](docs/images/console-playground.jpg)

It can only read from the cluster. Releases go through the manifest in git.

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

## Documentation

| Read this | To |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | understand the parts, the data flow, the trade-offs and the known limits |
| [Operations](docs/OPERATIONS.md) | set up, release, handle a rollback, troubleshoot |
| [Configuration](docs/CONFIGURATION.md) | look up environment variables, prompt files and gate limits |
| [API and metrics](docs/API.md) | call the services or query Prometheus |
| [Contributing](CONTRIBUTING.md) | add a prompt, a check or a test question |
| [Learning guide](docs/LEARN.md) | learn the whole project from zero, in lessons |

## Project layout

```
app/          support bot: retrieval, model calls, graders, metrics
console/      web console and recorded releases
prompts/      prompt versions, one YAML file each
evals/        offline evals, test questions, judge calibration
loadgen/      simulated customers
k8s/          Rollout, gates, Prometheus, console
monitoring/   Prometheus and Grafana for Docker Compose
scripts/      PowerShell scripts for setup, deploy and release
tests/        unit tests, including a check on these docs
```

Built with Python 3.12, FastAPI, Prometheus, Docker, Kubernetes (kind), Argo Rollouts, Grafana
and GitHub Actions. Works with any OpenAI-compatible model, or the built-in mock.
