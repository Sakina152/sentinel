"""Find quantities in text: percentages, rupee amounts and durations.

Handles the formats Indian customers and models actually write:
  percent   7%  7.25 %  7.5 percent
  money     Rs 5,00,000  ₹5,75,446.20  INR 2500  5 lakh  1.5 crore  Rs 20 lakh
  duration  730 days  8 months  2 years  2-year  3 yrs

Durations are converted to days the way banks count them for FD slabs:
1 year = 365 days, and months are converted via 365/12 (so 12 months = 365
days, landing in the 1-year slab rather than just below it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

Kind = Literal["percent", "money", "days"]


@dataclass(frozen=True)
class Quantity:
    kind: Kind
    value: Decimal
    text: str
    start: int
    end: int


# Digit groups may contain commas but end on a digit: "Rs 16,440, which" -> "Rs 16,440" (D4).
_NUM = r"\d(?:[\d,]*\d)?(?:\.\d+)?"
_PERCENT = re.compile(rf"(?<![\w.])({_NUM})\s?(?:%|percent\b|per\s?cent\b)", re.IGNORECASE)
_MULT = r"(lakhs?|lacs?|crores?|cr)\b"
_MONEY_PREFIXED = re.compile(rf"(?:₹|\bRs\.?|\bINR)\s?({_NUM})(?:\s?{_MULT})?", re.IGNORECASE)
_MONEY_WORDS = re.compile(rf"(?<![\w.])({_NUM})\s?{_MULT}", re.IGNORECASE)
_DURATION = re.compile(rf"(?<![\w.])({_NUM})[\s-]?(days?|months?|years?|yrs?)\b", re.IGNORECASE)

_MULTIPLIERS = {"lakh": 100_000, "lac": 100_000, "crore": 10_000_000, "cr": 10_000_000}


def _num(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _multiplier(word: str | None) -> int:
    if not word:
        return 1
    word = word.lower().rstrip("s")
    return _MULTIPLIERS.get(word, 1)


def months_to_days(months: Decimal) -> int:
    return int((months * 365 / 12).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def find_quantities(text: str) -> list[Quantity]:
    found: list[Quantity] = []
    taken: list[tuple[int, int]] = []

    def add(kind: Kind, value: Decimal, m: re.Match) -> None:
        if any(m.start() < e and m.end() > s for s, e in taken):
            return  # already covered by an earlier, more specific match
        taken.append((m.start(), m.end()))
        found.append(Quantity(kind, value, m.group(0), m.start(), m.end()))

    for m in _PERCENT.finditer(text):
        add("percent", _num(m.group(1)), m)
    for m in _MONEY_PREFIXED.finditer(text):
        add("money", _num(m.group(1)) * _multiplier(m.group(2)), m)
    for m in _MONEY_WORDS.finditer(text):
        add("money", _num(m.group(1)) * _multiplier(m.group(2)), m)
    for m in _DURATION.finditer(text):
        n, unit = _num(m.group(1)), m.group(2).lower()
        days = (n if unit.startswith("day") else
                Decimal(months_to_days(n)) if unit.startswith("month") else n * 365)
        add("days", Decimal(int(days)), m)

    return sorted(found, key=lambda q: q.start)


def of_kind(quantities: list[Quantity], kind: Kind) -> list[Quantity]:
    return [q for q in quantities if q.kind == kind]


_AGE = re.compile(r"\b(?:i\s*am|i'm|im|aged?|age\s*(?:is)?)\s*(\d{2,3})\b|\b(\d{2,3})\s*(?:years?|yrs?)\s*old\b",
                  re.IGNORECASE)


def find_age(text: str) -> int | None:
    m = _AGE.search(text)
    if not m:
        return None
    age = int(m.group(1) or m.group(2))
    return age if 0 < age < 120 else None
