"""Detect and mask Indian personal data before any text reaches an external LLM.

Detectors (pattern + validation, so random numbers aren't flagged):
  PAN       AAAPA1234A: 4th letter must be a valid holder-type code
  AADHAAR   12 digits, first digit 2-9, valid Verhoeff checksum
  CARD      13-19 digits, valid Luhn checksum
  PHONE     Indian mobile: optional +91/0, starts with 6-9, 10 digits
  EMAIL     name@domain.tld
  UPI_ID    name@handle (handle has no dot, e.g. @okaxis, @ybl)
  ACCOUNT   9-18 digits, only when preceded by words like "account no"

Checksums are what make this precise: about 1 in 10 random 12-digit numbers
passes Verhoeff and 1 in 10 random card-length numbers passes Luhn, so most
look-alikes (order ids, amounts) are not masked, while every real Aadhaar and
card number is.

Masked values are replaced by numbered placeholders ([PAN_1], [PHONE_1]).
The same value always gets the same placeholder within one text. Original
values are NOT kept: the assistant never needs them, and the bank's policy
forbids repeating them back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class PIIType(str, Enum):
    PAN = "PAN"
    AADHAAR = "AADHAAR"
    CARD = "CARD"
    PHONE = "PHONE"
    EMAIL = "EMAIL"
    UPI_ID = "UPI_ID"
    ACCOUNT = "ACCOUNT"


# ------------------------------------------------------------------ checksums

_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_VERHOEFF_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_valid(digits: str) -> bool:
    """Verhoeff checksum (used by Aadhaar). Catches all single-digit errors
    and all swaps of adjacent digits, which simpler checksums miss."""
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(digits: str) -> str:
    """The digit to append to `digits` to make it Verhoeff-valid."""
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[(i + 1) % 8][int(ch)]]
    return str(_VERHOEFF_INV[c])


def luhn_valid(digits: str) -> bool:
    """Luhn checksum (used by payment cards): double every second digit from the right."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


# ------------------------------------------------------------------ detectors

@dataclass(frozen=True)
class _Detector:
    type: PIIType
    pattern: re.Pattern[str]
    priority: int              # higher wins when two matches overlap equally
    group: int = 0             # regex group holding the value
    validate: Callable[[str], bool] | None = None  # extra check on the matched text

    def find(self, text: str):
        for m in self.pattern.finditer(text):
            value = m.group(self.group)
            if self.validate is None or self.validate(value):
                yield m.start(self.group), m.end(self.group), self


# PAN 4th character = holder type (P person, C company, H HUF, F firm, A AOP,
# T trust, B BOI, L local authority, J artificial juridical person, G government).
_PAN = re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b", re.IGNORECASE)
_AADHAAR = re.compile(r"(?<![\d-])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\d-])")
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
_PHONE = re.compile(r"(?<![\d+])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b")
_UPI = re.compile(r"\b[\w.-]{2,}@[A-Za-z][A-Za-z0-9]{1,63}\b(?![.@\w])")
_ACCOUNT = re.compile(
    r"\b(?:a/c|acct|account)(?:\s*(?:no|number|num)\b\.?)?\s*[:#-]?\s*(\d{9,18})\b",
    re.IGNORECASE)

# ACCOUNT outranks AADHAAR and CARD: an explicit "account no" in the text is
# stronger evidence than a checksum, which ~1 in 10 random numbers pass anyway.
_DETECTORS = [
    _Detector(PIIType.EMAIL, _EMAIL, priority=7),
    _Detector(PIIType.UPI_ID, _UPI, priority=6),
    _Detector(PIIType.PAN, _PAN, priority=5),
    _Detector(PIIType.ACCOUNT, _ACCOUNT, priority=4, group=1),
    _Detector(PIIType.AADHAAR, _AADHAAR, priority=3, validate=lambda v: verhoeff_valid(_digits(v))),
    _Detector(PIIType.CARD, _CARD, priority=2, validate=lambda v: luhn_valid(_digits(v))),
    _Detector(PIIType.PHONE, _PHONE, priority=1),
]


# ------------------------------------------------------------------- masking

@dataclass(frozen=True)
class PIIEntity:
    type: PIIType
    start: int        # position in the ORIGINAL text
    end: int
    placeholder: str


@dataclass(frozen=True)
class MaskResult:
    text: str
    entities: list[PIIEntity]

    @property
    def found(self) -> bool:
        return bool(self.entities)

    def counts(self) -> dict[str, int]:
        """How many distinct values of each type were masked (safe to log)."""
        out: dict[str, int] = {}
        for p in {e.placeholder: e.type for e in self.entities}.values():
            out[p.value] = out.get(p.value, 0) + 1
        return out


def _non_overlapping(text: str) -> list[tuple[int, int, _Detector]]:
    """All matches, keeping the best one where matches overlap.

    Preference: longer match first, then detector priority. E.g. a 16-digit
    card number must not be partly masked as a phone number.
    """
    candidates = [m for det in _DETECTORS for m in det.find(text)]
    candidates.sort(key=lambda m: (-(m[1] - m[0]), -m[2].priority, m[0]))
    chosen: list[tuple[int, int, _Detector]] = []
    for start, end, det in candidates:
        if all(end <= s or start >= e for s, e, _ in chosen):
            chosen.append((start, end, det))
    return sorted(chosen, key=lambda m: m[0])


def mask_pii(text: str) -> MaskResult:
    matches = _non_overlapping(text)

    placeholders: dict[tuple[PIIType, str], str] = {}
    counters: dict[PIIType, int] = {}
    entities: list[PIIEntity] = []
    out: list[str] = []
    cursor = 0

    for start, end, det in matches:
        raw = text[start:end]
        # Normalise so "98765 43210" and "9876543210" share one placeholder.
        key_value = raw.upper() if det.type is PIIType.PAN else (
            _digits(raw)[-10:] if det.type is PIIType.PHONE else
            _digits(raw) if det.type in (PIIType.AADHAAR, PIIType.CARD, PIIType.ACCOUNT) else
            raw.lower())
        key = (det.type, key_value)
        if key not in placeholders:
            counters[det.type] = counters.get(det.type, 0) + 1
            placeholders[key] = f"[{det.type.value}_{counters[det.type]}]"

        out.append(text[cursor:start])
        out.append(placeholders[key])
        entities.append(PIIEntity(det.type, start, end, placeholders[key]))
        cursor = end

    out.append(text[cursor:])
    return MaskResult("".join(out), entities)


def contains_pii(text: str) -> bool:
    """Used on model OUTPUT: an answer must never contain personal data."""
    return bool(_non_overlapping(text))
