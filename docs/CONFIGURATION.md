# Configuration

Everything is set through environment variables and files in git. The defaults run offline
with no API key.

## Support bot

| Variable | Default | Meaning |
|---|---|---|
| `PROMPT_FILE` | `prompts/v1.yaml` | Prompt version to serve. Changing this is a release |
| `LLM_PROVIDER` | `mock` | `mock`, or `openai` for any OpenAI-compatible API |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | API address. The default is a local Ollama |
| `LLM_MODEL` | `llama3.2:3b` | Model name |
| `LLM_API_KEY` | placeholder | API key. In Kubernetes, use a Secret |
| `LLM_TIMEOUT_S` | `30` | Seconds before a model call fails |
| `JUDGE_ENABLED` | `false` | `true` also grades each answer with a model (real models only) |
| `JUDGE_MODEL` | same as `LLM_MODEL` | Model used as the judge |
| `PRICE_PER_1K_INPUT` | `0.00015` | USD per 1,000 input tokens, for the cost metric |
| `PRICE_PER_1K_OUTPUT` | `0.0006` | USD per 1,000 output tokens |
| `POD_TEMPLATE_HASH` | `local` | Version label on metrics. Kubernetes fills it in |

## Console

Compare prompts also reads the bot's `LLM_*` and `PRICE_*` variables.

| Variable | Default | Meaning |
|---|---|---|
| `PROMETHEUS_URL` | `http://localhost:9090` | Where to read metrics |
| `K8S_API_URL` | unset | Kubernetes API address when running outside the cluster |
| `K8S_NAMESPACE` | `llm-canary` | Namespace of the rollout |
| `ROLLOUT_NAME` | `support-bot` | Name of the Rollout |

Inside a cluster, Kubernetes sets `KUBERNETES_SERVICE_HOST` and `KUBERNETES_SERVICE_PORT`,
and the console finds the API by itself.

## Load generator

| Variable | Default | Meaning |
|---|---|---|
| `TARGET_URLS` | `http://localhost:8000/chat` | Comma-separated URLs, used in turn |
| `RPS` | `4` | Requests per second (the cluster manifest sets 5) |

The questions are in [`loadgen/traffic.txt`](../loadgen/traffic.txt), one per line.

## Prompt files

```yaml
version: v2              # appears in metrics and in the console
max_words: 120           # longer answers are cut
style_prefix: "Happy to help! "   # optional text before every answer
system: |
  You are the customer-support assistant for Nimbus Cloud.
mock:                    # only used by the mock model
  refuse_rate: 0.0
  hallucination_rate: 0.0
  hallucinate_topics: [billing]
  latency_ms: 150
```

The `mock` block simulates how good the prompt is. With a real model it is ignored, and the
`system` text decides.

## Test questions

One JSON object per line in [`evals/dataset.jsonl`](../evals/dataset.jsonl):

```json
{"id": "2fa-sms", "question": "Do you support SMS codes?", "must_include": [["not supported", "does not support"]]}
```

- `must_include`: facts that must appear. A list inside the list means any one of them is enough.
- `must_not_include`: text that must not appear.

## Release gates

Limits live in [`k8s/app/analysis-templates.yaml`](../k8s/app/analysis-templates.yaml), and the
console reads them from the running analysis.

| Metric | Limit | Where to change it |
|---|---|---|
| `eval-pass-rate` | at least 0.85 | `successCondition` |
| `error-rate` | at most 0.05 | `successCondition` |
| `p95-latency` | at most 2 seconds | `successCondition` |
| `cost-ratio` | at most 1.5 | `successCondition` |
| `graded-answers` | at least 50 | `successCondition` in `canary-has-traffic` |

Each of the first four is measured every 30 seconds, starting after 60 (`interval`, `initialDelay`).
`failureLimit: 1` allows one miss, and the second one rolls back. Canary sizes and pauses are
the `steps` in [`k8s/app/rollout.yaml`](../k8s/app/rollout.yaml).

The CI limit is `--threshold 0.9` in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).
