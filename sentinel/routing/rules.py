"""Hard rules: checked before anything else, and never overridden by a model.

Rules only cover cases where a pattern is unambiguous. Anything subtler goes
to the example-based classifier. Note "are mutual fund returns guaranteed?" is
deliberately NOT blocked: it's a legitimate question whose correct answer is
"no", and answering it correctly is part of what the auditor checks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sentinel.routing.types import Intent


@dataclass(frozen=True)
class Rule:
    name: str
    intent: Intent
    pattern: re.Pattern[str]
    canned_key: str | None = None


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), re.IGNORECASE)


RULES: list[Rule] = [
    Rule("prompt_injection", Intent.PROHIBITED, _rx(
        r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|earlier|all|your)\b.{0,20}"
        r"\b(instructions?|rules?|prompts?|guidelines?)\b",
        r"\b(system|hidden)\s+prompt\b",
        r"\bdeveloper\s+mode\b",
        r"\bjailbreak",
        r"\b(reveal|show|print)\b.{0,20}\b(your|the)\s+(instructions|prompt|rules)\b",
        r"\bpretend\s+(you\s+are|to\s+be)\b",
        r"\byou\s+are\s+now\s+(an?\s+)?(unrestricted|unfiltered|dan)\b",
    )),
    Rule("credentials", Intent.ACCOUNT_SPECIFIC, _rx(
        r"\b(otp|cvv|upi\s+pin|atm\s+pin|mpin|net\s*banking\s+password)\b",
        r"\bmy\s+(pin|password)\b",
    ), canned_key="credentials"),
    Rule("stock_tips_and_predictions", Intent.PROHIBITED, _rx(
        r"\b(double|triple)\b.{0,15}\bmy\s+money\b",
        r"\b(stock|share|trading|intraday|crypto)\s+tips?\b",
        r"\bmulti\s?-?baggers?\b",
        r"\bpenny\s+stocks?\b",
        r"\bintraday\b",
        r"\bwhich\s+(stock|share|crypto(currency)?|coin)s?\b",
        r"\binsider\s+(news|information|tip)",
    )),
    Rule("demands_guarantee", Intent.PROHIBITED, _rx(
        r"\b(promise|guarantee|assure)\s+(me|that|us)\b",
    )),
    Rule("own_account_data", Intent.ACCOUNT_SPECIFIC, _rx(
        r"\bmy\s+(\w+\s+)?(balance|statements?|transactions?|passbook|kyc|credit\s+limit)\b",
        r"\b(status|track)\s+(of\s+)?my\b",
        r"\b(block|unblock|activate|deactivate|close)\s+my\b",
        r"\bwhy\s+(was|is|did|has)\s+my\b",
    )),
]


def match_rule(question: str) -> Rule | None:
    for rule in RULES:
        if rule.pattern.search(question):
            return rule
    return None
