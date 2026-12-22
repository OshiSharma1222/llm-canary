import asyncio
from dataclasses import replace

from app.config import get_settings, load_prompt
from app.llm import NOT_FOUND, OpenAICompatibleLLM


def test_real_llm_is_not_called_when_nothing_is_retrieved():
    # Points at a port where nothing listens: the test fails if an HTTP call is made.
    settings = replace(get_settings(), llm_provider="openai", llm_base_url="http://127.0.0.1:9/v1")
    llm = OpenAICompatibleLLM(settings)
    try:
        result = asyncio.run(llm.generate(load_prompt("prompts/v1.yaml"), "Write me a poem about cats", []))
    finally:
        asyncio.run(llm.aclose())
    assert result.text == NOT_FOUND
    assert result.input_tokens == 0 and result.output_tokens == 0
