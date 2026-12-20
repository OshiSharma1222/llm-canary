import asyncio
from pathlib import Path

import pytest

from app.config import ROOT, get_settings, load_prompt
from app.pipeline import SupportBot

PROMPTS = sorted((ROOT / "prompts").glob("*.yaml"))


def ask(prompt_file: str, question: str) -> str:
    bot = SupportBot(get_settings(), prompt=load_prompt(prompt_file), simulate_latency=False)
    return asyncio.run(bot.answer(question)).text


@pytest.mark.parametrize("path", PROMPTS, ids=lambda p: p.name)
def test_every_prompt_file_loads(path: Path):
    prompt = load_prompt(path)
    assert prompt.version and prompt.system


def test_v1_answers_from_the_knowledge_base():
    assert "14 days" in ask("prompts/v1.yaml", "Can I get a refund?")


def test_mock_is_deterministic():
    q = "How do I enable two-factor authentication?"
    assert ask("prompts/v4-broken.yaml", q) == ask("prompts/v4-broken.yaml", q)


def test_v5_expensive_answers_well_but_costs_much_more():
    def cost(prompt_file: str) -> float:
        bot = SupportBot(get_settings(), prompt=load_prompt(prompt_file), simulate_latency=False)
        return asyncio.run(bot.answer("How do I add a custom domain?")).cost_usd

    assert "CNAME" in ask("prompts/v5-expensive.yaml", "How do I add a custom domain?")
    assert cost("prompts/v5-expensive.yaml") > 1.5 * cost("prompts/v1.yaml")


def test_v3_risky_hallucinates_on_billing_only():
    assert "14 days" not in ask("prompts/v3-risky.yaml", "Can I get a refund?")
    assert "CNAME" in ask("prompts/v3-risky.yaml", "How do I add a custom domain?")
