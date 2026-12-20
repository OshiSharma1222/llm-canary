"""The support bot itself: retrieve -> generate -> measure."""
from __future__ import annotations

import time
from dataclasses import dataclass

from .config import PromptConfig, Settings, load_prompt
from .knowledge import Doc, KnowledgeBase
from .llm import make_llm


@dataclass
class Answer:
    question: str
    text: str
    docs: list[Doc]
    prompt_version: str
    latency_s: float
    input_tokens: int
    output_tokens: int
    cost_usd: float


class SupportBot:
    def __init__(
        self,
        settings: Settings,
        prompt: PromptConfig | None = None,
        kb: KnowledgeBase | None = None,
        simulate_latency: bool = True,
    ):
        self.settings = settings
        self.prompt = prompt or load_prompt(settings.prompt_file)
        self.kb = kb or KnowledgeBase.load()
        self.llm = make_llm(settings, simulate_latency=simulate_latency)

    @property
    def labels(self) -> dict[str, str]:
        """Prometheus labels that identify *this* version of the bot."""
        return {"pod_template_hash": self.settings.pod_template_hash, "prompt_version": self.prompt.version}

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        s = self.settings
        return input_tokens / 1000 * s.price_per_1k_input + output_tokens / 1000 * s.price_per_1k_output

    async def answer(self, question: str) -> Answer:
        start = time.perf_counter()
        docs = self.kb.search(question, k=2)
        result = await self.llm.generate(self.prompt, question, docs)
        return Answer(
            question=question,
            text=result.text,
            docs=docs,
            prompt_version=self.prompt.version,
            latency_s=time.perf_counter() - start,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_usd=self.cost(result.input_tokens, result.output_tokens),
        )

    async def aclose(self) -> None:
        await self.llm.aclose()
