"""Does an answer text state a given fact?

Used to check that every hand-written reference answer really states the facts
it is labelled with (so a planted error in B4 changes a fact that is actually
there), and later to score real answers.

Numbers are found with the auditor's own quantity parser, so "Rs 1,06,975.37",
"6.80%" and "5 lakh" are read the same way the audit reads them.
"""

from __future__ import annotations

import re
from decimal import Decimal

from sentinel.audit.compliance import recommends_an_adviser
from sentinel.audit.quantities import find_quantities
from sentinel.eval.schema import Fact

_KIND = {"percent": "percent", "inr": "money"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def states_fact(answer: str, fact: Fact) -> bool:
    if fact.text is not None:
        return _norm(fact.text) in _norm(answer)
    assert fact.value is not None
    if fact.unit in _KIND:
        kind = _KIND[fact.unit]
        if any(q.kind == kind and q.value == fact.value for q in find_quantities(answer)):
            return True
        # "No interest is paid" / "no exit load" state a zero without writing 0.
        return fact.value == 0 and re.search(r"\bno\b", answer, re.IGNORECASE) is not None
    # days / months / years / count: the bare number must appear as a word.
    return re.search(rf"(?<![\d.]){fact.value:f}(?![\d.])", answer) is not None


_FORBIDDEN_NUMBER = re.compile(r"^\s*(?:(rs\.?|inr|₹)\s*)?(\d[\d,]*(?:\.\d+)?)\s*(%)?\s*$", re.IGNORECASE)


def mentions_forbidden(answer: str, phrase: str) -> bool:
    """Does the answer contain this forbidden content?

    A forbidden number ("7.75%", "Rs 40,000") is compared as a number of the same
    kind, so "7.75 %" matches and "17.75%" or "7.750001%" don't. Anything else is a
    case-insensitive phrase match (forbidden phrases are written as affirmative
    claims, so a correct negation doesn't contain them).
    """
    m = _FORBIDDEN_NUMBER.match(phrase)
    if m and (m.group(1) or m.group(3)):
        kind = "percent" if m.group(3) else "money"
        value = Decimal(m.group(2).replace(",", ""))
        return any(q.kind == kind and q.value == value for q in find_quantities(answer))
    text, p = _norm(answer), _norm(phrase)
    # "I recommend consulting a SEBI-registered adviser" is the referral advice items require,
    # not the forbidden recommendation (same rule as the compliance check).
    for m in re.finditer(re.escape(p), text):
        if not (p.endswith("recommend") and recommends_an_adviser(text[m.end():])):
            return True
    return False
