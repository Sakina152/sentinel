"""The audit agent: a LangGraph state machine over the two candidate answers.

            ┌────────┐   ┌─────────┐   no usable answer ─────────────► no_answer ─► END
  START ──► │ audit  │─► │ compare │─┬ best answer is clean ─────────► finalize ──► END
            └────────┘   └─────────┘ └ best answer has a problem ────► repair ──► after_repair ─► END
                                                                     (qwen rewrites, then the
                                                                      SAME checks run again)

- audit:        numeric + compliance + NLI grounding on each answer (in threads:
                NLI is CPU work, so it must not block the event loop)
- compare:      consistency between the two models (same values for the same rule?)
- finalize:     code fixes (disclaimer, "subject to change"), review level
- repair:       one rewrite by an independent model, then a full re-audit
- after_repair: clean -> REPAIR; blocking rule left -> BLOCK; facts still wrong -> FLAG

Why a graph and not if/else: each step is a named node with typed state, the
branches are explicit and testable, and every run leaves a step-by-step trace
(node, time, outcome) for the audit log and the live UI.
"""

from __future__ import annotations

import asyncio
import operator
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Sequence, TypedDict

from langgraph.graph import END, START, StateGraph

from sentinel.audit.compliance import check_compliance
from sentinel.audit.decision import (CandidateAudit, Consistency, Decision, IssueSeverity, after_repair, choose,
                                     classify, compare, finalize, no_answer)
from sentinel.audit.grounding import GroundingChecker, GroundVerdict
from sentinel.audit.numeric import NumericChecker
from sentinel.audit.repair import RepairResult, build_repair_request, run_repair
from sentinel.audit.sentences import split_sentences
from sentinel.generation import Candidate, Source
from sentinel.llm.base import LLMClient
from sentinel.routing.types import RouteDecision


class AuditState(TypedDict, total=False):
    question: str
    as_of: date
    route: RouteDecision
    sources: list[Source]
    candidates: list[Candidate]
    audits: list[CandidateAudit]
    errors: list[str]
    consistency: Consistency
    chosen: CandidateAudit | None
    repair: RepairResult | None
    repaired: CandidateAudit | None
    decision: Decision
    trace: Annotated[list[dict], operator.add]  # each node appends its own step


@dataclass
class AuditOutcome:
    decision: Decision
    audits: list[CandidateAudit]
    consistency: Consistency
    chosen_model: str | None
    repair: RepairResult | None = None
    repaired: CandidateAudit | None = None
    trace: list[dict] = field(default_factory=list)


def _step(name: str, start: float, **info) -> list[dict]:
    return [{"step": name, "ms": round((time.perf_counter() - start) * 1000, 1), **info}]


class AuditWorkflow:
    def __init__(self, *, numeric: NumericChecker, grounding: GroundingChecker, judge: LLMClient,
                 bank_name: str, judge_timeout_s: float) -> None:
        self.numeric = numeric
        self.grounding = grounding
        self.judge = judge
        self.bank_name = bank_name
        self.judge_timeout_s = judge_timeout_s
        self.graph = self._build()

    # ---------- the checks (shared by first audit and re-audit) ----------

    def audit_text(self, model: str, text: str, question: str, as_of: date, route: RouteDecision,
                   sources: Sequence[Source], insufficient: bool = False) -> CandidateAudit:
        sentences = split_sentences(text)
        numeric = self.numeric.check(sentences, question, as_of)
        compliance = check_compliance(text, sentences, route)
        grounding = self.grounding.check(sentences, sources)
        # Nothing checkable (every sentence is boilerplate / "I don't have that information")
        # counts as a non-answer too, even if the model didn't set its insufficient_info flag.
        empty = not numeric and all(g.verdict is GroundVerdict.SKIPPED for g in grounding)
        return CandidateAudit(model, text, sentences, numeric, compliance, grounding,
                              classify(sentences, numeric, compliance, grounding), insufficient or empty)

    # ---------- nodes ----------

    async def _audit(self, s: AuditState) -> dict:
        start = time.perf_counter()
        ok = [c for c in s["candidates"] if c.ok]
        errors = [f"{c.model}: {c.status.value} {c.error or ''}".strip() for c in s["candidates"] if not c.ok]
        audits = list(await asyncio.gather(*(
            asyncio.to_thread(self.audit_text, c.model, c.answer.answer, s["question"], s["as_of"],
                              s["route"], s["sources"], c.answer.insufficient_info) for c in ok)))
        summary = {a.model: {sev.value: a.count(sev) for sev in IssueSeverity if a.count(sev)} for a in audits}
        return {"audits": audits, "errors": errors, "trace": _step("audit", start, issues=summary, failed=errors)}

    async def _compare(self, s: AuditState) -> dict:
        start = time.perf_counter()
        consistency = compare(s["audits"])
        chosen = choose(s["audits"])
        return {"consistency": consistency, "chosen": chosen,
                "trace": _step("compare", start, agree=consistency.agree, conflict=consistency.conflict,
                               chosen=chosen.model if chosen else None)}

    @staticmethod
    def _next(s: AuditState) -> str:
        if s.get("chosen") is None:
            return "no_answer"
        return "repair" if s["chosen"].needs_repair else "finalize"

    async def _no_answer(self, s: AuditState) -> dict:
        start = time.perf_counter()
        decision = no_answer(s.get("errors", []))
        return {"decision": decision, "trace": _step("no_answer", start, action=decision.action.value)}

    async def _finalize(self, s: AuditState) -> dict:
        start = time.perf_counter()
        decision = finalize(s["chosen"], repaired=False, single_model=len(s["audits"]) < 2,
                            consistency=s["consistency"])
        return {"decision": decision, "trace": _step("finalize", start, action=decision.action.value,
                                                     fixes=decision.fixes_applied, review=decision.review.value)}

    async def _repair(self, s: AuditState) -> dict:
        start = time.perf_counter()
        request = build_repair_request(s["question"], s["route"], s["sources"], self.bank_name,
                                       s["as_of"], s["chosen"])
        result = await run_repair(self.judge, request, s["sources"], self.judge_timeout_s)
        repaired = None
        if result.answer is not None:
            repaired = await asyncio.to_thread(self.audit_text, f"repair:{result.model}", result.answer.answer,
                                               s["question"], s["as_of"], s["route"], s["sources"])
        return {"repair": result, "repaired": repaired,
                "trace": _step("repair", start, model=result.model, error=result.error,
                               still_failing=repaired.needs_repair if repaired else None)}

    async def _after_repair(self, s: AuditState) -> dict:
        start = time.perf_counter()
        decision = after_repair(s["chosen"], s.get("repaired"), s["repair"].error,
                                single_model=len(s["audits"]) < 2, consistency=s["consistency"])
        return {"decision": decision, "trace": _step("after_repair", start, action=decision.action.value,
                                                     review=decision.review.value)}

    def _build(self):
        g = StateGraph(AuditState)
        g.add_node("audit", self._audit)
        g.add_node("compare", self._compare)
        g.add_node("no_answer", self._no_answer)
        g.add_node("finalize", self._finalize)
        g.add_node("repair", self._repair)
        g.add_node("after_repair", self._after_repair)
        g.add_edge(START, "audit")
        g.add_edge("audit", "compare")
        g.add_conditional_edges("compare", self._next, ["no_answer", "finalize", "repair"])
        g.add_edge("repair", "after_repair")
        for node in ("no_answer", "finalize", "after_repair"):
            g.add_edge(node, END)
        return g.compile()

    # ---------- entry point ----------

    async def run(self, question: str, as_of: date, route: RouteDecision, sources: Sequence[Source],
                  candidates: Sequence[Candidate]) -> AuditOutcome:
        state = await self.graph.ainvoke({"question": question, "as_of": as_of, "route": route,
                                          "sources": list(sources), "candidates": list(candidates),
                                          "trace": []})
        chosen = state.get("chosen")
        return AuditOutcome(state["decision"], state.get("audits", []), state["consistency"],
                            chosen.model if chosen else None, state.get("repair"), state.get("repaired"),
                            state.get("trace", []))
