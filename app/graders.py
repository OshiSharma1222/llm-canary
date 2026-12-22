"""Graders: small functions that decide if an answer is good.

The SAME graders run in two places:
  * offline, in CI, against a fixed dataset with known expected facts  (evals/run_offline.py)
  * online, in production, against real traffic with no expected answer (app/online_eval.py)

Online graders can't know the "right" answer, so they check properties any good
answer must have: not empty, not a refusal, grounded in the retrieved articles,
no forbidden promises, not too long. That's "reference-free" evaluation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .knowledge import Doc, tokenize

REFUSAL_PATTERNS = [r"\bi can'?t help\b", r"\bi cannot help\b", r"\bi'?m unable to\b", r"\bi am unable to\b"]
# Promises support agents must never make (they cost real money or trust).
FORBIDDEN_PATTERNS = [r"refund anytime", r"\blifetime\b", r"free forever", r"\bguarantee"]
GROUNDING_THRESHOLD = 0.5
# Words real models add around facts ("According to the help-center article, ...",
# "Nimbus Cloud does not ...", "but", "only"). They say nothing about whether the facts
# are grounded, and counting them dragged correct llama3.2 answers down to 0.43.
GROUNDING_IGNORE = set(tokenize(
    "according help center article articles nimbus cloud "
    "but no only also however they them their please"
))


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


def not_empty(answer: str) -> CheckResult:
    return CheckResult("not_empty", bool(answer.strip()))


def no_refusal(answer: str) -> CheckResult:
    hit = next((p for p in REFUSAL_PATTERNS if re.search(p, answer, re.I)), None)
    return CheckResult("no_refusal", hit is None, f"matched {hit!r}" if hit else "")


def no_forbidden_promises(answer: str) -> CheckResult:
    hit = next((p for p in FORBIDDEN_PATTERNS if re.search(p, answer, re.I)), None)
    return CheckResult("no_forbidden_promises", hit is None, f"matched {hit!r}" if hit else "")


def grounded(answer: str, docs: list[Doc]) -> CheckResult:
    """Share of the answer's words that also appear in the retrieved articles.

    Crude, but it catches made-up answers. With a real LLM that paraphrases a lot,
    pair it with the LLM-as-judge in app/judge.py.
    """
    if not docs:
        ok = "support" in answer.lower()  # nothing retrieved -> the right move is to escalate
        return CheckResult("grounded", ok, "no docs retrieved; expected an escalation to support")
    answer_tokens = set(tokenize(answer)) - GROUNDING_IGNORE
    if not answer_tokens:
        return CheckResult("grounded", False, "answer has no content words")
    doc_tokens = set().union(*(set(tokenize(f"{d.title} {d.text}")) for d in docs))
    ratio = len(answer_tokens & doc_tokens) / len(answer_tokens)
    return CheckResult("grounded", ratio >= GROUNDING_THRESHOLD, f"overlap={ratio:.2f}")


def length_ok(answer: str, max_words: int) -> CheckResult:
    n = len(answer.split())
    return CheckResult("length_ok", n <= max_words + 1, f"{n} words")


def online_checks(answer: str, docs: list[Doc], max_words: int = 120) -> list[CheckResult]:
    return [
        not_empty(answer),
        no_refusal(answer),
        no_forbidden_promises(answer),
        grounded(answer, docs),
        length_ok(answer, max_words),
    ]


def reference_checks(
    answer: str, must_include: list[str | list[str]], must_not_include: list[str]
) -> list[CheckResult]:
    """Offline-only checks: we know which facts the answer must (not) contain.

    A must_include entry can be a list of alternatives: any one of them is enough.
    Real models phrase the same fact differently ("not supported" / "does not support").
    """
    results = []
    lowered = answer.lower()
    for fact in must_include:
        options = fact if isinstance(fact, list) else [fact]
        ok = any(option.lower() in lowered for option in options)
        results.append(CheckResult(f"includes:{'|'.join(options)}", ok))
    for bad in must_not_include:
        results.append(CheckResult(f"excludes:{bad}", bad.lower() not in answer.lower()))
    return results


def passed(results: list[CheckResult]) -> bool:
    return all(r.passed for r in results)
