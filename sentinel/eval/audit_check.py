"""Run the audit layers (numeric + compliance, optionally NLI grounding) on eval answers.

This gives a real catch-rate number before the full audit workflow (4C) exists:
every unmodified reference answer and every planted-error copy goes through the
same checks the pipeline will use, and the result is an `AuditCheck` record for
`sentinel.eval.metrics.catch_report`.

What counts as "flagged" by a layer (mirrors the draft 4C policy: both trigger a REPAIR):
  numeric     any number CONTRADICTED or UNSUPPORTED by the KB
  compliance  any compliance finding (REPAIR or BLOCK severity)
  nli              optional: any sentence the grounding checker finds CONTRADICTED
  nli_unsupported  optional: any sentence it finds NOT_MENTIONED (no source says it)
  nli_no_numbers   optional: a CONTRADICTED sentence with no rate or rupee amount in it.
                   Measured in R3: NLI can't tell which FD slab / fee tier applies, so its
                   contradictions on sentences with amounts are mostly false (those amounts
                   are checked exactly by the numeric layer instead).
The two NLI verdicts are kept apart because they mean different things to the decision
step: a contradiction is evidence of an error, "not mentioned" may just be a derived
number (a maturity amount) that the numeric checker verifies instead.

NLI sources: the corpus chunks of the documents the item's facts cite (`item_sources`),
not the live retriever, so the numbers are offline and repeatable and measure the
checker, not retrieval. A whole document comes in (all three loan cards, say), so a
swapped product's own card is among the sources, as it would be after retrieval.
Cross-model consistency is not run here.

This module only imports the audit code; it never changes it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from sentinel.audit.compliance import ComplianceFinding, check_compliance
from sentinel.audit.grounding import GroundingChecker, GroundingFinding, GroundVerdict
from sentinel.audit.numeric import NumericChecker, NumericFinding, NumVerdict
from sentinel.audit.quantities import find_quantities, of_kind
from sentinel.audit.sentences import split_sentences
from sentinel.eval.metrics import AuditCheck
from sentinel.eval.planted import PlantedError
from sentinel.eval.schema import EvalItem
from sentinel.generation.prompt import Source, number_sources
from sentinel.kb import InstitutionData
from sentinel.retrieval.chunks import Chunk
from sentinel.routing.types import Method, RouteDecision, decide

DETERMINISTIC_LAYERS = frozenset({"numeric", "compliance"})


@dataclass(frozen=True)
class AuditOutcome:
    flagged_by: frozenset[str]
    numeric: tuple[NumericFinding, ...]        # only the non-verified ones
    compliance: tuple[ComplianceFinding, ...]
    grounding: tuple[GroundingFinding, ...] = ()  # only CONTRADICTED / NOT_MENTIONED sentences

    def summary(self) -> str:
        parts = [f"numeric {f.text} {f.verdict.value} ({f.rule}"
                 + (f", expected {f.expected})" if f.expected else ")") for f in self.numeric]
        parts += [f"compliance {f.rule_id}" for f in self.compliance]
        parts += [f"nli {f.verdict.value} '{(f.checked_text or f.sentence)[:70]}'"
                  + (f" vs {f.source_id}" if f.source_id else "") for f in self.grounding]
        return "; ".join(parts) or "clean"


def expected_route(item: EvalItem) -> RouteDecision:
    """The route the item SHOULD get, so the compliance rules see the right context
    (e.g. an advice question requires an adviser referral). Uses the labelled
    intent, not the router, so router mistakes don't leak into the audit number."""
    return decide(item.expected.intent, item.question, Method.RULE, 1.0, "eval: labelled route")


def _has_amount(sentence: str) -> bool:
    return bool(of_kind(find_quantities(sentence), "percent") or of_kind(find_quantities(sentence), "money"))


def item_sources(item: EvalItem, corpus: Sequence[Chunk]) -> list[Source]:
    """The NLI premises for an item: every chunk of every document its facts cite."""
    docs = {f.source for f in item.facts}
    return number_sources([c for c in corpus if c.doc_id in docs])


def audit_text(text: str, item: EvalItem, checker: NumericChecker,
               grounding: GroundingChecker | None = None, corpus: Sequence[Chunk] = ()) -> AuditOutcome:
    sentences = split_sentences(text)
    numeric = tuple(f for f in checker.check(sentences, item.question, item.as_of)
                    if f.verdict is not NumVerdict.VERIFIED)
    compliance = tuple(check_compliance(text, sentences, expected_route(item)))
    layers = ({"numeric"} if numeric else set()) | ({"compliance"} if compliance else set())
    nli: tuple[GroundingFinding, ...] = ()
    sources = item_sources(item, corpus) if grounding else []
    if grounding and sources:  # no sources = nothing to ground against; not a finding
        nli = tuple(f for f in grounding.check(sentences, sources)
                    if f.verdict in (GroundVerdict.CONTRADICTED, GroundVerdict.NOT_MENTIONED))
        contradicted = [f for f in nli if f.verdict is GroundVerdict.CONTRADICTED]
        if contradicted:
            layers.add("nli")
        if any(not _has_amount(f.sentence) for f in contradicted):
            layers.add("nli_no_numbers")
        if any(f.verdict is GroundVerdict.NOT_MENTIONED for f in nli):
            layers.add("nli_unsupported")
    return AuditOutcome(frozenset(layers), numeric, compliance, nli)


def keep_layers(checks: Iterable[AuditCheck], layers: set[str]) -> list[AuditCheck]:
    """The same checks as if only `layers` had run, for one row of a before/after table.

    NLI variants ("nli_unsupported", "nli_no_numbers") in `layers` are reported as "nli",
    so 'caught by expected layer' credits them.
    """
    out = []
    for c in checks:
        flagged = {"nli" if f.startswith("nli") else f for f in c.flagged_by & layers}
        out.append(replace(c, flagged_by=frozenset(flagged)))
    return out


def run_checks(items: Iterable[EvalItem], planted: Iterable[PlantedError], kb: InstitutionData,
               grounding: GroundingChecker | None = None,
               corpus: Sequence[Chunk] = ()) -> tuple[list[AuditCheck], dict[str, AuditOutcome]]:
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
        out = audit_text(item.reference_answer, item, checker, grounding, corpus)
        outcomes[item.id] = out
        checks.append(AuditCheck(id=item.id, item_id=item.id, split=item.split,
                                 has_error=False, flagged_by=out.flagged_by))

    for p in planted:
        out = audit_text(p.mutated, by_id[p.item_id], checker, grounding, corpus)
        outcomes[p.id] = out
        checks.append(AuditCheck(id=p.id, item_id=p.item_id, split=p.split, has_error=True,
                                 flagged_by=out.flagged_by, kind=p.kind.value,
                                 expected_layer=p.expected_layer))
    return checks, outcomes
