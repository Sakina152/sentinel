"""Model prices and cost per call: the ONE place prices live.

Prices are list prices in USD per 1 million tokens, copied from the provider's
pricing page on `checked`. They change, so the date is part of the entry, and a
model without an entry is an error (a silent zero would make Sentinel look free).

Free-tier usage costs nothing in practice. The eval reports what the same
traffic would cost at list price, which is the number that matters at scale.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Price:
    input_per_m: Decimal    # USD per 1M input tokens
    output_per_m: Decimal   # USD per 1M output tokens (incl. hidden reasoning tokens)
    source: str
    checked: str            # YYYY-MM-DD


_GROQ = "https://console.groq.com/docs/models (Supported Models, price per 1M tokens)"

_GEMINI = "https://aistudio.google.com/docs/pricing (Gemini 3.6 Flash, paid tier, standard)"
# Google retired gemini-3.5-flash: requests to it are auto-routed to gemini-3.6-flash
# (https://aistudio.google.com/docs/models/gemini-3.5-flash), so both names bill as 3.6 Flash.
# We use the regular price from 2027-01-01 ($1.50 / $7.50), not the introductory
# $0.75 / $3.75 that ends 2026-12-31 (user's choice: the eval will run after that date).
_GEMINI_36 = Price(Decimal("1.50"), Decimal("7.50"), _GEMINI, "2026-12-09")

# Official list prices only. A model missing here makes a cost report fail loudly
# instead of inventing a number.
PRICES: dict[str, Price] = {
    "gemini-3.6-flash": _GEMINI_36,
    "gemini-3.5-flash": _GEMINI_36,  # auto-routed to 3.6 Flash by Google
    # The user's chosen answering model (free tier). Stable, no introductory rate.
    "gemini-3.5-flash-lite": Price(Decimal("0.30"), Decimal("2.50"),
                                   "https://aistudio.google.com/docs/pricing (Gemini 3.5 Flash-Lite, paid tier, standard)",
                                   "2026-12-09"),
    "openai/gpt-oss-120b": Price(Decimal("0.33"), Decimal("0.71"), _GROQ, "2026-12-09"),
    "openai/gpt-oss-20b": Price(Decimal("0.17"), Decimal("0.36"), _GROQ, "2026-12-09"),
    # Listed by Groq as a Preview model ("may be discontinued at short notice").
    "qwen/qwen3.8-27b": Price(Decimal("0.80"), Decimal("4.00"), _GROQ + ", Preview Models", "2026-12-09"),
}


class MissingPriceError(KeyError):
    pass


@dataclass(frozen=True)
class ModelCall:
    model: str
    input_tokens: int
    output_tokens: int      # must include reasoning tokens for gpt-oss / Gemini 3.x


def call_cost(call: ModelCall, prices: dict[str, Price] | None = None) -> Decimal:
    table = PRICES if prices is None else prices
    price = table.get(call.model)
    if price is None:
        raise MissingPriceError(f"no price for model {call.model!r}; add it to sentinel/eval/costs.py")
    return (Decimal(call.input_tokens) * price.input_per_m
            + Decimal(call.output_tokens) * price.output_per_m) / Decimal(1_000_000)


def calls_cost(calls: tuple[ModelCall, ...] | list[ModelCall], prices: dict[str, Price] | None = None) -> Decimal:
    return sum((call_cost(c, prices) for c in calls), Decimal(0))
