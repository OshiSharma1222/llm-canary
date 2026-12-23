# Architecture

How llm-canary is put together, and why. For commands see [OPERATIONS.md](OPERATIONS.md).

## The parts

| Part | Where | Job |
|---|---|---|
| Support bot | [`app/`](../app) | FastAPI service: finds help articles, asks the model, grades its own answer afterwards |
| Prompts | [`prompts/`](../prompts) | One YAML file per version. A release is the same image with a different `PROMPT_FILE` |
| Offline evals | [`evals/`](../evals) | Runs a prompt against known questions. CI blocks the pull request below 90% |
| Rollout | [`k8s/app/rollout.yaml`](../k8s/app/rollout.yaml) | Argo Rollouts canary: 20%, pause 3m, 60%, pause 2m, final check, 100% |
| Gates | [`k8s/app/analysis-templates.yaml`](../k8s/app/analysis-templates.yaml) | PromQL queries with a pass condition |
| Prometheus | [`k8s/monitoring/`](../k8s/monitoring) | Scrapes every bot pod every 10 seconds |
| Load generator | [`loadgen/`](../loadgen) | Simulated customers. A canary can't be judged without traffic |
| Console | [`console/`](../console) | Read-only web page for watching rollouts and comparing prompts |

## One question, from customer to metric

```mermaid
sequenceDiagram
  participant C as Customer
  participant B as Bot pod
  participant M as Model
  participant P as Prometheus
  C->>B: POST /chat
  B->>B: find up to 2 help articles
  B->>M: prompt + articles + question
  M-->>B: answer
  B-->>C: answer, sources, latency
  B->>B: grade the answer (after replying)
  P->>B: scrape /metrics
```

Grading runs after the reply is sent, so it adds no latency for the customer. With a real
model, a question that matches no article skips the model: the bot points to support instead.

## One release, from pull request to promotion

```mermaid
flowchart TD
  A[Pull request changes PROMPT_FILE] --> B{Offline evals >= 90%?}
  B -->|no| X[Blocked]
  B -->|yes| C[Merge, then apply the manifest]
  C --> D[1 of 5 pods runs the new prompt]
  D --> E{Any metric missed its limit twice?}
  E -->|yes| R[Roll back to stable]
  E -->|no| F[3 of 5 pods] --> G{At least 50 graded answers?}
  G -->|no| R
  G -->|yes| H[Promoted to 5 of 5]
```

The four metrics are measured in the background until the rollout ends, so a canary can
still be rolled back at 60%.

## How Argo tells canary from stable

1. Argo labels every pod with `rollouts-pod-template-hash`, different for each version.
2. The Downward API copies that label into the pod's `POD_TEMPLATE_HASH` variable.
3. The bot puts it on every metric as `pod_template_hash`.
4. The gate queries filter on the canary's hash, and compare cost with the stable hash.

## The graders

The same graders run in CI and on live traffic ([`app/graders.py`](../app/graders.py)).
An answer passes only if all of them pass.

| Check | Fails when |
|---|---|
| `not_empty` | The answer is blank |
| `no_refusal` | It refuses, for example "I can't help" |
| `no_forbidden_promises` | It promises things support can't, for example "lifetime" or "guarantee" |
| `grounded` | Fewer than half of its content words appear in the retrieved articles |
| `length_ok` | It is longer than the prompt's `max_words`. A backstop: the bot already cuts answers there |
| `llm_judge` | Optional: a model finds a claim that is not in the articles |

Offline evals also check facts: each test question lists what the answer must contain.

## Design decisions

| Decision | Reason | Cost of it |
|---|---|---|
| Canary by pod count, no service mesh | Works on any cluster with nothing extra installed | 5 pods means 20% steps. A 5% canary needs 20 pods or a traffic router |
| Cost judged as a ratio to stable | Keeps working when token prices change | Needs stable traffic at the same time |
| Missing data does not fail a metric | A quiet minute should not roll back a good release | The final gate must require 50 graded answers |
| Mock model by default | Free, offline and repeatable, so CI is stable | It hides real model behaviour. See Lesson 12 in [LEARN.md](LEARN.md) |
| Word overlap for grounding | Instant, free and easy to explain | Strict on paraphrasing. The optional judge covers part of that |
| Console is read-only | Git stays the only way into production | You release from a terminal, not a button |
| Console matches releases by revision | The same prompt released twice has the same pod hash | None |

## Known limits

- Quality is compared with a fixed 85%, not with the stable version. With a real model, scores
  move between runs (90% and 95% for the same prompt), so the margin is thin.
- The knowledge base is 9 articles with keyword search. It is a test subject, not a search engine.
- Failed answers are written to the logs in full. Redact personal data before using real customers.
- The console has no login. Keep it behind `kubectl port-forward`.
- It has run on a local kind cluster, not in a cloud environment.
