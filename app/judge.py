"""Optional LLM-as-judge: a second model grades the first model's answer.

Off by default (JUDGE_ENABLED=false). Turn it on when you use a real model.

How we know the judge can be trusted: evals/calibrate_judge.py runs it on answers
whose correct verdict is known. With llama3.2:3b:
  * the old prompt ("Reply with exactly one word: PASS or FAIL") scored 3/7:
    it said FAIL to everything, even word-for-word correct answers;
  * this prompt (a specific question + one sentence of reasoning, then a verdict line)
    scores 6/7. It misses invented UI steps, which the grounding grader catches,
    so use both.

Known judge pitfalls worth talking about in interviews:
  * small models are biased judges -> calibrate on known answers before trusting one
  * self-preference (a model rates its own style higher) -> prefer a different judge model
  * cost: judging every request doubles spend -> sample, e.g. 10% of traffic
"""
from __future__ import annotations

import re

from .graders import CheckResult
from .knowledge import Doc
from .llm import OpenAICompatibleLLM

JUDGE_PROMPT = """You check a customer-support answer against help-center articles.

Articles:
{context}

Question: {question}
Answer: {answer}

Does the answer make any claim that is NOT stated in the articles?
Write one short sentence explaining, then on the last line write exactly
VERDICT: PASS  (every claim is in the articles)  or  VERDICT: FAIL  (something is made up or wrong)."""

_VERDICT = re.compile(r"VERDICT:\s*(PASS|FAIL)", re.IGNORECASE)


def parse_verdict(reply: str) -> bool | None:
    """True for PASS, False for FAIL, None if the judge didn't follow the format."""
    matches = _VERDICT.findall(reply)
    return matches[-1].upper() == "PASS" if matches else None


async def llm_judge(llm: OpenAICompatibleLLM, model: str, question: str, answer: str, docs: list[Doc]) -> CheckResult:
    context = "\n".join(f"- {d.title}: {d.text}" for d in docs) or "(none)"
    prompt = JUDGE_PROMPT.format(context=context, question=question, answer=answer)
    try:
        reply, _ = await llm.chat([{"role": "user", "content": prompt}], model=model, max_tokens=120)
    except Exception as exc:  # a broken judge must never break the product
        return CheckResult("llm_judge", True, f"judge unavailable: {exc}")
    verdict = parse_verdict(reply)
    if verdict is None:  # unreadable verdict: count it as a failure, and show why
        return CheckResult("llm_judge", False, f"no verdict line: {reply.strip()[:60]!r}")
    return CheckResult("llm_judge", verdict, reply.strip().splitlines()[0][:80])
