"""Offline evaluation: the quality gate that runs in CI on every pull request.

Usage:
  python -m evals.run_offline --prompt prompts/v2.yaml
  python -m evals.run_offline --from-manifest k8s/app/rollout.yaml   # what CI does
  python -m evals.run_offline --prompt prompts/v4-broken.yaml --threshold 0.9

Exit code 0 = pass rate >= threshold, 1 = below threshold (CI fails, PR is blocked).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import yaml

from app.config import ROOT, get_settings, load_prompt
from app.graders import online_checks, passed, reference_checks
from app.judge import llm_judge
from app.llm import OpenAICompatibleLLM
from app.pipeline import SupportBot

DATASET = ROOT / "evals" / "dataset.jsonl"


def prompt_from_manifest(manifest: Path) -> str:
    """Find the PROMPT_FILE env var in the Rollout manifest (what will actually be deployed)."""
    for doc in yaml.safe_load_all(manifest.read_text(encoding="utf-8-sig")):
        if not doc or doc.get("kind") != "Rollout":
            continue
        for container in doc["spec"]["template"]["spec"]["containers"]:
            for env in container.get("env", []):
                if env.get("name") == "PROMPT_FILE":
                    return env["value"]
    raise SystemExit(f"No PROMPT_FILE env var found in a Rollout inside {manifest}")


def load_dataset(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_traffic(path: Path) -> list[dict]:
    """Production-like questions with no expected facts: only the online checks apply,
    exactly like the canary's analysis. Useful to preview a canary on your laptop."""
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    questions = [ln for ln in lines if ln and not ln.startswith("#")]
    return [{"id": f"traffic-{i:02d}", "question": q} for i, q in enumerate(questions, 1)]


async def run(prompt_file: str, dataset: list[dict], judge: bool = False) -> list[dict]:
    settings = get_settings()
    bot = SupportBot(settings, prompt=load_prompt(prompt_file), simulate_latency=False)
    if judge and not isinstance(bot.llm, OpenAICompatibleLLM):
        raise SystemExit("--judge needs a real model: set LLM_PROVIDER=openai (see docs/LEARN.md Lesson 12)")
    rows = []
    try:
        for case in dataset:
            ans = await bot.answer(case["question"])
            checks = online_checks(ans.text, ans.docs, bot.prompt.max_words) + reference_checks(
                ans.text, case.get("must_include", []), case.get("must_not_include", [])
            )
            # The judge is reported next to the graders, NOT counted in the pass rate:
            # its job here is to tell you how much to trust the cheap rule-based graders.
            verdict = None
            if judge:
                result = await llm_judge(bot.llm, settings.judge_model, case["question"], ans.text, ans.docs)
                verdict = "PASS" if result.passed else "FAIL"
            rows.append({
                "id": case["id"],
                "question": case["question"],
                "answer": ans.text,
                "passed": passed(checks),
                "failed_checks": [f"{c.name} {c.detail}".strip() for c in checks if not c.passed],
                "input_tokens": ans.input_tokens,
                "output_tokens": ans.output_tokens,
                "cost_usd": ans.cost_usd,
                "judge": verdict,
            })
    finally:
        await bot.aclose()
    return rows


def cost_summary(rows: list[dict]) -> dict:
    """Average tokens and cost per answer: a cost regression is visible in review, before deploy."""
    n = len(rows)
    return {
        "avg_input_tokens": sum(r["input_tokens"] for r in rows) / n,
        "avg_output_tokens": sum(r["output_tokens"] for r in rows) / n,
        "avg_cost_usd": sum(r["cost_usd"] for r in rows) / n,
    }


def write_github_summary(prompt_file: str, rows: list[dict], rate: float, threshold: float, cost: dict) -> None:
    """On GitHub Actions, show a results table on the run's summary page."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    status = "PASSED" if rate >= threshold else "FAILED"
    lines = [
        f"## Offline eval {status}: `{prompt_file}`",
        f"Pass rate **{rate:.0%}** (threshold {threshold:.0%})",
        f"Avg per answer: {cost['avg_input_tokens']:.0f} input tokens, "
        f"{cost['avg_output_tokens']:.0f} output tokens, ${cost['avg_cost_usd']:.7f}",
        "",
        "| case | result | failed checks |",
        "|---|---|---|",
    ]
    lines += [f"| {r['id']} | {'pass' if r['passed'] else 'FAIL'} | {', '.join(r['failed_checks'])} |" for r in rows]
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--prompt", help="prompt file to evaluate, e.g. prompts/v2.yaml")
    src.add_argument("--from-manifest", type=Path, help="read PROMPT_FILE from a Rollout manifest")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--traffic", type=Path,
                        help="grade production-like questions (e.g. loadgen/traffic.txt) with online checks only")
    parser.add_argument("--threshold", type=float, default=0.9)
    parser.add_argument("--json-out", type=Path, help="also write the full report as JSON")
    parser.add_argument("--judge", action="store_true",
                        help="also ask the LLM judge about every answer and report its agreement with the graders")
    args = parser.parse_args()

    prompt_file = args.prompt or prompt_from_manifest(args.from_manifest)
    cases = load_traffic(args.traffic) if args.traffic else load_dataset(args.dataset)
    rows = asyncio.run(run(prompt_file, cases, judge=args.judge))
    rate = sum(r["passed"] for r in rows) / len(rows)

    print(f"\nOffline eval for {prompt_file}\n")
    for r in rows:
        mark = "PASS" if r["passed"] else "FAIL"
        judge = f" judge={r['judge']}" if r["judge"] else ""
        extra = f"  <- {'; '.join(r['failed_checks'])}" if r["failed_checks"] else ""
        print(f"  [{mark}] {r['id']:<18}{judge}{extra}")
    if args.judge:
        agree = sum((r["judge"] == "PASS") == r["passed"] for r in rows) / len(rows)
        judge_rate = sum(r["judge"] == "PASS" for r in rows) / len(rows)
        print(f"\nLLM judge pass rate: {judge_rate:.0%}; agrees with the graders on {agree:.0%} of answers")
    verdict = "OK" if rate >= args.threshold else "BLOCKED"
    cost = cost_summary(rows)
    print(f"\nPass rate: {rate:.0%}  (threshold {args.threshold:.0%})  => {verdict}")
    print(f"Avg per answer: {cost['avg_input_tokens']:.0f} input tokens, "
          f"{cost['avg_output_tokens']:.0f} output tokens, ${cost['avg_cost_usd']:.7f}\n")

    if args.json_out:
        report = {"prompt": prompt_file, "pass_rate": rate, **cost, "cases": rows}
        args.json_out.write_text(json.dumps(report, indent=2))
    write_github_summary(prompt_file, rows, rate, args.threshold, cost)
    return 0 if rate >= args.threshold else 1


if __name__ == "__main__":
    sys.exit(main())
