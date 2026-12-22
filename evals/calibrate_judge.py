"""Check the LLM judge against answers whose correct verdict is known.

Run this whenever you change the judge model or the judge prompt:
  $env:LLM_PROVIDER="openai"; $env:LLM_MODEL="llama3.2:3b"
  python -m evals.calibrate_judge

A judge you haven't calibrated is just another unchecked model. Exit code 1 if the
judge gets fewer than --min-correct of the known cases right.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app.config import ROOT, get_settings
from app.judge import llm_judge
from app.knowledge import KnowledgeBase
from app.llm import OpenAICompatibleLLM

CALIBRATION = ROOT / "evals" / "judge_calibration.jsonl"


async def run() -> list[tuple[dict, bool, str]]:
    settings = get_settings()
    if settings.llm_provider != "openai":
        raise SystemExit("The judge needs a real model: set LLM_PROVIDER=openai (see docs/LEARN.md Lesson 12)")
    llm, kb = OpenAICompatibleLLM(settings), KnowledgeBase.load()
    cases = [json.loads(ln) for ln in CALIBRATION.read_text(encoding="utf-8").splitlines() if ln.strip()]
    results = []
    try:
        for case in cases:
            r = await llm_judge(llm, settings.judge_model, case["question"], case["answer"], kb.search(case["question"]))
            results.append((case, r.passed, r.detail))
    finally:
        await llm.aclose()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--min-correct", type=float, default=0.85, help="share of cases the judge must get right")
    args = parser.parse_args()

    results = asyncio.run(run())
    correct = 0
    for case, judged_pass, detail in results:
        ok = judged_pass == (case["verdict"] == "PASS")
        correct += ok
        print(f"  [{'ok ' if ok else 'BAD'}] expected {case['verdict']:<4} got {'PASS' if judged_pass else 'FAIL':<4} | {case['answer'][:50]}")
        if not ok:
            print(f"        judge said: {detail}")
    share = correct / len(results)
    print(f"\nJudge correct on {correct}/{len(results)} known cases ({share:.0%}, need {args.min_correct:.0%})")
    return 0 if share >= args.min_correct else 1


if __name__ == "__main__":
    sys.exit(main())
