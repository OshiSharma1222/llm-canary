"""HTTP API (FastAPI).

Endpoints:
  POST /chat     ask the bot a question
  GET  /healthz  liveness/readiness probe for Kubernetes
  GET  /metrics  Prometheus scrapes this

Run locally:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import metrics as m
from .config import get_settings
from .online_eval import evaluate_and_record
from .pipeline import SupportBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("llm_canary.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once at startup: load prompt + knowledge base, create the LLM client.
    bot = SupportBot(get_settings())
    m.init_series(bot.labels)
    app.state.bot = bot
    log.info("started prompt_version=%s provider=%s pod_template_hash=%s",
             bot.prompt.version, bot.settings.llm_provider, bot.settings.pod_template_hash)
    yield
    await bot.aclose()  # runs once at shutdown


app = FastAPI(title="Nimbus support bot", lifespan=lifespan)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str
    prompt_version: str
    sources: list[str]
    latency_ms: float


@app.get("/healthz")
async def healthz(request: Request) -> dict:
    return {"status": "ok", **request.app.state.bot.labels}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request, background: BackgroundTasks) -> ChatResponse:
    bot: SupportBot = request.app.state.bot
    labels = bot.labels
    try:
        ans = await bot.answer(req.question)
    except Exception:
        log.exception("LLM call failed")
        m.REQUESTS.labels(**labels, status="error").inc()
        raise HTTPException(status_code=502, detail="LLM backend error")

    m.REQUESTS.labels(**labels, status="ok").inc()
    m.LATENCY.labels(**labels).observe(ans.latency_s)
    m.TOKENS.labels(**labels, kind="input").inc(ans.input_tokens)
    m.TOKENS.labels(**labels, kind="output").inc(ans.output_tokens)
    m.COST.labels(**labels).inc(ans.cost_usd)

    # Grade the answer after the response is sent (no extra latency for the user).
    background.add_task(evaluate_and_record, bot, ans)

    return ChatResponse(
        answer=ans.text,
        prompt_version=ans.prompt_version,
        sources=[d.id for d in ans.docs],
        latency_ms=round(ans.latency_s * 1000, 1),
    )
