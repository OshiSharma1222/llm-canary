"""Online evaluation: grade every real answer *after* it was sent to the user.

It runs as a FastAPI background task, so grading never adds latency for the user.
Results become Prometheus metrics, and Argo Rollouts reads those metrics to decide
whether the canary is healthy. This file is the bridge between "AI quality" and "DevOps".
"""
from __future__ import annotations

import json
import logging

from . import metrics as m
from .graders import online_checks, passed
from .judge import llm_judge
from .llm import OpenAICompatibleLLM
from .pipeline import Answer, SupportBot

log = logging.getLogger("llm_canary.eval")


async def evaluate_and_record(bot: SupportBot, answer: Answer) -> bool:
    results = online_checks(answer.text, answer.docs, bot.prompt.max_words)

    if bot.settings.judge_enabled and isinstance(bot.llm, OpenAICompatibleLLM):
        results.append(await llm_judge(bot.llm, bot.settings.judge_model, answer.question, answer.text, answer.docs))

    ok = passed(results)
    labels = bot.labels
    m.EVALS.labels(**labels, result="pass" if ok else "fail").inc()
    for r in results:
        if not r.passed:
            m.CHECK_FAILURES.labels(**labels, check=r.name).inc()

    # One structured (JSON) log line per answer: easy to ship to Loki/ELK later.
    log.info(json.dumps({
        "event": "online_eval",
        **labels,
        "question": answer.question,
        # The console shows failed answers. With real customers, redact personal data here first.
        "answer": answer.text[:600],
        "verdict": "pass" if ok else "fail",
        "failed_checks": [r.name for r in results if not r.passed],
        "sources": [d.id for d in answer.docs],
    }))
    return ok
