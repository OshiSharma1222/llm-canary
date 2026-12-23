"""Read the rollout from the Kubernetes API (read-only, see k8s/app/console.yaml).

Plain HTTP calls instead of the kubernetes client library: a pod gets its API address,
token and CA certificate from Kubernetes for free, and four GET requests are all we need.
On your PC, run `kubectl proxy --port=8901` and set K8S_API_URL=http://127.0.0.1:8901.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import ssl
from collections import deque
from pathlib import Path

import httpx

SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
HASH_LABEL = "rollouts-pod-template-hash"
# Releasing the same prompt twice gives the same pod hash but a new revision, so only
# the revision says which analysis belongs to the release that is running now.
REVISION = "rollout.argoproj.io/revision"


def prompt_name(pod_spec: dict) -> str:
    """prompts/v3-risky.yaml -> v3-risky, read from the container's PROMPT_FILE."""
    for container in pod_spec.get("containers", []):
        for env in container.get("env", []):
            if env.get("name") == "PROMPT_FILE":
                return Path(env.get("value", "")).stem
    return ""


def parse_limit(condition: str) -> tuple[str, float] | None:
    """Take the limit from the AnalysisTemplate, so the UI can't disagree with Argo.

    "len(result) == 0 || isNaN(result[0]) || result[0] >= 0.85" -> (">=", 0.85)
    """
    m = re.search(r"result\[0\]\s*(>=|<=)\s*([\d.]+)", condition or "")
    return (m.group(1), float(m.group(2))) if m else None


def _number(value) -> float | None:
    """Argo stores a Prometheus result as the string "[0.65]" ("[NaN]" or "[]" = no data)."""
    m = re.search(r"-?\d+(\.\d+)?([eE][-+]?\d+)?", str(value or ""))
    return round(float(m.group()), 4) if m else None


def describe_step(step: dict) -> dict:
    if "setWeight" in step:
        return {"kind": "weight", "weight": step["setWeight"]}
    if "pause" in step:
        return {"kind": "pause", "duration": str((step["pause"] or {}).get("duration", ""))}
    return {"kind": "analysis"}


def parse_rollout(ro: dict) -> dict:
    status = ro.get("status", {})
    steps = ro["spec"]["strategy"]["canary"].get("steps", [])
    return {
        "revision": ro["metadata"].get("annotations", {}).get(REVISION, ""),
        "phase": status.get("phase", "Unknown"),
        "message": status.get("message", ""),
        "aborted": bool(status.get("abort")),
        "step": status.get("currentStepIndex", 0),
        "steps": [describe_step(s) for s in steps],
        "replicas": ro["spec"].get("replicas", 1),
        "stable": status.get("stableRS", ""),
        "current": status.get("currentPodHash", ""),
    }


def parse_analysis(run: dict) -> dict:
    status = run.get("status", {})
    results = {r["name"]: r for r in status.get("metricResults") or []}
    gates = []
    for metric in run["spec"].get("metrics", []):
        limit = parse_limit(metric.get("successCondition", ""))
        result = results.get(metric["name"], {})
        gates.append({
            "name": metric["name"],
            "op": limit[0] if limit else None,
            "limit": limit[1] if limit else None,
            "phase": result.get("phase", "Pending"),
            "measurements": [
                {"value": _number(m.get("value")), "ok": m.get("phase") == "Successful"}
                for m in (result.get("measurements") or [])[-12:]
            ],
        })
    return {
        "hash": run["metadata"].get("labels", {}).get(HASH_LABEL, ""),
        "revision": run["metadata"].get("annotations", {}).get(REVISION, ""),
        "phase": status.get("phase", "Pending"),
        "started": run["metadata"].get("creationTimestamp"),
        "gates": gates,
    }


def parse_failed_answer(line: str) -> dict | None:
    """Turn one log line written by app/online_eval.py into a failed answer (or None)."""
    stamp, _, rest = line.partition(" ")
    if '"event": "online_eval"' not in rest:
        return None
    try:
        event = json.loads(rest[rest.index("{"):])
    except ValueError:
        return None
    if event.get("verdict") != "fail":
        return None
    return {
        "time": stamp,
        "question": event.get("question", ""),
        "answer": event.get("answer", ""),
        "failed_checks": event.get("failed_checks", []),
    }


class Cluster:
    def __init__(self, base_url: str, namespace: str, rollout: str, in_cluster: bool):
        self.namespace, self.rollout, self.in_cluster = namespace, rollout, in_cluster
        verify = ssl.create_default_context(cafile=str(SERVICE_ACCOUNT / "ca.crt")) if in_cluster else True
        self.client = httpx.AsyncClient(base_url=base_url, timeout=4, verify=verify)
        # Kept in memory because a rolled-back pod is deleted together with its logs.
        self.failures: dict[str, deque] = {}  # by revision

    @classmethod
    def from_env(cls) -> Cluster | None:
        """None when there is no cluster to talk to (docker compose, plain laptop)."""
        namespace, rollout = os.environ.get("K8S_NAMESPACE", "llm-canary"), os.environ.get("ROLLOUT_NAME", "support-bot")
        if url := os.environ.get("K8S_API_URL"):
            return cls(url, namespace, rollout, in_cluster=False)
        if host := os.environ.get("KUBERNETES_SERVICE_HOST"):
            port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
            return cls(f"https://{host}:{port}", namespace, rollout, in_cluster=True)
        return None

    async def _get(self, path: str, **params) -> httpx.Response:
        headers = {}
        if self.in_cluster:  # read every time: Kubernetes rotates this token
            headers["Authorization"] = f"Bearer {(SERVICE_ACCOUNT / 'token').read_text()}"
        resp = await self.client.get(path, params=params, headers=headers)
        resp.raise_for_status()
        return resp

    async def snapshot(self) -> dict:
        ns, app = self.namespace, f"app={self.rollout}"
        argo = f"/apis/argoproj.io/v1alpha1/namespaces/{ns}"
        ro, runs, sets, pods = [r.json() for r in await asyncio.gather(
            self._get(f"{argo}/rollouts/{self.rollout}"),
            self._get(f"{argo}/analysisruns"),
            self._get(f"/apis/apps/v1/namespaces/{ns}/replicasets", labelSelector=app),
            self._get(f"/api/v1/namespaces/{ns}/pods", labelSelector=app),
        )]
        rollout = parse_rollout(ro)
        prompts = {
            s["metadata"]["labels"].get(HASH_LABEL, ""): prompt_name(s["spec"]["template"]["spec"])
            for s in sets["items"]
        }
        live_pods = [{
            "name": p["metadata"]["name"],
            "hash": p["metadata"]["labels"].get(HASH_LABEL, ""),
            "ready": any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", [])),
        } for p in pods["items"] if not p["metadata"].get("deletionTimestamp")]

        # Background runs judge the whole release; the others are single steps.
        background = sorted(
            (r for r in runs["items"] if r["metadata"].get("labels", {}).get("rollout-type") == "Background"),
            key=lambda r: r["metadata"]["creationTimestamp"], reverse=True,
        )
        releases = [parse_analysis(r) for r in background[:8]]

        canary = rollout["current"]
        if canary and canary != rollout["stable"]:
            await self._collect_failures(rollout["revision"], canary, live_pods)
        return {
            "rollout": rollout,
            "prompts": prompts,
            "pods": sorted(live_pods, key=lambda p: (p["hash"] != rollout["stable"], p["name"])),
            "releases": releases,
            "failures": list(self.failures.get(rollout["revision"], []))[::-1],
        }

    async def _collect_failures(self, revision: str, canary: str, pods: list[dict]) -> None:
        seen = self.failures.setdefault(revision, deque(maxlen=20))
        names = [p["name"] for p in pods if p["hash"] == canary]
        logs = await asyncio.gather(*(
            self._get(f"/api/v1/namespaces/{self.namespace}/pods/{n}/log", tailLines=200, timestamps="true")
            for n in names
        ), return_exceptions=True)
        lines = sorted(ln for log in logs if isinstance(log, httpx.Response) for ln in log.text.splitlines())
        for line in lines:
            failure = parse_failed_answer(line)
            # One example per question is enough to see what is going wrong.
            if failure and all(f["question"] != failure["question"] for f in seen):
                seen.append(failure)

    async def aclose(self) -> None:
        await self.client.aclose()
