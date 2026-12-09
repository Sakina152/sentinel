"""The request pipeline, stage by stage.

    question
      → [1] mask PII              (nothing personal leaves our system)
      → [2] route                 (answer / redirect / refuse + risk tier)
      → [3] retrieve sources      (hybrid search, only versions valid today)
      → [4] two models in parallel (structured answers with cited claims)
      → [5] audit agent           (numbers, compliance, NLI, consistency → allow / repair / flag / block)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, Sequence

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

    @property
    def canned_reply(self) -> str | None:
        return self.route.canned_reply

    @property
    def reply(self) -> str | None:
        """What the customer receives: the router's canned reply or the audited answer."""
        if self.canned_reply:
            return self.canned_reply
        return self.audit.decision.text if self.audit else None


class _Timer:
    def __init__(self) -> None:
        self.timings: dict[str, float] = {}

    def stage(self, name: str):
        timer = self

        class _Stage:
            def __enter__(self):
                self.start = time.perf_counter()

            def __exit__(self, *exc):
                timer.timings[name] = round((time.perf_counter() - self.start) * 1000, 1)

        return _Stage()


class Sentinel:
    def __init__(self, *, institution_id: str, bank_name: str, router: SupportsRoute,
                 retriever: SupportsSearch, answering_clients: Sequence[LLMClient],
                 model_timeout_s: float, top_n_sources: int = 6, auditor: SupportsAudit | None = None) -> None:
        self.institution_id = institution_id
        self.bank_name = bank_name
        self._router = router
        self._retriever = retriever
        self._clients = list(answering_clients)
        self._timeout_s = model_timeout_s
        self._top_n = top_n_sources
        self._auditor = auditor  # None = stop after generation (used by some tests and scripts)

    async def handle(self, question: str, as_of: date | None = None) -> PipelineResult:
        as_of = as_of or date.today()
        timer = _Timer()

        with timer.stage("mask"):
            masked = mask_pii(question)
        with timer.stage("route"):
            decision = await self._router.route(masked.text)

        result = PipelineResult(masked.text, masked.counts(), decision, as_of)
        if decision.action is not Action.ANSWER:
            result.timings_ms = timer.timings
            return result  # canned reply: no retrieval, no LLM call

        with timer.stage("retrieve"):
            hits = await self._retriever.search(masked.text, self.institution_id, as_of, self._top_n)
            result.sources = number_sources([h.chunk for h in hits])

        with timer.stage("generate"):
            request = build_request(masked.text, decision, result.sources, self.bank_name, as_of)
            result.candidates = await generate_candidates(self._clients, request, result.sources,
                                                          self._timeout_s)

        if self._auditor is not None:
            with timer.stage("audit"):
                result.audit = await self._auditor.run(masked.text, as_of, decision, result.sources,
                                                       result.candidates)

        result.timings_ms = timer.timings
        return result
