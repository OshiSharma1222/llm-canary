"""Per-version numbers from Prometheus, using the same metrics Argo Rollouts judges."""
from __future__ import annotations

import asyncio
import math
import time

import httpx

BY = "by (pod_template_hash, prompt_version)"
PASS_RATE = (
    f'sum {BY} (increase(llm_eval_total{{result="pass"}}[2m])) / sum {BY} (increase(llm_eval_total[2m]))'
)
QUERIES = {
    "pass_rate": PASS_RATE,
    "error_rate": f'sum {BY} (increase(llm_requests_total{{status="error"}}[2m])) / sum {BY} (increase(llm_requests_total[2m]))',
    "p95": "histogram_quantile(0.95, sum by (le, pod_template_hash, prompt_version) (rate(llm_request_latency_seconds_bucket[2m])))",
    "cost": f'sum {BY} (increase(llm_cost_usd_total[2m])) / sum {BY} (increase(llm_requests_total{{status="ok"}}[2m]))',
    "rps": f"sum {BY} (rate(llm_requests_total[1m]))",
    "graded": f"sum {BY} (llm_eval_total)",
}


def _clean(value: str) -> float | None:
    number = float(value)
    return None if math.isnan(number) or math.isinf(number) else float(f"{number:.4g}")


class Prometheus:
    def __init__(self, url: str):
        self.client = httpx.AsyncClient(base_url=url, timeout=4)

    async def _query(self, path: str, **params) -> list[dict]:
        resp = await self.client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()["data"]["result"]

    async def versions(self) -> list[dict]:
        results = await asyncio.gather(*(self._query("/api/v1/query", query=q) for q in QUERIES.values()))
        rows: dict[str, dict] = {}
        for name, result in zip(QUERIES, results):
            for item in result:
                key = item["metric"]["pod_template_hash"]
                row = rows.setdefault(key, {"hash": key, "prompt": item["metric"]["prompt_version"]})
                row[name] = _clean(item["value"][1])
        return sorted(rows.values(), key=lambda r: r["prompt"])

    async def timeline(self, minutes: int = 12, step: int = 10) -> list[dict]:
        end = int(time.time()) // step * step
        result = await self._query(
            "/api/v1/query_range", query=PASS_RATE, start=end - minutes * 60, end=end, step=step
        )
        return [{
            "hash": item["metric"]["pod_template_hash"],
            "prompt": item["metric"]["prompt_version"],
            "points": [[int(t), _clean(v)] for t, v in item["values"] if _clean(v) is not None],
        } for item in result]

    async def aclose(self) -> None:
        await self.client.aclose()
