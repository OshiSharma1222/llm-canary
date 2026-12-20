"""Prometheus metrics.

Every metric carries two labels:
  pod_template_hash - which ReplicaSet (stable or canary) produced it
  prompt_version    - human-readable version, nice for dashboards

Argo Rollouts queries these by pod_template_hash to compare canary vs stable.
"""
from prometheus_client import Counter, Histogram

LABELS = ["pod_template_hash", "prompt_version"]

REQUESTS = Counter("llm_requests_total", "Chat requests handled", LABELS + ["status"])
LATENCY = Histogram(
    "llm_request_latency_seconds",
    "End-to-end /chat latency",
    LABELS,
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
)
EVALS = Counter("llm_eval_total", "Online eval verdict per answered request", LABELS + ["result"])
CHECK_FAILURES = Counter("llm_eval_check_failures_total", "Which grader failed", LABELS + ["check"])
TOKENS = Counter("llm_tokens_total", "LLM tokens used", LABELS + ["kind"])
COST = Counter("llm_cost_usd_total", "Estimated LLM spend in USD", LABELS)


def init_series(labels: dict[str, str]) -> None:
    """Create the series at 0 so dashboards and queries see them before the first request."""
    for status in ("ok", "error"):
        REQUESTS.labels(**labels, status=status)
    for result in ("pass", "fail"):
        EVALS.labels(**labels, result=result)
