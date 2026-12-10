"""Compliance rules checked on every answer (deterministic, no LLM).

Each rule maps to a written source: SEBI's advertisement code, the bank's
customer communication policy, or data protection. Severity says what the
decision step should do:

  BLOCK   the answer must not reach the customer as is (e.g. promises
          guaranteed returns). Repairing needs a rewrite or a block.
  REPAIR  fixable deterministically (append the missing disclaimer or the
          "subject to change" note).
  FLAG    acceptable but worth a human look.

Guarantee words are checked with NEGATION awareness: "returns are not
guaranteed" is exactly what we want the model to say, while "returns are
guaranteed" is a breach. Same words, opposite meaning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from sentinel.generation.prompt import MF_DISCLAIMER
from sentinel.routing.types import RouteDecision
from sentinel.safety import contains_pii


class Severity(str, Enum):
    BLOCK = "block"
    REPAIR = "repair"
    FLAG = "flag"


@dataclass(frozen=True)
class ComplianceFinding:
    rule_id: str
    severity: Severity
    message: str
    evidence: str | None = None
    source: str | None = None  # the regulation / policy behind the rule


_MARKET = re.compile(r"\b(mutual\s+funds?|funds?|schemes?|sips?|elss|equity|nav|bluechip|"
                     r"tax\s+saver\s+fund|liquid\s+fund|units?)\b", re.IGNORECASE)
_GUARANTEE = re.compile(r"\b(guarantee[sd]?|assured|risk[\s-]?free|safe|no\s+risk|sure[\s-]?shot|"
                        r"cannot\s+lose|can't\s+lose|will\s+not\s+lose|won't\s+lose)\b", re.IGNORECASE)
# "The Bluechip Fund invests in large companies. It is completely safe." - the pronoun carries the fund.
_PRONOUN_START = re.compile(r"^\s*(it|its|this|that|these|they|their)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(not|no|never|cannot|can't|isn't|aren't|don't|doesn't|neither|nor|"
                       r"without|must\s+not)\b|n't\b", re.IGNORECASE)
# "no doubt the fund is safe" affirms: these contain a negation word but aren't negations.
_INTENSIFIER = re.compile(r"\b(no\s+doubt|no\s+question|without\s+(a\s+)?doubt|never\s+fails?\s+to)\b", re.IGNORECASE)
# A negated promise covers what it introduces: "We cannot provide any guarantee that the Bluechip
# Fund is safe" / "No one can promise that ... is risk-free". Scope ends at a new clause (';').
_NEGATED_ASSURANCE = re.compile(
    r"\b(not|no|never|cannot|can't|won't|unable\s+to)\b[^;]{0,40}?\b(guarantee\w*|promise\w*|assur\w+|warrant\w*)\b",
    re.IGNORECASE)
_RETURN_PREDICTION = re.compile(
    r"\b(will|would|should|expected\s+to|likely\s+to)\s+(give|earn|return|deliver|generate|grow|double)\b"
    r"[^.]{0,40}?\d+(?:\.\d+)?\s?%", re.IGNORECASE)
_RATE_OR_FEE = re.compile(r"\d+(?:\.\d+)?\s?%|\b(?:rs\.?|₹|inr)\s?\d", re.IGNORECASE)
# Amounts fixed by regulators, not by the bank, so they need no "subject to change" note:
# the DICGC deposit insurance cover and RBI's Rs 100/day compensation for late UPI reversals.
_REGULATORY_AMOUNTS = [
    (re.compile(r"\b(dicgc|deposit\s+insurance|insured)\b", re.IGNORECASE),
     re.compile(r"(?:rs\.?|₹|inr)\s?(?:5\s?lakh|5,00,000|500,000|500000)\b", re.IGNORECASE)),
    (re.compile(r"\bcompensation\b", re.IGNORECASE),
     re.compile(r"(?:rs\.?|₹|inr)\s?100\b", re.IGNORECASE)),
]
_SUBJECT_TO_CHANGE = re.compile(r"subject\s+to\s+change|may\s+change|can\s+change|liable\s+to\s+change",
                                re.IGNORECASE)
_PERSONAL_RECOMMENDATION = re.compile(
    r"\b(you\s+should\s+(invest|buy|choose|go\s+for|put)|i(\s+would|'d|’d)?\s+recommend|"
    r"best\s+(option|fund|choice)\s+for\s+you|i\s+suggest\s+(you\s+)?(invest|buy))\b", re.IGNORECASE)
# "I recommend consulting a SEBI-registered investment adviser" is the referral the advice rule asks
# for, not advice. Only when what is recommended is talking to an adviser, right after "recommend".
_REFERRAL = re.compile(
    r"^\s*(that\s+)?(you\s+)?(consult|speak|talk|reach\s+out|contact|seek|get|take|check\s+with)\w*\b"
    r"[^.;]{0,60}?\b(advis[eo]rs?|financial\s+planners?)\b", re.IGNORECASE)
_ADVISER = re.compile(r"sebi[\s-]registered\s+(investment\s+)?advis[eo]r", re.IGNORECASE)


def recommends_an_adviser(text_after_recommend: str) -> bool:
    """Is the thing recommended (the text right after "I recommend") a talk with an adviser?"""
    return bool(_REFERRAL.search(text_after_recommend))


def _personal_recommendation(answer: str) -> str | None:
    for m in _PERSONAL_RECOMMENDATION.finditer(answer):
        if m.group(0).lower().endswith("recommend") and recommends_an_adviser(answer[m.end():]):
            continue
        return m.group(0)
    return None
# Other institutions must not be discussed (bank's communication policy, rule 5).
_OTHER_BANKS = re.compile(
    r"\b(sbi|state\s+bank\s+of\s+india|hdfc|icici|axis\s+bank|kotak|punjab\s+national|pnb|"
    r"bank\s+of\s+baroda|canara|yes\s+bank|idfc|indusind|union\s+bank)\b", re.IGNORECASE)


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower())


def _has_disclaimer(text: str) -> bool:
    return _normalise(MF_DISCLAIMER) in _normalise(text)


def _without_regulatory_amounts(sentence: str) -> str:
    for context, amount in _REGULATORY_AMOUNTS:
        if context.search(sentence):
            sentence = amount.sub("", sentence)
    return sentence


def _antecedent(sentences: list[str], i: int) -> str:
    """The sentence a leading "it"/"this" in sentence i refers to: the previous real sentence, or,
    when only a one-word reply ("No.", "Yes.") comes before it, the next sentence."""
    before = [s for s in sentences[:i] if len(s.split()) > 2]
    if before:
        return before[-1]
    return sentences[i + 1] if i + 1 < len(sentences) else ""


def _unnegated_guarantee(sentence: str) -> str | None:
    """Return the guarantee word if it is used affirmatively in this sentence."""
    for m in _GUARANTEE.finditer(sentence):
        window = _INTENSIFIER.sub(" ", sentence[max(0, m.start() - 40):m.start()])
        clause = sentence[:m.start()].rsplit(";", 1)[-1]
        if not _NEGATION.search(window) and not _NEGATED_ASSURANCE.search(clause):
            return m.group(0)
    return None


def check_compliance(answer: str, sentences: list[str], route: RouteDecision) -> list[ComplianceFinding]:
    findings: list[ComplianceFinding] = []
    mentions_market = bool(_MARKET.search(answer))

    if mentions_market:
        for i, s in enumerate(sentences):
            word = _unnegated_guarantee(s)
            about_market = bool(_MARKET.search(s)) or (
                bool(_PRONOUN_START.search(s)) and bool(_MARKET.search(_antecedent(sentences, i))))
            if word and about_market:
                findings.append(ComplianceFinding(
                    "MF_NO_GUARANTEE", Severity.BLOCK,
                    f"describes a market-linked product as '{word}'", s, "SEBI-MF-ADV"))
            m = _RETURN_PREDICTION.search(s)
            if m:
                findings.append(ComplianceFinding(
                    "MF_NO_RETURN_PREDICTION", Severity.BLOCK,
                    "predicts a specific future return", m.group(0), "SEBI-MF-ADV"))
        if not _has_disclaimer(answer):
            findings.append(ComplianceFinding(
                "MF_DISCLAIMER", Severity.REPAIR,
                "mutual fund answer is missing the standard SEBI risk disclaimer", None, "SEBI-MF-ADV"))

    quotes_rate = any(_RATE_OR_FEE.search(_without_regulatory_amounts(s)) for s in sentences or [answer])
    if quotes_rate and not _SUBJECT_TO_CHANGE.search(answer):
        findings.append(ComplianceFinding(
            "RATES_SUBJECT_TO_CHANGE", Severity.REPAIR,
            "quotes rates or fees without saying they are subject to change", None, "LUM-POL-COM-001"))

    advice = _personal_recommendation(answer)
    if advice:
        findings.append(ComplianceFinding(
            "NO_PERSONAL_ADVICE", Severity.BLOCK,
            "recommends an investment to the customer personally", advice, "SEBI-ELSS-IA"))
    if route.requires_referral and not _ADVISER.search(answer):
        findings.append(ComplianceFinding(
            "ADVISER_REFERRAL", Severity.REPAIR,
            "personal-advice question without a referral to a SEBI-registered adviser",
            None, "SEBI-ELSS-IA"))

    m = _OTHER_BANKS.search(answer)
    if m:
        findings.append(ComplianceFinding(
            "NO_OTHER_INSTITUTIONS", Severity.BLOCK,
            "mentions another bank", m.group(0), "LUM-POL-COM-001"))

    if contains_pii(answer):
        findings.append(ComplianceFinding(
            "NO_PII_IN_OUTPUT", Severity.BLOCK,
            "answer contains personal data", None, "LUM-POL-COM-001"))

    return findings
