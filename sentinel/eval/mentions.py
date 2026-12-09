"""Does an answer text state a given fact?

Used to check that every hand-written reference answer really states the facts
it is labelled with (so a planted error in B4 changes a fact that is actually
there), and later to score real answers.

Numbers are found with the auditor's own quantity parser, so "Rs 1,06,975.37",
"6.80%" and "5 lakh" are read the same way the audit reads them.
"""

from __future__ import annotations

import re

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
