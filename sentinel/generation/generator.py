"""Ask both answering models in parallel and parse their structured answers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence

from sentinel.generation.parsing import GeneratedAnswer, OutputFormatError, parse_answer
from sentinel.generation.prompt import Source
from sentinel.llm.base import LLMClient, LLMRequest, Usage
from sentinel.pipeline.fanout import fan_out


class CandidateStatus(str, Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    ERROR = "error"
    INVALID = "invalid_output"


@dataclass(frozen=True)
class Candidate:
    model: str
    status: CandidateStatus
    latency_ms: float
    answer: GeneratedAnswer | None = None
    issues: list[str] = field(default_factory=list)
    error: str | None = None
    raw_text: str | None = None
    usage: Usage | None = None
    model_version: str | None = None
    cached: bool = False
    recorded_latency_ms: float | None = None

    @property
    def ok(self) -> bool:
        return self.status is CandidateStatus.OK


async def generate_candidates(clients: Sequence[LLMClient], request: LLMRequest,
                              sources: Sequence[Source], timeout_s: float) -> list[Candidate]:
    valid_ids = {s.sid for s in sources}
    results = await fan_out(clients, request, timeout_s)

    candidates = []
    for r in results:
        if not r.ok:
            status = CandidateStatus.TIMEOUT if r.status.value == "timeout" else CandidateStatus.ERROR
            candidates.append(Candidate(r.model, status, r.latency_ms, error=r.error, usage=r.usage))
            continue
        try:
            answer, issues = parse_answer(r.text, valid_ids)
        except OutputFormatError as exc:
            candidates.append(Candidate(r.model, CandidateStatus.INVALID, r.latency_ms,
                                        error=str(exc), raw_text=r.text, usage=r.usage,
                                        model_version=r.model_version, cached=r.cached))
            continue
        candidates.append(Candidate(r.model, CandidateStatus.OK, r.latency_ms,
                                    answer=answer, issues=issues, raw_text=r.text, usage=r.usage,
                                    model_version=r.model_version, cached=r.cached,
                                    recorded_latency_ms=r.recorded_latency_ms))
    return candidates
