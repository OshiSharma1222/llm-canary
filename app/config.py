"""Settings and prompt loading.

Everything that changes between environments (laptop, Docker, Kubernetes) is read
from environment variables. This is the "12-factor app" rule: the same image runs
everywhere, only the env changes. A canary release in this project is literally
"same image, different PROMPT_FILE env var".
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Repo root (the folder that contains app/, prompts/, data/ ...)
ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class PromptConfig:
    """One versioned prompt. Prompts are code: they live in git and get reviewed."""

    version: str
    system: str
    style_prefix: str = ""
    max_words: int = 120
    # Only used by the mock LLM to *simulate* how good or bad this prompt is.
    # With a real model, the system prompt text itself decides the quality.
    mock: dict = field(default_factory=dict)


def resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def load_prompt(path: str | Path) -> PromptConfig:
    raw = yaml.safe_load(resolve(path).read_text(encoding="utf-8"))
    return PromptConfig(
        version=str(raw["version"]),
        system=str(raw["system"]).strip(),
        style_prefix=str(raw.get("style_prefix", "")),
        max_words=int(raw.get("max_words", 120)),
        mock=dict(raw.get("mock") or {}),
    )


@dataclass(frozen=True)
class Settings:
    prompt_file: str
    llm_provider: str  # "mock" (default, free, offline) or "openai" (any OpenAI-compatible API, e.g. Ollama)
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_timeout_s: float
    pod_template_hash: str  # injected by Kubernetes; tells canary pods apart from stable pods
    judge_enabled: bool
    judge_model: str
    price_per_1k_input: float
    price_per_1k_output: float


def get_settings() -> Settings:
    env = os.environ.get
    model = env("LLM_MODEL", "llama3.2:3b")
    return Settings(
        prompt_file=env("PROMPT_FILE", "prompts/v1.yaml"),
        llm_provider=env("LLM_PROVIDER", "mock").lower(),
        llm_base_url=env("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/"),
        llm_model=model,
        llm_api_key=env("LLM_API_KEY", "not-needed-for-ollama"),
        llm_timeout_s=float(env("LLM_TIMEOUT_S", "30")),
        pod_template_hash=env("POD_TEMPLATE_HASH", "") or "local",
        judge_enabled=env("JUDGE_ENABLED", "false").lower() == "true",
        judge_model=env("JUDGE_MODEL", model),
        price_per_1k_input=float(env("PRICE_PER_1K_INPUT", "0.00015")),
        price_per_1k_output=float(env("PRICE_PER_1K_OUTPUT", "0.0006")),
    )
