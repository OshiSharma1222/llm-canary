"""Record a real release from a running console, so it can be replayed without a cluster.

  .\\scripts\\release.ps1 -Prompt v3-risky
  python -m console.record --name v3-risky-rollback --title "v3-risky rolled back by the quality gate"

Stops by itself shortly after the rollout is promoted or rolled back.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx

RECORDINGS = Path(__file__).parent / "static" / "recordings"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True, help="file name without .json")
    parser.add_argument("--title", required=True)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--max-minutes", type=float, default=15)
    args = parser.parse_args()

    frames, started, tail = [], False, 3
    deadline = time.time() + args.max_minutes * 60
    while time.time() < deadline and tail > 0:
        state = httpx.get(f"{args.url}/api/state", timeout=15).json()
        if state["cluster"] and not state["problems"]:
            frames.append(state)
            phase = state["cluster"]["rollout"]["phase"]
            started = started or phase in ("Progressing", "Paused")
            if started and phase in ("Healthy", "Degraded"):
                tail -= 1  # a few extra frames, so the replay ends on the result
            print(f"{len(frames):>3} frames  {phase}", flush=True)
        time.sleep(args.interval)

    (RECORDINGS / f"{args.name}.json").write_text(json.dumps(frames, separators=(",", ":")), encoding="utf-8")
    index_file = RECORDINGS / "index.json"
    index = json.loads(index_file.read_text(encoding="utf-8")) if index_file.exists() else []
    index = [r for r in index if r["name"] != args.name]
    index.append({"name": args.name, "title": args.title})
    index_file.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(frames)} frames to {RECORDINGS / args.name}.json")


if __name__ == "__main__":
    main()
