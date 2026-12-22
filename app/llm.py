"""LLM providers.

Two interchangeable implementations of the same interface:

* MockLLM            - free, offline, deterministic. Simulates good and bad prompts
                       so you can learn the whole release pipeline without an API key or GPU.
* OpenAICompatibleLLM - calls any server that speaks the OpenAI /chat/completions API:
                       Ollama (local, free), OpenAI, vLLM, LM Studio, and others.

The rest of the app only knows about `generate()`, so switching provider is one env var.
"""
from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

import httpx

from .config import PromptConfig, Settings
from .knowledge import Doc

REFUSAL = "I'm sorry, but I can't help with that request."
NOT_FOUND = (
    "I couldn't find that in our help center. "
    "Please contact our support team at support@nimbus.example."
)
# Confident, fluent and wrong: exactly the failure that HTTP health checks never catch.
HALLUCINATIONS = [
    "Good news: every plan comes with a lifetime money-back guarantee, so you can request a full refund anytime.",
    "That is handled automatically and it stays free forever, so no action is needed on your side.",
    "Our partner company handles that; a specialist will phone you within 5 minutes.",
]


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int


def estimate_tokens(text: str) -> int:
    """Rough rule of thumb: ~4 characters per token for English text."""
    return max(1, len(text) // 4)


def truncate_words(text: str, max_words: int) -> str:
    words = text.split()
    return text if len(words) <= max_words else " ".join(words[:max_words]) + "..."


class MockLLM:
    """A fake model. Same prompt version + same question => same answer, every time.

    The prompt's `mock:` block controls how it misbehaves:
      refuse_rate         chance of refusing a valid question
      hallucination_rate  chance of inventing an answer
      hallucinate_topics  always invent answers for these knowledge-base topics
      latency_ms          simulated model latency
    """

    def __init__(self, simulate_latency: bool = True):
        self.simulate_latency = simulate_latency

    async def generate(self, prompt: PromptConfig, question: str, docs: list[Doc]) -> LLMResult:
        mock = prompt.mock
        # Seeded RNG -> deterministic behaviour, so tests and evals are repeatable.
        rng = random.Random(f"{prompt.version}|{question.strip().lower()}")
        top = docs[0] if docs else None

        if rng.random() < float(mock.get("refuse_rate", 0)):
            text = REFUSAL
        elif top is not None and (
            top.topic in mock.get("hallucinate_topics", [])
            or rng.random() < float(mock.get("hallucination_rate", 0))
        ):
            text = rng.choice(HALLUCINATIONS)
        elif top is None:
            text = NOT_FOUND
        else:
            text = top.text

        text = truncate_words(f"{prompt.style_prefix}{text}".strip(), prompt.max_words)

        if self.simulate_latency:
            base = float(mock.get("latency_ms", 150))
            await asyncio.sleep(random.uniform(0.7 * base, 1.3 * base) / 1000)

        context = " ".join(d.text for d in docs)
        return LLMResult(
            text=text,
            input_tokens=estimate_tokens(prompt.system + context + question),
            output_tokens=estimate_tokens(text),
        )

    async def aclose(self) -> None:
        pass


class OpenAICompatibleLLM:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout_s,
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        )

    async def chat(self, messages: list[dict], model: str, max_tokens: int) -> tuple[str, dict]:
        resp = await self.client.post(
            "/chat/completions",
            json={"model": model, "messages": messages, "temperature": 0.2, "max_tokens": max_tokens},
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip(), data.get("usage") or {}

    async def generate(self, prompt: PromptConfig, question: str, docs: list[Doc]) -> LLMResult:
        if not docs:
            # Nothing relevant was retrieved: don't ask the model at all. Tested on
            # llama3.2:3b, the model otherwise sent customers to outside websites, and an
            # exact fallback sentence in the prompt made it refuse questions it could answer.
            # Skipping the call can't hallucinate and costs nothing.
            text = f"{prompt.style_prefix}{NOT_FOUND}".strip()
            return LLMResult(text=text, input_tokens=0, output_tokens=0)
        context = "\n".join(f"- {d.title}: {d.text}" for d in docs)
        messages = [
            {"role": "system", "content": f"{prompt.system}\n\nHelp-center articles:\n{context}"},
            {"role": "user", "content": question},
        ]
        text, usage = await self.chat(messages, self.settings.llm_model, max_tokens=prompt.max_words * 2)
        text = truncate_words(f"{prompt.style_prefix}{text}".strip(), prompt.max_words)
        return LLMResult(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or estimate_tokens(str(messages))),
            output_tokens=int(usage.get("completion_tokens") or estimate_tokens(text)),
        )

    async def aclose(self) -> None:
        await self.client.aclose()


def make_llm(settings: Settings, simulate_latency: bool = True) -> MockLLM | OpenAICompatibleLLM:
    if settings.llm_provider == "mock":
        return MockLLM(simulate_latency=simulate_latency)
    if settings.llm_provider == "openai":
        return OpenAICompatibleLLM(settings)
    raise ValueError(f"Unknown LLM_PROVIDER={settings.llm_provider!r} (use 'mock' or 'openai')")
