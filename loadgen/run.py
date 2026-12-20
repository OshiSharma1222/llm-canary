"""Load generator: simulates customers sending questions, forever.

A canary needs real traffic to be judged on. In Kubernetes this runs as its own
Deployment (k8s/app/loadgen.yaml). Locally:  python -m loadgen.run

Env vars:
  TARGET_URLS  comma-separated /chat URLs (round-robin), default http://localhost:8000/chat
  RPS          requests per second, default 4
"""
from __future__ import annotations

import itertools
import os
import random
import time
from pathlib import Path

import httpx

TRAFFIC_FILE = Path(__file__).with_name("traffic.txt")


def load_questions() -> list[str]:
    lines = TRAFFIC_FILE.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def main() -> None:
    targets = [u.strip() for u in os.environ.get("TARGET_URLS", "http://localhost:8000/chat").split(",") if u.strip()]
    rps = float(os.environ.get("RPS", "4"))
    questions = load_questions()
    target_cycle = itertools.cycle(targets)

    # IMPORTANT: no keep-alive. A Kubernetes Service balances *connections*, not requests.
    # With one long-lived connection every request would hit the same pod and the
    # canary would get 0% or 100% of traffic instead of its share.
    limits = httpx.Limits(max_keepalive_connections=0)
    with httpx.Client(timeout=30, limits=limits) as client:
        print(f"loadgen: {rps} rps -> {targets}", flush=True)
        sent = 0
        while True:
            q = random.choice(questions)
            url = next(target_cycle)
            try:
                r = client.post(url, json={"question": q})
                version = r.json().get("prompt_version", "?") if r.is_success else f"HTTP {r.status_code}"
            except httpx.HTTPError as exc:
                version = f"error: {exc.__class__.__name__}"
            sent += 1
            if sent % 20 == 0:
                print(f"sent={sent} last_version={version}", flush=True)
            time.sleep(1 / rps)


if __name__ == "__main__":
    main()
