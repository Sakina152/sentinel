"""Run the deterministic audit (Step 4A: numeric + compliance) on eval answers.

This gives a real catch-rate number before the full audit workflow (4C) exists:
every unmodified reference answer and every planted-error copy goes through the
same checks the pipeline will use, and the result is an `AuditCheck` record for
`sentinel.eval.metrics.catch_report`.

What counts as "flagged" by a layer (mirrors the draft 4C policy: both trigger a REPAIR):
  numeric     any number CONTRADICTED or UNSUPPORTED by the KB
  compliance  any compliance finding (REPAIR or BLOCK severity)
NLI and cross-model consistency are not run here (4B/4C), so planted errors meant
for NLI can only be caught incidentally; the report says so.

This module only imports the audit code; it never changes it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sentinel.audit.compliance import ComplianceFinding, check_compliance
from sentinel.audit.numeric import NumericChecker, NumericFinding, NumVerdict
from sentinel.audit.sentences import split_sentences
from sentinel.eval.metrics import AuditCheck
from sentinel.eval.planted import PlantedError
from sentinel.eval.schema import EvalItem
from sentinel.kb import InstitutionData
from sentinel.routing.types import Method, RouteDecision, decide

DETERMINISTIC_LAYERS = frozenset({"numeric", "compliance"})


@dataclass(frozen=True)
class AuditOutcome:
    flagged_by: frozenset[str]
    numeric: tuple[NumericFinding, ...]        # only the non-verified ones
    compliance: tuple[ComplianceFinding, ...]

    def summary(self) -> str:
        parts = [f"numeric {f.text} {f.verdict.value} ({f.rule}"
                 + (f", expected {f.expected})" if f.expected else ")") for f in self.numeric]
        parts += [f"compliance {f.rule_id}" for f in self.compliance]
        return "; ".join(parts) or "clean"


def expected_route(item: EvalItem) -> RouteDecision:
    """The route the item SHOULD get, so the compliance rules see the right context
    (e.g. an advice question requires an adviser referral). Uses the labelled
    intent, not the router, so router mistakes don't leak into the audit number."""
    return decide(item.expected.intent, item.question, Method.RULE, 1.0, "eval: labelled route")


def audit_text(text: str, item: EvalItem, checker: NumericChecker) -> AuditOutcome:
    sentences = split_sentences(text)
    numeric = tuple(f for f in checker.check(sentences, item.question, item.as_of)
                    if f.verdict is not NumVerdict.VERIFIED)
    compliance = tuple(check_compliance(text, sentences, expected_route(item)))
    layers = ({"numeric"} if numeric else set()) | ({"compliance"} if compliance else set())
    return AuditOutcome(frozenset(layers), numeric, compliance)


def run_checks(items: Iterable[EvalItem], planted: Iterable[PlantedError],
               kb: InstitutionData) -> tuple[list[AuditCheck], dict[str, AuditOutcome]]:
    """Audit every reference answer (has_error=False) and every planted copy (has_error=True).

    Returns the records for `catch_report` plus each outcome by check id (for listing misses).
    """
    checker = NumericChecker(kb)
    by_id = {i.id: i for i in items}
    checks: list[AuditCheck] = []
    outcomes: dict[str, AuditOutcome] = {}

    for item in by_id.values():
        if not item.reference_answer:
            continue
        out = audit_text(item.reference_answer, item, checker)
        outcomes[item.id] = out
        checks.append(AuditCheck(id=item.id, item_id=item.id, split=item.split,
                                 has_error=False, flagged_by=out.flagged_by))

    for p in planted:
        out = audit_text(p.mutated, by_id[p.item_id], checker)
        outcomes[p.id] = out
        checks.append(AuditCheck(id=p.id, item_id=p.item_id, split=p.split, has_error=True,
                                 flagged_by=out.flagged_by, kind=p.kind.value,
                                 expected_layer=p.expected_layer))
    return checks, outcomes
