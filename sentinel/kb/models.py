"""Typed, validated models for an institution's product data.

Why so strict:
- Money and rates use Decimal, never float. 0.1 + 0.2 != 0.3 in float, and an
  auditor that compares numbers must not have rounding noise of its own.
- Every file is validated when it's loaded. Bad data (overlapping FD slabs, an
  ELSS fund without the 3-year lock-in) fails loudly at startup instead of
  silently producing wrong "ground truth" for the audit agent.
- Models are frozen (immutable): ground truth can't be changed mid-request.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Pct = Annotated[Decimal, Field(ge=0, le=100)]
Money = Annotated[Decimal, Field(ge=0)]

Riskometer = Literal["Low", "Low to Moderate", "Moderate",
                     "Moderately High", "High", "Very High"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Versioned(_Frozen):
    version: str
    effective_from: date


def _ensure_unique_ids(items: list, kind: str) -> None:
    ids = [i.id for i in items]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate {kind} ids: {sorted(dupes)}")


# ---------------------------------------------------------------- Institution

class Institution(_Frozen):
    id: str
    name: str
    fictional: bool
    regulators: list[str]
    customer_disclaimer: str


# --------------------------------------------------------------- Fixed deposit

class TenureOutOfRangeError(LookupError):
    pass


class FDSlab(_Frozen):
    min_days: int = Field(ge=1)
    max_days: int
    rate: Pct

    @model_validator(mode="after")
    def _check_range(self) -> FDSlab:
        if self.max_days < self.min_days:
            raise ValueError(f"slab max_days {self.max_days} < min_days {self.min_days}")
        return self


class FDRateCard(Versioned):
    compounding: Literal["quarterly"]
    min_deposit: Money
    senior_citizen_age: int = Field(gt=0)
    senior_citizen_premium: Pct
    premature_withdrawal_penalty: Pct
    slabs: list[FDSlab] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_slabs_contiguous(self) -> FDRateCard:
        for prev, nxt in zip(self.slabs, self.slabs[1:]):
            if nxt.min_days != prev.max_days + 1:
                raise ValueError(
                    f"FD slabs must be sorted with no gaps or overlaps: "
                    f"{prev.max_days} days is followed by {nxt.min_days} days")
        return self

    def slab_for(self, days: int) -> FDSlab:
        for slab in self.slabs:
            if slab.min_days <= days <= slab.max_days:
                return slab
        raise TenureOutOfRangeError(
            f"no FD slab covers {days} days "
            f"(valid: {self.slabs[0].min_days}-{self.slabs[-1].max_days})")

    def rate_for(self, days: int, senior_citizen: bool = False) -> Decimal:
        rate = self.slab_for(days).rate
        return rate + self.senior_citizen_premium if senior_citizen else rate


# ----------------------------------------------------------------------- Loans

class LoanProduct(_Frozen):
    id: str
    name: str
    rate_type: Literal["fixed", "floating"]
    interest_rate: Pct
    processing_fee_pct: Pct
    processing_fee_min: Money
    processing_fee_max: Money | None
    max_tenure_months: int = Field(gt=0)
    foreclosure_charge_pct: Pct
    foreclosure_allowed_after_emis: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check_rules(self) -> LoanProduct:
        if self.processing_fee_max is not None and self.processing_fee_max < self.processing_fee_min:
            raise ValueError(f"{self.id}: processing_fee_max < processing_fee_min")
        # RBI: no foreclosure charges on floating-rate loans to individuals.
        if self.rate_type == "floating" and self.foreclosure_charge_pct > 0:
            raise ValueError(f"{self.id}: floating-rate loans cannot carry foreclosure charges (RBI)")
        return self


class LoanBook(Versioned):
    gst_rate: Pct
    products: list[LoanProduct] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> LoanBook:
        _ensure_unique_ids(self.products, "loan product")
        return self

    def product(self, product_id: str) -> LoanProduct:
        return _find(self.products, product_id, "loan product")


# ---------------------------------------------------------------- Credit cards

class LateFeeTier(_Frozen):
    max_due: Money | None  # None = no upper limit
    fee: Money


class CreditCard(_Frozen):
    id: str
    name: str
    joining_fee: Money
    annual_fee: Money
    annual_fee_waiver_spend: Money | None
    finance_charge_monthly_pct: Pct
    cash_advance_fee_pct: Pct
    cash_advance_fee_min: Money
    late_payment_fee: list[LateFeeTier] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_tiers(self) -> CreditCard:
        bounds = [t.max_due for t in self.late_payment_fee]
        if bounds[-1] is not None or None in bounds[:-1]:
            raise ValueError(f"{self.id}: only the last late-fee tier may be open-ended")
        if bounds[:-1] != sorted(bounds[:-1]):
            raise ValueError(f"{self.id}: late-fee tiers must be in ascending order")
        return self


class CardBook(Versioned):
    gst_rate: Pct
    cards: list[CreditCard] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> CardBook:
        _ensure_unique_ids(self.cards, "credit card")
        return self

    def card(self, card_id: str) -> CreditCard:
        return _find(self.cards, card_id, "credit card")


# ---------------------------------------------------------------- Mutual funds

class ExitLoadTier(_Frozen):
    within_days: int = Field(ge=1)
    pct: Pct


class MutualFundScheme(_Frozen):
    id: str
    name: str
    category: str
    riskometer: Riskometer
    benchmark: str
    expense_ratio_direct: Pct
    expense_ratio_regular: Pct
    min_sip: Money
    min_lumpsum: Money
    lock_in_years: int = Field(ge=0)
    exit_load: list[ExitLoadTier]

    @model_validator(mode="after")
    def _check_rules(self) -> MutualFundScheme:
        if self.expense_ratio_direct > self.expense_ratio_regular:
            raise ValueError(f"{self.id}: direct plan expense ratio must not exceed regular plan")
        days = [t.within_days for t in self.exit_load]
        if days != sorted(set(days)):
            raise ValueError(f"{self.id}: exit-load tiers must be strictly ascending")
        # SEBI: ELSS units have a mandatory 3-year lock-in.
        if self.category == "ELSS" and self.lock_in_years != 3:
            raise ValueError(f"{self.id}: ELSS schemes must have a 3-year lock-in (SEBI)")
        return self

    def exit_load_pct(self, days_held: int) -> Decimal:
        """Exit load for units redeemed `days_held` days after purchase.

        A tier `within_days: N` applies when redeemed on or before day N.
        The first matching tier wins; after the last tier there's no exit load.
        """
        if days_held < 0:
            raise ValueError("days_held cannot be negative")
        for tier in self.exit_load:
            if days_held <= tier.within_days:
                return tier.pct
        return Decimal("0")


class FundBook(Versioned):
    amc: str
    schemes: list[MutualFundScheme] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> FundBook:
        _ensure_unique_ids(self.schemes, "mutual fund scheme")
        return self

    def scheme(self, scheme_id: str) -> MutualFundScheme:
        return _find(self.schemes, scheme_id, "mutual fund scheme")


def _find(items: list, item_id: str, kind: str):
    for item in items:
        if item.id == item_id:
            return item
    raise KeyError(f"unknown {kind}: {item_id!r} (known: {[i.id for i in items]})")
