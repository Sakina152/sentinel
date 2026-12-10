"""FastAPI app: the HTTP face of Sentinel for the web UI. Contract: docs/api/CONTRACT.md.

Run locally:  .venv/Scripts/python -m uvicorn sentinel.api.app:app --port 8000
Everything the API returns is already PII-masked (the pipeline only ever sees masked text,
and the audit record masks every text field again).

`create_app(open_services)` takes the dependency factory as a parameter, so the tests run the
real routes against fakes (no models, no database).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Literal, Protocol

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from sentinel.audit.log import to_record
from sentinel.config import Settings, get_settings

log = logging.getLogger(__name__)

EVAL_SUMMARY = Path(__file__).with_name("eval_summary.json")


# ---------------------------------------------------------------- dependencies

class SupportsHandle(Protocol):
    institution_id: str

    async def handle(self, question: str, as_of: date | None = None, progress=None): ...


@dataclass
class Services:
    """Everything the routes need. Built once at startup by `open_services`."""
    sentinel: SupportsHandle
    log: Any        # AuditLogStore-like: get, summaries, stats
    reviews: Any    # ReviewStore-like: add, for_log
    institution: dict
    documents: list[dict]
    health: Callable[[], Any]  # async () -> dict
    eval_summary: dict = field(default_factory=dict)


# ---------------------------------------------------------------- request bodies

class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    as_of: date | None = None


class ReviewBody(BaseModel):
    verdict: Literal["approve", "reject"]
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------- free-tier protection

class RateLimiter:
    """Sliding one-minute window per client + a daily cap for everyone (one shared free quota)."""

    def __init__(self, per_minute: int, per_day: int, clock: Callable[[], float] = time.time) -> None:
        self.per_minute, self.per_day, self._clock = per_minute, per_day, clock
        self._recent: dict[str, deque[float]] = defaultdict(deque)
        self._day, self._day_count = None, 0

    def check(self, client: str) -> str | None:
        """None = allowed (and counted); otherwise the reason it was refused."""
        now = self._clock()
        today = datetime.fromtimestamp(now, timezone.utc).date()
        if today != self._day:
            self._day, self._day_count = today, 0
        if self._day_count >= self.per_day:
            return "The demo's daily free-tier budget is used up. Please try again tomorrow."
        window = self._recent[client]
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= self.per_minute:
            return "Too many questions in a minute (free-tier limit). Please wait a moment."
        window.append(now)
        self._day_count += 1
        return None


# ---------------------------------------------------------------- helpers

def result_json(result, institution_id: str) -> dict:
    record = to_record(result, institution_id)
    record["log_id"] = result.log_id
    record["log_error"] = result.log_error
    return jsonable_encoder(record)


def stored_json(row: dict) -> dict:
    row = dict(row)
    row["log_id"] = row.pop("id")
    return jsonable_encoder(row)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"


def _client(request: Request) -> str:
    # Behind a proxy (HF Spaces, Vercel) the real client is the first X-Forwarded-For entry.
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


# ---------------------------------------------------------------- the app

def create_app(open_services: Callable[[Settings], Any], settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    limiter = RateLimiter(settings.ask_per_minute, settings.ask_daily_limit)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_services(settings) as services:
            app.state.services = services
            yield

    app = FastAPI(title="Sentinel API", version="1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.allowed_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return JSONResponse({"detail": f"{where}: {first.get('msg', 'invalid input')}"}, status_code=400)

    def services(request: Request) -> Services:
        return request.app.state.services

    def admit(request: Request) -> None:
        refused = limiter.check(_client(request))
        if refused:
            raise HTTPException(429, refused)

    @app.get("/api/health")
    async def health(request: Request):
        return await services(request).health()

    @app.post("/api/ask")
    async def ask(body: AskBody, request: Request):
        admit(request)
        svc = services(request)
        try:
            result = await svc.sentinel.handle(body.question, body.as_of)
        except Exception as exc:  # noqa: BLE001 - DB / embedder / NLI failure
            log.exception("ask failed")
            raise HTTPException(503, f"The assistant is temporarily unavailable ({type(exc).__name__}).") from exc
        return result_json(result, svc.sentinel.institution_id)

    @app.post("/api/ask/stream")
    async def ask_stream(body: AskBody, request: Request):
        admit(request)
        svc = services(request)
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def progress(stage: str, status: str, ms: float | None) -> None:
            await queue.put(_sse("stage", {"stage": stage, "status": status, "ms": ms}))

        async def run() -> None:
            try:
                result = await svc.sentinel.handle(body.question, body.as_of, progress=progress)
                await queue.put(_sse("result", result_json(result, svc.sentinel.institution_id)))
            except Exception as exc:  # noqa: BLE001
                log.exception("ask/stream failed")
                await queue.put(_sse("error", {"message": f"The assistant is temporarily unavailable "
                                                          f"({type(exc).__name__})."}))
            finally:
                await queue.put(None)

        async def events() -> AsyncIterator[str]:
            task = asyncio.create_task(run())
            try:
                while (item := await queue.get()) is not None:
                    yield item
            finally:
                await task  # let the pipeline finish (and log) even if the client went away

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/log")
    async def log_list(request: Request, limit: int = Query(20, ge=1, le=200), needs_review: bool = False,
                       action: str | None = Query(None, max_length=30)):
        rows = await services(request).log.summaries(limit=limit, needs_review=needs_review, action=action)
        return jsonable_encoder({"items": rows})

    @app.get("/api/log/{log_id}")
    async def log_detail(log_id: int, request: Request):
        svc = services(request)
        row = await svc.log.get(log_id)
        if row is None:
            raise HTTPException(404, f"no audit-log row {log_id}")
        out = stored_json(row)
        out["reviews"] = jsonable_encoder(await svc.reviews.for_log(log_id))
        return out

    @app.get("/api/reviews")
    async def review_queue(request: Request, limit: int = Query(50, ge=1, le=200)):
        rows = await services(request).log.summaries(limit=limit, needs_review=True, unreviewed_only=True)
        return jsonable_encoder({"items": rows})

    @app.post("/api/reviews/{log_id}")
    async def add_review(log_id: int, body: ReviewBody, request: Request):
        svc = services(request)
        if await svc.log.get(log_id) is None:
            raise HTTPException(404, f"no audit-log row {log_id}")
        return jsonable_encoder(await svc.reviews.add(log_id, body.verdict, body.reviewer, body.note))

    @app.get("/api/metrics")
    async def metrics(request: Request):
        svc = services(request)
        return jsonable_encoder({"eval": svc.eval_summary, "live": await svc.log.stats()})

    @app.get("/api/kb")
    async def kb(request: Request):
        svc = services(request)
        return {"institution": svc.institution, "documents": svc.documents}

    return app


# ---------------------------------------------------------------- real wiring

_CARD_TITLES = {"fd_rates": "Fixed Deposit Interest Rates", "loans": "Loan Rates and Charges",
                "credit_cards": "Credit Card Charges", "mutual_funds": "Mutual Fund Schemes"}


def kb_documents(data, regulations) -> list[dict]:
    """Every document version in the knowledge base. `family` groups the versions of one document;
    newest version first within a family. A rate card covers several products: they are its sections."""
    from sentinel.retrieval.chunks import build_corpus

    docs: dict[str, dict] = {}
    for c in build_corpus(data, regulations):
        doc_type = getattr(c.doc_type, "value", str(c.doc_type))
        if doc_type == "product_data":  # doc_id "lumora_bank:loans:LOANS-2026-04"
            _, kind, version = c.doc_id.split(":")
            family, title, section = kind, _CARD_TITLES.get(kind, kind.replace("_", " ").title()), c.title
        else:
            family, version, title, section = c.doc_id, c.doc_id, c.title, c.section
        d = docs.setdefault(c.doc_id, {
            "doc_id": c.doc_id, "family": family, "version": version, "title": title, "doc_type": doc_type,
            "effective_from": c.effective_from.isoformat(),
            "effective_to": c.effective_to.isoformat() if c.effective_to else None, "sections": []})
        if section and section not in d["sections"]:
            d["sections"].append(section)
    out = sorted(docs.values(), key=lambda d: d["effective_from"], reverse=True)
    return sorted(out, key=lambda d: (d["doc_type"] != "product_data", d["doc_type"], d["title"]))


@asynccontextmanager
async def open_real_services(settings: Settings) -> AsyncIterator[Services]:
    from sentinel.audit.log import AuditLogStore, ReviewStore
    from sentinel.db import connect
    from sentinel.factory import DATA, open_sentinel
    from sentinel.kb import load_institution, load_regulations

    institution_id = "lumora_bank"
    data = load_institution(DATA / "institutions" / institution_id)
    documents = kb_documents(data, load_regulations(DATA / "regulations"))
    conn = await connect(settings.supabase_db_url)
    try:
        log_store, review_store = AuditLogStore(conn), ReviewStore(conn)
        await log_store.migrate()
        await review_store.migrate()
        async with open_sentinel(settings, institution_id, audit=True, conn=conn) as sentinel:
            inst = data.institution

            async def health() -> dict:
                try:
                    await conn.execute("select 1")
                    db_ok = True
                except Exception:  # noqa: BLE001
                    db_ok = False
                answer = [f"groq:{settings.groq_model}",
                          f"gemini:{settings.gemini_model}" if settings.second_provider == "gemini"
                          else f"groq:{settings.second_groq_model}"]
                return {"status": "ok" if db_ok else "degraded", "nli": True, "db": db_ok,
                        "models": {"answer": answer, "repair": f"groq:{settings.judge_model}",
                                   "router_fallback": f"groq:{settings.router_fallback_model}"},
                        "institution": inst.id}

            yield Services(
                sentinel=sentinel, log=log_store, reviews=review_store,
                institution={"id": inst.id, "name": inst.name, "fictional": inst.fictional,
                             "regulators": inst.regulators},
                documents=documents, health=health,
                eval_summary=json.loads(EVAL_SUMMARY.read_text(encoding="utf-8")),
            )
    finally:
        await conn.close()


def __getattr__(name: str):
    # `uvicorn sentinel.api.app:app` builds the real app lazily, so importing this module
    # (e.g. in tests) never needs keys, a database or the NLI model.
    if name == "app":
        return create_app(open_real_services)
    raise AttributeError(name)
