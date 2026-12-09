"""Turn the three checkers' findings into one decision per question.

Pure functions, no I/O: the LangGraph workflow (workflow.py) calls them, and
every rule here is unit-tested on its own.

Each finding becomes an Issue with a severity that says what to DO about it:

  BLOCK     a blocking compliance rule (guarantee, return prediction, personal
            advice, other banks, PII). Try one repair; if it's still there, BLOCK.
  REPAIR    a wrong or unsupported fact: number CONTRADICTED / UNSUPPORTED, or a
            sentence the sources contradict / don't mention. Needs one LLM rewrite.
  CODE_FIX  fixable by code, no LLM: missing SEBI disclaimer, missing
            "subject to change", missing adviser referral.
  FLAG      keep the answer, but log it for a human to sample (low priority).

Policy (approved by the user on 2026-12-09):
- NLI says CONTRADICTED but every number in that sentence is VERIFIED by the
  exact calculators -> FLAG only. The small NLI model can't do tier lookups
  ("you owe Rs 3,000, so the fee is Rs 500" is correct but looked contradicted).
- Auto-repair ONCE, re-audit, then: clean -> answer; blocking rule left -> BLOCK;
  facts still wrong -> FLAG with a safe partial answer (verified sentences only).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum

from sentinel.audit.compliance import ComplianceFinding, Severity
from sentinel.audit.grounding import GroundingFinding, GroundVerdict
from sentinel.audit.numeric import NumericFinding, NumVerdict
from sentinel.generation.prompt import MF_DISCLAIMER


class Layer(str, Enum):
    NUMERIC = "numeric"
    COMPLIANCE = "compliance"
    NLI = "nli"
    CONSISTENCY = "consistency"


class IssueSeverity(str, Enum):
    BLOCK = "block"
    REPAIR = "repair"
    CODE_FIX = "code_fix"
    FLAG = "flag"


class Action(str, Enum):
    ALLOW = "allow"      # original answer (possibly with code fixes)
    REPAIR = "repair"    # a repaired answer passed the re-audit
    FLAG = "flag"        # safe partial answer + human review queue
    BLOCK = "block"      # nothing safe to send: fallback message + human review


class Review(str, Enum):
    NONE = "none"
    LOW = "low"      # sample it
    HIGH = "high"    # a human must look


@dataclass(frozen=True)
class Issue:
    layer: Layer
    severity: IssueSeverity
    code: str
    message: str
    sentence_index: int | None = None
    evidence: str | None = None


CODE_FIXABLE = {"MF_DISCLAIMER", "RATES_SUBJECT_TO_CHANGE", "ADVISER_REFERRAL"}
SUBJECT_TO_CHANGE_NOTE = "Rates and fees are subject to change."
ADVISER_NOTE = ("For advice on your personal situation, please consult a "
                "SEBI-registered investment adviser.")
FALLBACK_REPLY = ("I'm sorry, I can't give you a reliable answer to this right now. "
                  "A member of our team will review your question, or you can visit any branch.")
PARTIAL_NOTE = "A member of our team will review your question and follow up with the rest."

_ORDER = {IssueSeverity.BLOCK: 0, IssueSeverity.REPAIR: 1, IssueSeverity.CODE_FIX: 2, IssueSeverity.FLAG: 3}


@dataclass
class CandidateAudit:
    model: str
    text: str
    sentences: list[str]
    numeric: list[NumericFinding] = field(default_factory=list)
    compliance: list[ComplianceFinding] = field(default_factory=list)
    grounding: list[GroundingFinding] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    insufficient: bool = False  # "I don't have that information": nothing to check, nothing useful

    def count(self, severity: IssueSeverity) -> int:
        return sum(i.severity is severity for i in self.issues)

    @property
    def needs_repair(self) -> bool:
        return any(i.severity in (IssueSeverity.BLOCK, IssueSeverity.REPAIR) for i in self.issues)

    @property
    def supported(self) -> int:
        return sum(g.verdict is GroundVerdict.SUPPORTED for g in self.grounding)

    def rank_key(self) -> tuple:
        """Lower is better: no blocking rule, then a REAL answer, then fewer wrong facts, ...

        "I don't have that information" has zero issues, so ranking by issues alone chose it over
        a correct EMI answer with one unsupported hedge sentence (real run, 2026-12-09). A real
        answer with a fixable problem now wins and goes to repair, which keeps its verified parts.
        """
        return (self.count(IssueSeverity.BLOCK), self.insufficient, self.count(IssueSeverity.REPAIR),
                self.count(IssueSeverity.CODE_FIX), self.count(IssueSeverity.FLAG), -self.supported)

    def verified_sentences(self) -> list[str]:
        """Sentences with no BLOCK/REPAIR issue: safe to reuse in a partial answer or a repair."""
        bad = {i.sentence_index for i in self.issues
               if i.severity in (IssueSeverity.BLOCK, IssueSeverity.REPAIR) and i.sentence_index is not None}
        return [s for k, s in enumerate(self.sentences) if k not in bad]


def _sentence_of(evidence: str | None, sentences: list[str]) -> int | None:
    if not evidence:
        return None
    for k, s in enumerate(sentences):
        if evidence in s or s in evidence:
            return k
    return None


def classify(sentences: list[str], numeric: list[NumericFinding], compliance: list[ComplianceFinding],
             grounding: list[GroundingFinding]) -> list[Issue]:
    issues: list[Issue] = []
    nums_by_sentence: dict[int, list[NumericFinding]] = {}
    for f in numeric:
        nums_by_sentence.setdefault(f.sentence_index, []).append(f)
        if f.verdict is NumVerdict.CONTRADICTED:
            issues.append(Issue(Layer.NUMERIC, IssueSeverity.REPAIR, "NUM_CONTRADICTED",
                                f"{f.text} is wrong (expected {f.expected})", f.sentence_index, f.text))
        elif f.verdict is NumVerdict.UNSUPPORTED:
            issues.append(Issue(Layer.NUMERIC, IssueSeverity.REPAIR, "NUM_UNSUPPORTED",
                                f"{f.text} is not backed by the rate cards", f.sentence_index, f.text))

    for c in compliance:
        if c.severity is Severity.BLOCK:
            sev = IssueSeverity.BLOCK
        elif c.severity is Severity.REPAIR:
            sev = IssueSeverity.CODE_FIX if c.rule_id in CODE_FIXABLE else IssueSeverity.REPAIR
        else:
            sev = IssueSeverity.FLAG
        issues.append(Issue(Layer.COMPLIANCE, sev, c.rule_id, c.message,
                            _sentence_of(c.evidence, sentences), c.evidence))

    for g in grounding:
        nums = nums_by_sentence.get(g.index, [])
        numbers_verified = bool(nums) and all(n.verdict is NumVerdict.VERIFIED for n in nums)
        if g.verdict is GroundVerdict.CONTRADICTED:
            if numbers_verified:  # user's policy: trust the exact calculators, flag for sampling
                issues.append(Issue(Layer.NLI, IssueSeverity.FLAG, "NLI_CONTRADICTED_NUMBERS_VERIFIED",
                                    "NLI saw a contradiction but every number is verified", g.index, g.evidence))
            else:
                issues.append(Issue(Layer.NLI, IssueSeverity.REPAIR, "NLI_CONTRADICTED",
                                    f"contradicted by source {g.source_id}", g.index, g.evidence))
        elif g.verdict is GroundVerdict.NOT_MENTIONED and not numbers_verified:
            # A derived number the calculators verified (e.g. an EMI) is fine without a source sentence.
            issues.append(Issue(Layer.NLI, IssueSeverity.REPAIR, "NLI_NOT_MENTIONED",
                                "no source supports this sentence", g.index, None))
    return sorted(issues, key=lambda i: (_ORDER[i.severity], i.sentence_index or 0))


# ---------- consistency between the two models ----------

@dataclass(frozen=True)
class Consistency:
    """Do the two models state the same numbers? Compared per kind (percent, money, ...).

    agree     same set of values
    conflict  each states a value the other doesn't (e.g. 11.25% vs 12.25%)
    only_one  one answer adds details the other doesn't contradict (e.g. also mentions GST 18%),
              or only one answer has numbers of that kind
    (Grouping by the checker's rule id was tried first: every rate-card number shares one
    generic rule, so a real 11.25% vs 12.25% disagreement looked like agreement.)
    """
    agree: list[str]
    conflict: list[str]
    only_one: list[str]
    compared: bool        # False when fewer than two answers were available

    @property
    def agreement(self) -> float | None:
        both = len(self.agree) + len(self.conflict)
        return len(self.agree) / both if both else None


def _value(text: str) -> Decimal | None:
    digits = re.sub(r"[^\d.]", "", text).strip(".")
    try:
        return Decimal(digits) if digits else None
    except InvalidOperation:
        return None


def _values_by_kind(audit: CandidateAudit) -> dict[str, set[Decimal]]:
    out: dict[str, set[Decimal]] = {}
    for f in audit.numeric:
        v = _value(f.text)
        if v is not None:
            out.setdefault(f.kind, set()).add(v.normalize())
    return out


def compare(audits: list[CandidateAudit]) -> Consistency:
    if len(audits) < 2:
        return Consistency([], [], [], compared=False)
    a, b = _values_by_kind(audits[0]), _values_by_kind(audits[1])
    agree, conflict, only_one = [], [], sorted(a.keys() ^ b.keys())
    for kind in sorted(a.keys() & b.keys()):
        if a[kind] == b[kind]:
            agree.append(kind)
        elif a[kind] <= b[kind] or b[kind] <= a[kind]:
            only_one.append(kind)
        else:
            conflict.append(kind)
    return Consistency(agree, conflict, sorted(only_one), compared=True)


# ---------- choosing, fixing, deciding ----------

def choose(audits: list[CandidateAudit]) -> CandidateAudit | None:
    """The candidate with the fewest problems (stable: on a tie the first model wins)."""
    return min(audits, key=lambda a: a.rank_key()) if audits else None


def apply_code_fixes(text: str, issues: list[Issue]) -> tuple[str, list[str]]:
    """Append the missing standard sentences. Returns the new text and the rule ids fixed."""
    fixed: list[str] = []
    codes = {i.code for i in issues if i.severity is IssueSeverity.CODE_FIX}
    additions = []
    if "RATES_SUBJECT_TO_CHANGE" in codes:
        additions.append(SUBJECT_TO_CHANGE_NOTE)
        fixed.append("RATES_SUBJECT_TO_CHANGE")
    if "ADVISER_REFERRAL" in codes:
        additions.append(ADVISER_NOTE)
        fixed.append("ADVISER_REFERRAL")
    if "MF_DISCLAIMER" in codes:
        additions.append(MF_DISCLAIMER)  # SEBI wants it at the end
        fixed.append("MF_DISCLAIMER")
    if not additions:
        return text, []
    base = text.rstrip()
    if base and base[-1] not in ".!?":
        base += "."
    return " ".join([base, *additions]), fixed


def safe_partial(audit: CandidateAudit | None) -> str | None:
    """Verified sentences only, plus a note that a human will follow up. None if nothing is left."""
    if audit is None:
        return None
    kept = audit.verified_sentences()
    if not kept:
        return None
    text, _ = apply_code_fixes(" ".join(kept), audit.issues)
    return f"{text} {PARTIAL_NOTE}"


@dataclass(frozen=True)
class Decision:
    action: Action
    text: str                      # what the customer receives
    model: str | None              # whose answer it is based on
    review: Review
    reasons: list[str]
    fixes_applied: list[str] = field(default_factory=list)


def finalize(audit: CandidateAudit, repaired: bool, single_model: bool, consistency: Consistency) -> Decision:
    """For an answer with no BLOCK/REPAIR issues left: apply code fixes and pick the review level."""
    text, fixes = apply_code_fixes(audit.text, audit.issues)
    reasons = [f"{i.code}: {i.message}" for i in audit.issues if i.severity is IssueSeverity.FLAG]
    if single_model:
        reasons.append("only one model answered: no cross-check")
    if consistency.conflict:
        reasons.append(f"models disagreed on {', '.join(consistency.conflict)}")
    review = Review.LOW if reasons else Review.NONE
    return Decision(Action.REPAIR if repaired else Action.ALLOW, text, audit.model, review,
                    reasons or ["all checks passed"], fixes)


def after_repair(original: CandidateAudit, repaired: CandidateAudit | None, repair_error: str | None,
                 single_model: bool, consistency: Consistency) -> Decision:
    """Decide once the single repair attempt is done (re-audited)."""
    if repaired is not None and not repaired.needs_repair:
        return finalize(repaired, True, single_model, consistency)
    remaining = repaired if repaired is not None else original
    problems = [f"{i.code}: {i.message}" for i in remaining.issues
                if i.severity in (IssueSeverity.BLOCK, IssueSeverity.REPAIR)]
    if repair_error:
        problems.insert(0, f"repair failed: {repair_error}")
    if any(i.severity is IssueSeverity.BLOCK for i in remaining.issues):
        return Decision(Action.BLOCK, FALLBACK_REPLY, remaining.model, Review.HIGH, problems)
    partial = safe_partial(remaining) or safe_partial(original)
    return Decision(Action.FLAG, partial or FALLBACK_REPLY, remaining.model, Review.HIGH, problems)


def no_answer(errors: list[str]) -> Decision:
    return Decision(Action.FLAG, FALLBACK_REPLY, None, Review.HIGH,
                    ["no model returned a usable answer", *errors])
