"""The three exact calculators the auditor trusts for numbers.

Scope is deliberately small: FD rates and maturity, premature FD withdrawal,
and loan EMI + processing fee. These cover the numbers customers ask about
most, and they are computed with Decimal straight from the versioned rate
cards, never by an LLM.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext

from sentinel.kb.models import FDRateCard, LoanProduct

PAISA = Decimal("0.01")


def _money(x: Decimal) -> Decimal:
    return x.quantize(PAISA, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------ fixed deposits

def fd_rate(card: FDRateCard, days: int, senior: bool) -> Decimal:
    return card.rate_for(days, senior_citizen=senior)


def premature_rate(card: FDRateCard, held_days: int, senior: bool) -> Decimal:
    """Rate paid when an FD is closed early (per the bank's withdrawal policy):
    the rate for the period actually held, minus the penalty, never below zero.
    No interest at all if closed within the shortest slab (7 days)."""
    if held_days < card.slabs[0].min_days:
        return Decimal("0")
    return max(card.rate_for(held_days, senior_citizen=senior) - card.premature_withdrawal_penalty,
               Decimal("0"))


def fd_maturity(principal: Decimal, rate_pct: Decimal, days: int) -> Decimal:
    """Maturity value with quarterly compounding: A = P (1 + r/4)^(4t), t in years.

    Banks compound full quarters and pay simple interest on a leftover part;
    the continuous exponent here differs from that by a few rupees, which is
    why the auditor compares amounts with a small tolerance.
    """
    with localcontext() as ctx:
        ctx.prec = 28
        years = Decimal(days) / Decimal(365)
        growth = (1 + rate_pct / Decimal(400)) ** (4 * years)
        return _money(principal * growth)


# --------------------------------------------------------------------- loans

def emi(principal: Decimal, annual_rate_pct: Decimal, months: int) -> Decimal:
    """EMI = P r (1+r)^n / ((1+r)^n - 1), with r the MONTHLY rate."""
    if months <= 0:
        raise ValueError("months must be positive")
    r = annual_rate_pct / Decimal(1200)
    if r == 0:
        return _money(principal / months)
    with localcontext() as ctx:
        ctx.prec = 28
        growth = (1 + r) ** months
        return _money(principal * r * growth / (growth - 1))


def processing_fee(product: LoanProduct, amount: Decimal, gst_rate_pct: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(fee before GST, GST, total). The fee is a % of the loan clamped to [min, max]."""
    fee = amount * product.processing_fee_pct / 100
    fee = max(fee, product.processing_fee_min)
    if product.processing_fee_max is not None:
        fee = min(fee, product.processing_fee_max)
    gst = fee * gst_rate_pct / 100
    return _money(fee), _money(gst), _money(fee + gst)
