"""The web console: watch a canary release live, and compare prompt versions.

  GET  /             the page (plain HTML, CSS and JS in console/static, no build step)
  GET  /api/state    rollout, gates, metrics and failed answers right now
  GET  /api/prompts  prompt versions in prompts/
  POST /api/compare  ask every chosen prompt version the same question and grade the answers

The console only reads. Releases still go through git and scripts/release.ps1, so the
manifest stays the source of truth and this page needs no write access to the cluster.

Run locally:  uvicorn console.main:app --port 8080 --reload
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import ROOT, get_settings, load_prompt
from app.graders import online_checks, passed
from app.pipeline import SupportBot

from .cluster import Cluster
from .prom import Prometheus

log = logging.getLogger("llm_canary.console")
STATE_TTL_S = 2  # many open tabs still mean one round of queries every 2 seconds


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.prometheus = Prometheus(os.environ.get("PROMETHEUS_URL", "http://localhost:9090"))
    app.state.cluster = Cluster.from_env()
    app.state.bots = {
        p.stem: SupportBot(get_settings(), prompt=load_prompt(p), simulate_latency=False)
        for p in sorted((ROOT / "prompts").glob("*.yaml"))
    }
    app.state.cache = (0.0, None)
    app.state.lock = asyncio.Lock()
    yield
    await app.state.prometheus.aclose()
    if app.state.cluster:
        await app.state.cluster.aclose()
    for bot in app.state.bots.values():
        await bot.aclose()


app = FastAPI(title="llm-canary console", lifespan=lifespan)


async def _or_none(name: str, call):
    """One source being down must not blank the whole page."""
    try:
        return await call, None
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("%s unavailable: %r", name, exc)
        return None, f"{name} is not reachable"


async def collect(state) -> dict:
    jobs = [_or_none("Prometheus", state.prometheus.versions()), _or_none("Prometheus", state.prometheus.timeline())]
    if state.cluster:
        jobs.append(_or_none("Kubernetes", state.cluster.snapshot()))
    results = await asyncio.gather(*jobs)
    return {
        "time": int(time.time()),
        "versions": results[0][0] or [],
        "timeline": results[1][0] or [],
        "cluster": results[2][0] if state.cluster else None,
        "problems": sorted({problem for _, problem in results if problem}),
    }


@app.get("/api/state")
async def state(request: Request) -> dict:
    s = request.app.state
    async with s.lock:
        taken, cached = s.cache
        if cached is None or time.monotonic() - taken > STATE_TTL_S:
            cached = await collect(s)
            s.cache = (time.monotonic(), cached)
    return cached


@app.get("/api/prompts")
async def prompts(request: Request) -> dict:
    settings = get_settings()
    return {
        "model": "mock model" if settings.llm_provider == "mock" else settings.llm_model,
        "prompts": [{"name": n, "system": b.prompt.system} for n, b in request.app.state.bots.items()],
    }


class CompareRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    prompts: list[str] = Field(min_length=1, max_length=10)


@app.post("/api/compare")
async def compare(req: CompareRequest, request: Request) -> dict:
    bots = request.app.state.bots
    unknown = [p for p in req.prompts if p not in bots]
    if unknown:
        raise HTTPException(status_code=404, detail=f"Unknown prompt: {unknown[0]}")

    async def ask(name: str) -> dict:
        bot = bots[name]
        try:
            ans = await bot.answer(req.question)
        except Exception:
            log.exception("LLM call failed for %s", name)
            return {"prompt": name, "error": "The model did not answer. Is it running?"}
        checks = online_checks(ans.text, ans.docs, bot.prompt.max_words)
        return {
            "prompt": name,
            "answer": ans.text,
            "passed": passed(checks),
            "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks],
            "sources": [d.title for d in ans.docs],
            "tokens": ans.input_tokens + ans.output_tokens,
            "cost_usd": ans.cost_usd,
        }

    return {"question": req.question, "answers": await asyncio.gather(*(ask(p) for p in req.prompts))}


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


# Last, so it doesn't shadow the API routes above.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
