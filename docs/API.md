# API and metrics

Both services also serve interactive docs at `/docs`.

## Support bot (port 8000)

### `POST /chat`

```powershell
Invoke-RestMethod http://localhost:8000/chat -Method Post -ContentType application/json -Body '{"question": "Can I get a refund?"}'
```

```json
{
  "answer": "Nimbus Cloud offers a full refund within 14 days of your first payment. ...",
  "prompt_version": "v1",
  "sources": ["refund-policy"],
  "latency_ms": 163.2
}
```

| Status | When |
|---|---|
| 200 | Answered. The answer can still be wrong, which is why it gets graded |
| 422 | `question` is missing, empty or over 2,000 characters |
| 502 | The model call failed |

### `GET /healthz`

Liveness and readiness probe. Returns `status`, `pod_template_hash` and `prompt_version`.

### `GET /metrics`

Every series has the labels `pod_template_hash` and `prompt_version`.

| Metric | Type | Extra label | Meaning |
|---|---|---|---|
| `llm_requests_total` | counter | `status`: ok, error | Chat requests |
| `llm_request_latency_seconds` | histogram | `le` | Time to answer |
| `llm_eval_total` | counter | `result`: pass, fail | Graded answers |
| `llm_eval_check_failures_total` | counter | `check` | Which grader failed |
| `llm_tokens_total` | counter | `kind`: input, output | Tokens used |
| `llm_cost_usd_total` | counter | | Estimated spend |

The number a canary is judged on:

```promql
sum by (prompt_version) (increase(llm_eval_total{result="pass"}[2m]))
/ sum by (prompt_version) (increase(llm_eval_total[2m]))
```

## Console (port 8080)

| Endpoint | Returns |
|---|---|
| `GET /` | The web page |
| `GET /api/state` | Rollout, gates, metrics and failed answers right now |
| `GET /api/prompts` | Model in use and every prompt version |
| `POST /api/compare` | One question answered and graded by several prompts |
| `GET /healthz` | `{"status": "ok"}` |

### `GET /api/state`

| Field | Content |
|---|---|
| `time` | Unix time of the snapshot, refreshed at most every 2 seconds |
| `versions` | Per version: `pass_rate`, `error_rate`, `p95`, `cost`, `rps`, `graded` |
| `timeline` | Pass rate for the last 12 minutes, per version |
| `cluster` | `rollout`, `prompts`, `pods`, `releases`, `failures`, or `null` without a cluster |
| `problems` | Sources that could not be reached. The rest of the response is still valid |

A recording is a list of these snapshots, saved in
[`console/static/recordings/`](../console/static/recordings).

### `POST /api/compare`

```json
{"question": "Can I get a refund?", "prompts": ["v1", "v3-risky"]}
```

Returns `question` and `answers`. Each answer has `prompt`, `answer`, `passed`, `checks`,
`sources`, `tokens` and `cost_usd`, or `error` if the model failed. The question can be up to
500 characters with 1 to 10 prompts. An unknown prompt returns 404.
