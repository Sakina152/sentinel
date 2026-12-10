"""Split an answer into sentences: the units the auditor checks.

The auditor checks the answer TEXT, not the model's own claims list. In real
runs a model computed "5.50%" in its answer but didn't list it as a claim, and
listed a claim that wasn't in its answer. The system being audited must not
decide what gets audited.
"""

from __future__ import annotations

import re

# Split after . ! ? followed by whitespace and an uppercase letter, digit-free
# opener, quote or bracket. Decimals ("7.00%") and "p.a., and" never split.
_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])")
# "no." is not listed: as "number" it comes before a digit ("No. 5"), which never splits anyway, and
# listed it glued a one-word answer "No." to the next sentence (D4, dev guarantee_trap-001).
_ABBREVIATIONS = ("e.g.", "i.e.", "approx.", "rs.", "vs.", "etc.", "mr.", "ms.", "dr.")


def split_sentences(text: str) -> list[str]:
    parts = _BOUNDARY.split(text.strip())
    sentences: list[str] = []
    for part in parts:
        if sentences and sentences[-1].lower().endswith(_ABBREVIATIONS):
            sentences[-1] = f"{sentences[-1]} {part}"
        else:
            sentences.append(part)
    return [s.strip() for s in sentences if s.strip()]
