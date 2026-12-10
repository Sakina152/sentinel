"""The request pipeline, stage by stage.

    question
      → [1] mask PII              (nothing personal leaves our system)
      → [2] route                 (answer / redirect / refuse + risk tier)
      → [3] retrieve sources      (hybrid search, only versions valid today)
      → [4] two models in parallel (structured answers with cited claims)
      → [5] audit agent           (numbers, compliance, NLI, consistency → allow / repair / flag / block)
      → [6] audit log             (append-only record of everything above, masked)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Awaitable, Callable, Protocol, Sequence

from sentinel.audit.log import to_record
from sentinel.audit.workflow import AuditOutcome
from sentinel.generation import Candidate, Source, build_request, generate_candidates, number_sources
from sentinel.llm.base import LLMClient
from sentinel.retrieval import SearchHit
from sentinel.routing import Action, RouteDecision
from sentinel.safety import mask_pii


class SupportsSearch(Protocol):
    async def search(self, query: str, institution_id: str, as_of: date,
                     top_n: int = 5) -> list[SearchHit]: ...


class SupportsRoute(Protocol):
    async def route(self, question: str) -> RouteDecision: ...


class SupportsAuditLog(Protocol):
    async def append(self, record: dict) -> int: ...


log = logging.getLogger(__name__)


class SupportsAudit(Protocol):
    async def run(self, question: str, as_of: date, route: RouteDecision, sources: Sequence[Source],
                  candidates: Sequence[Candidate]) -> AuditOutcome: ...


@dataclass
class PipelineResult:
    question_masked: str
    pii_found: dict[str, int]
    route: RouteDecision
    as_of: date
    sources: list[Source] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    audit: AuditOutcome | None = None
    log_id: int | None = None      # row id in the audit log (None = not logged)
    log_error: str | None = None   # set when writing the audit log failed

    @property
    def canned_reply(self) -> str | None:
        return self.route.canned_reply

    @property
    def reply(self) -> str | None:
        """What the customer receives: the router's canned reply or the audited answer."""
        if self.canned_reply:
            return self.canned_reply
        return self.audit.decision.text if self.audit else None


# Optional live progress (used by the API's streaming endpoint): (stage, "start" | "done", ms or None).
Progress = Callable[[str, str, float | None], Awaitable[None]]


async def _no_progress(stage: str, status: str, ms: float | None) -> None:
    return None


class _Timer:
    def __init__(self, progress: Progress) -> None:
        self.timings: dict[str, float] = {}
        self._progress = progress

    def stage(self, name: str):
        timer = self

        class _Stage:
            async def __aenter__(self):
                await timer._progress(name, "start", None)
                self.start = time.perf_counter()

            async def __aexit__(self, *exc):
                ms = round((time.perf_counter() - self.start) * 1000, 1)
                timer.timings[name] = ms
                if exc[0] is None:
                    await timer._progress(name, "done", ms)

        return _Stage()


class Sentinel:
    def __init__(self, *, institution_id: str, bank_name: str, router: SupportsRoute,
                 retriever: SupportsSearch, answering_clients: Sequence[LLMClient],
                 model_timeout_s: float, top_n_sources: int = 6, auditor: SupportsAudit | None = None,
                 audit_log: SupportsAuditLog | None = None) -> None:
        self.institution_id = institution_id
        self.bank_name = bank_name
        self._router = router
        self._retriever = retriever
        self._clients = list(answering_clients)
        self._timeout_s = model_timeout_s
        self._top_n = top_n_sources
        self._auditor = auditor  # None = stop after generation (used by some tests and scripts)
        self._audit_log = audit_log  # None = don't persist (tests, scripts)

    @property
    def answering_clients(self) -> list[LLMClient]:
        return list(self._clients)

    @property
    def retriever(self) -> SupportsSearch:
        return self._retriever

    @property
    def top_n_sources(self) -> int:
        return self._top_n

    @property
    def model_timeout_s(self) -> float:
        return self._timeout_s

    async def handle(self, question: str, as_of: date | None = None,
                     progress: Progress | None = None) -> PipelineResult:
        as_of = as_of or date.today()
        progress = progress or _no_progress
        timer = _Timer(progress)

        async with timer.stage("mask"):
            masked = mask_pii(question)
        async with timer.stage("route"):
            decision = await self._router.route(masked.text)

        result = PipelineResult(masked.text, masked.counts(), decision, as_of)
        if decision.action is not Action.ANSWER:
            result.timings_ms = timer.timings
            await self._write_log(result, progress)
            return result  # canned reply: no retrieval, no LLM call

        async with timer.stage("retrieve"):
            hits = await self._retriever.search(masked.text, self.institution_id, as_of, self._top_n)
            result.sources = number_sources([h.chunk for h in hits])

        async with timer.stage("generate"):
            request = build_request(masked.text, decision, result.sources, self.bank_name, as_of)
            result.candidates = await generate_candidates(self._clients, request, result.sources,
                                                          self._timeout_s)

        if self._auditor is not None:
            async with timer.stage("audit"):
                result.audit = await self._auditor.run(masked.text, as_of, decision, result.sources,
                                                       result.candidates)

        result.timings_ms = timer.timings
        await self._write_log(result, progress)
        return result

    async def _write_log(self, result: PipelineResult, progress: Progress = _no_progress) -> None:
        """Persist the decision. A logging failure must not hide a safe answer from the
        customer, so it is recorded on the result and logged loudly instead of raised."""
        if self._audit_log is None:
            return
        await progress("log", "start", None)
        started = time.perf_counter()
        try:
            result.log_id = await self._audit_log.append(to_record(result, self.institution_id))
            await progress("log", "done", round((time.perf_counter() - started) * 1000, 1))
        except Exception as exc:  # noqa: BLE001 - any DB/serialisation error
            result.log_error = f"{type(exc).__name__}: {exc}"
            log.error("AUDIT LOG WRITE FAILED (answer still returned): %s", result.log_error)
