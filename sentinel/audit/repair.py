"""One repair attempt by the repair model (settings.judge_model, default openai/gpt-oss-20b on Groq).

The answering models are gpt-oss-120b and Qwen (2026-12-10). The repair model is a smaller
model rather than either answerer re-checking itself; the bigger safeguard is below.

It gets: the customer question, the same numbered sources, the answer, the
sentences that passed every check, and the exact problems found. It must return
the same JSON format as the answering models. Its output is NOT trusted: the
workflow audits it again with the same checks before anything is sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

from sentinel.audit.decision import CandidateAudit, IssueSeverity
from sentinel.generation.parsing import GeneratedAnswer, OutputFormatError, parse_answer
from sentinel.generation.prompt import Source, _format_source, _system_prompt
from sentinel.llm.base import LLMClient, LLMRequest, Usage
from sentinel.pipeline.fanout import fan_out
from sentinel.routing.types import RouteDecision

_REPAIR_RULES = """
You are now REVIEWING a draft answer that failed an automatic compliance audit.
Rewrite it so that every listed problem is fixed:
- A wrong number: replace it with the exact value from the sources, or remove it.
- A sentence no source supports: remove it, unless the sources state it in other words.
- A forbidden phrase (guarantee, prediction, personal recommendation, other banks): remove it.
Keep the verified sentences unless a problem names them. Do not add facts that are not
in the sources. If nothing correct remains, set "insufficient_info" to true and say that a
member of the team will follow up."""


@dataclass(frozen=True)
class RepairResult:
    answer: GeneratedAnswer | None
    error: str | None
    model: str
    latency_ms: float
    usage: Usage | None = None
    cached: bool = False


def build_repair_request(question: str, route: RouteDecision, sources: Sequence[Source], bank: str,
                         as_of: date, draft: CandidateAudit) -> LLMRequest:
    problems = [f"- {i.code}: {i.message}" + (f' (in: "{draft.sentences[i.sentence_index]}")'
                                               if i.sentence_index is not None
                                               and i.sentence_index < len(draft.sentences) else "")
                for i in draft.issues if i.severity in (IssueSeverity.BLOCK, IssueSeverity.REPAIR)]
    verified = "\n".join(f"- {s}" for s in draft.verified_sentences()) or "(none)"
    source_block = "\n\n".join(_format_source(s) for s in sources) or "(no sources found)"
    prompt = (f"Sources:\n\n{source_block}\n\nCustomer question:\n<<<\n{question}\n>>>\n\n"
              f"Draft answer:\n<<<\n{draft.text}\n>>>\n\nProblems found by the audit:\n"
              + "\n".join(problems) + f"\n\nSentences that passed every check:\n{verified}")
    return LLMRequest(
        prompt=prompt,
        system=_system_prompt(bank, as_of, route.requires_referral) + "\n" + _REPAIR_RULES,
        temperature=0.0,
        max_output_tokens=4096,  # reasoning model: hidden thinking counts against this
        json_output=True,
    )


async def run_repair(client: LLMClient, request: LLMRequest, sources: Sequence[Source],
                     timeout_s: float) -> RepairResult:
    [r] = await fan_out([client], request, timeout_s)  # timeout + errors-as-data, same as answering
    if not r.ok:
        return RepairResult(None, r.error or r.status.value, r.model, r.latency_ms, r.usage)
    try:
        answer, _ = parse_answer(r.text, {s.sid for s in sources})
    except OutputFormatError as exc:
        return RepairResult(None, str(exc), r.model, r.latency_ms, r.usage, r.cached)
    return RepairResult(answer, None, r.model, r.latency_ms, r.usage, r.cached)
