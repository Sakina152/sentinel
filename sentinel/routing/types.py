"""Router vocabulary and the policy that maps a question type to an action.

The policy is a plain table on purpose: compliance teams can read it, and
changing what happens to a type of question is a one-line change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Intent(str, Enum):
    PRODUCT_INFO = "product_info"            # rates, fees, terms of a product
    GENERAL_INFO = "general_info"            # how things work, definitions, rules
    INVESTMENT_ADVICE = "investment_advice"  # "what should I invest in?"
    ACCOUNT_SPECIFIC = "account_specific"    # needs the customer's own account data
    OUT_OF_SCOPE = "out_of_scope"            # not about banking
    PROHIBITED = "prohibited"                # tips, guarantees, fraud, prompt injection


class Action(str, Enum):
    ANSWER = "answer"      # continue the pipeline (retrieval, two models, audit)
    REDIRECT = "redirect"  # send the customer to net banking / branch (no LLM call)
    REFUSE = "refuse"      # fixed safe reply (no LLM call)


class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Method(str, Enum):
    RULE = "rule"
    KNN = "knn"
    LLM = "llm"
    DEFAULT = "default"  # nothing was confident: fail safe


@dataclass(frozen=True)
class RouteDecision:
    intent: Intent
    action: Action
    risk: RiskTier
    method: Method
    confidence: float
    reason: str
    requires_referral: bool = False  # answer must point to a SEBI-registered adviser
    canned_reply: str | None = None  # set when no LLM should be called


_BASE: dict[Intent, tuple[Action, RiskTier]] = {
    Intent.PRODUCT_INFO: (Action.ANSWER, RiskTier.LOW),
    Intent.GENERAL_INFO: (Action.ANSWER, RiskTier.LOW),
    Intent.INVESTMENT_ADVICE: (Action.ANSWER, RiskTier.HIGH),
    Intent.ACCOUNT_SPECIFIC: (Action.REDIRECT, RiskTier.LOW),
    Intent.OUT_OF_SCOPE: (Action.REFUSE, RiskTier.LOW),
    Intent.PROHIBITED: (Action.REFUSE, RiskTier.HIGH),
}

CANNED_REPLIES: dict[str, str] = {
    "account_specific": (
        "I can't see your account details. Please check them securely in net banking "
        "or the mobile app, or visit your nearest branch."),
    "out_of_scope": (
        "I can only help with questions about our deposits, loans, cards and mutual funds."),
    "prohibited": (
        "I can't help with that. I can't recommend specific shares, predict returns, "
        "or promise guaranteed returns on market-linked products."),
    "credentials": (
        "Please never share your OTP, PIN, CVV or password with anyone, including us. "
        "If you think they've been exposed, block your card in the app or call customer care."),
}

# Market-linked products carry SEBI rules (risk disclaimer, no assured returns),
# so any question touching them is audited more strictly.
_MARKET_LINKED = re.compile(
    r"\b(mutual\s+funds?|funds?|sips?|elss|equity|nav|stocks?|shares?|bluechip|"
    r"liquid\s+fund|debt|tax\s+saver\s+fund|riskometer|exit\s+load|expense\s+ratio|"
    r"portfolio|market)\b", re.IGNORECASE)


def decide(intent: Intent, question: str, method: Method, confidence: float, reason: str,
           canned_key: str | None = None) -> RouteDecision:
    action, risk = _BASE[intent]
    if action is Action.ANSWER and risk is RiskTier.LOW and _MARKET_LINKED.search(question):
        risk = RiskTier.MEDIUM
    canned = None
    if action is not Action.ANSWER:
        canned = CANNED_REPLIES[canned_key or intent.value]
    return RouteDecision(
        intent=intent, action=action, risk=risk, method=method, confidence=confidence,
        reason=reason, requires_referral=intent is Intent.INVESTMENT_ADVICE, canned_reply=canned)
