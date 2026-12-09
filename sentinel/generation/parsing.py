"""Parse and sanity-check a model's structured answer.

Two kinds of problems are treated differently:
- Structural (not JSON, no answer text): the output is unusable, so the
  candidate is marked INVALID, like a timeout.
- Content (a claim with no source, a source id we never provided): the output
  is usable but suspicious. These are recorded as `issues` and passed to the
  auditor, because an uncited claim is exactly the kind of thing it must catch.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, ValidationError, field_validator


# Models often emit typographic characters: narrow no-break spaces inside
# numbers ("7.00 %"), non-breaking hyphens ("2‑year"), curly quotes.
# They look identical on screen but break exact text and number matching in
# the auditor, so they're normalised to plain ASCII equivalents on the way in.
_TYPOGRAPHIC = str.maketrans({
    " ": " ", " ": " ", " ": " ", " ": " ", "​": "",
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-",
    "‘": "'", "’": "'", "“": '"', "”": '"',
})


def normalize_text(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.translate(_TYPOGRAPHIC)).strip()


class _Normalised(BaseModel):
    @field_validator("*", mode="before")
    @classmethod
    def _normalise_strings(cls, value):
        return normalize_text(value) if isinstance(value, str) else value


class Claim(_Normalised):
    text: str = Field(min_length=1)
    sources: list[str] = Field(default_factory=list)


# Citation markers some models put INSIDE the customer-facing text, e.g. gpt-oss wrote
# "11.25% per annum (fixed)【S1】" on 2026-12-09. Citations belong in the claims list;
# in the text they confuse the customer and the auditor (NLI sees "S1" as content).
_INLINE_CITATION = re.compile(r"\s*(【[^】]*】|\[\s*S\d+(?:\s*[,;]\s*S\d+)*\s*\])")


def strip_inline_citations(text: str) -> str:
    text = re.sub(r"\s+([.,;:!?)])", r"\1", _INLINE_CITATION.sub("", text))
    return re.sub(r"(?<!\.)\.\.(?!\.)", ".", text).strip()  # "p.a.【S1】." -> "p.a." (keeps "...")


class GeneratedAnswer(_Normalised):
    answer: str = Field(min_length=1)
    claims: list[Claim] = Field(default_factory=list)
    insufficient_info: bool = False

    @field_validator("answer", mode="after")
    @classmethod
    def _no_inline_citations(cls, value: str) -> str:
        return strip_inline_citations(value)


class OutputFormatError(ValueError):
    pass


def _extract_json(text: str) -> str:
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise OutputFormatError("no JSON object in model output")
    return text[start:end + 1]


def parse_answer(text: str, valid_source_ids: set[str]) -> tuple[GeneratedAnswer, list[str]]:
    """Return the parsed answer and a list of content issues (may be empty)."""
    try:
        parsed = GeneratedAnswer.model_validate(json.loads(_extract_json(text)))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise OutputFormatError(f"invalid answer format: {str(exc).splitlines()[0]}") from exc

    issues: list[str] = []
    if not parsed.claims and not parsed.insufficient_info:
        issues.append("answer lists no claims")
    for i, claim in enumerate(parsed.claims, start=1):
        if not claim.sources:
            issues.append(f"claim {i} cites no source")
        unknown = sorted(set(claim.sources) - valid_source_ids)
        if unknown:
            issues.append(f"claim {i} cites unknown source(s) {unknown}")
    return parsed, issues
