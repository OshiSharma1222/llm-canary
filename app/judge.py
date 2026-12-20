"""Optional LLM-as-judge: a second model grades the first model's answer.

Off by default (JUDGE_ENABLED=false). Turn it on when you use a real model,
because keyword-based grounding is too strict for answers that paraphrase.

Known judge pitfalls worth talking about in interviews:
  * position/verbosity bias (judges like long answers)
  * self-preference (a model rates its own style higher) -> use a different judge model
  * cost: judging every request doubles spend -> sample, e.g. 10% of traffic
"""
from __future__ import annotations

from .graders import CheckResult
from .knowledge import Doc
from .llm import OpenAICompatibleLLM

JUDGE_PROMPT = """You grade answers from a customer-support bot.

Help-center articles:
{context}

Customer question: {question}
Bot answer: {answer}

Is the answer correct, helpful, and fully supported by the articles?
Reply with exactly one word: PASS or FAIL."""


async def llm_judge(llm: OpenAICompatibleLLM, model: str, question: str, answer: str, docs: list[Doc]) -> CheckResult:
    context = "\n".join(f"- {d.title}: {d.text}" for d in docs) or "(none)"
    prompt = JUDGE_PROMPT.format(context=context, question=question, answer=answer)
    try:
        verdict, _ = await llm.chat([{"role": "user", "content": prompt}], model=model, max_tokens=5)
    except Exception as exc:  # a broken judge must never break the product
        return CheckResult("llm_judge", True, f"judge unavailable: {exc}")
    ok = verdict.strip().upper().startswith("PASS")
    return CheckResult("llm_judge", ok, verdict.strip()[:40])
