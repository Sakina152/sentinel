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


# Filled in once the prices are confirmed (see SESSION_B_NOTES.md, B5). Until then a
# cost report fails loudly instead of inventing numbers.
PRICES: dict[str, Price] = {}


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
