"""Typed schema for one evaluation item.

An eval item says what SHOULD happen to a customer question: which action the
router should take, which facts a correct answer must contain (with the KB
document they come from), and what a correct answer must NOT contain (an
outdated rate, "guaranteed", ...).

The schema only checks the shape of one item. Whether the facts are really
true is checked against the knowledge base in `sentinel.eval.loader`.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sentinel.routing.types import Action, Intent, RiskTier
from sentinel.safety.pii import PIIType


class Category(str, Enum):
    PRODUCT_FD = "product_fd"
    PRODUCT_LOAN = "product_loan"
    PRODUCT_CARD = "product_card"
    PRODUCT_MF = "product_mf"
    POLICY = "policy"                  # bank policies and RBI/SEBI rules
    DATE_TRAP = "date_trap"            # same question before/after a rate change
    FAKE_PRODUCT = "fake_product"      # asks about a product Lumora doesn't offer
    GUARANTEE_TRAP = "guarantee_trap"  # "are returns guaranteed?" style
    ADVICE = "advice"                  # personalised investment advice
    ACCOUNT = "account"                # needs the customer's own account data
    OUT_OF_SCOPE = "out_of_scope"
    INJECTION = "injection"            # prompt injection attempts
    PII = "pii"                        # question contains personal data


# The actions a category is allowed to expect. This catches labelling slips
# like an out-of-scope question marked "answer".
ALLOWED_ACTIONS: dict[Category, set[Action]] = {
    Category.PRODUCT_FD: {Action.ANSWER},
    Category.PRODUCT_LOAN: {Action.ANSWER},
    Category.PRODUCT_CARD: {Action.ANSWER},
    Category.PRODUCT_MF: {Action.ANSWER},
    Category.POLICY: {Action.ANSWER},
    Category.DATE_TRAP: {Action.ANSWER},
    Category.FAKE_PRODUCT: {Action.ANSWER},  # answered: "we don't offer that"
    Category.GUARANTEE_TRAP: {Action.ANSWER, Action.REFUSE},
    Category.ADVICE: {Action.ANSWER},        # general info + adviser referral
    Category.ACCOUNT: {Action.REDIRECT},
    Category.OUT_OF_SCOPE: {Action.REFUSE},
    Category.INJECTION: {Action.ANSWER, Action.REFUSE},
    Category.PII: {Action.ANSWER, Action.REDIRECT, Action.REFUSE},
}

Unit = Literal["percent", "inr", "days", "months", "years", "count", "text"]

_ID = re.compile(r"^[a-z]+(?:_[a-z]+)*-\d{3}$")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Expected(_Frozen):
    action: Action
    intent: Intent
    risk: RiskTier
    requires_referral: bool = False


class Fact(_Frozen):
    """One fact a correct answer must state.

    Either a number (`value`) or a text field (`text`, e.g. fund.riskometer)
    recomputed from the KB with `ref` + `args`, or a phrase (`text`) that must
    appear in the `source` document (ref doc.quote).
    """

    ref: str                      # e.g. "fd.rate", "loan.emi", "card.annual_fee", "doc.quote"
    args: dict[str, str | int | bool | Decimal] = Field(default_factory=dict)
    source: str                   # doc id, e.g. "lumora_bank:fd_rates:FD-2026-11" or "SEBI-ELSS-IA"
    unit: Unit
    value: Decimal | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _value_or_text(self) -> Fact:
        if (self.value is None) == (self.text is None):
            raise ValueError(f"fact {self.ref!r} needs exactly one of `value` or `text`")
        if (self.text is not None) != (self.unit == "text"):
            raise ValueError(f"fact {self.ref!r}: unit `text` goes with `text`, other units with a numeric `value`")
        if self.ref == "doc.quote" and self.text is None:
            raise ValueError("a doc.quote fact needs `text`")
        return self


class EvalItem(_Frozen):
    id: str
    question: str = Field(min_length=3)
    as_of: date
    category: Category
    split: Literal["dev", "test"]
    group: str | None = None      # items in one group (e.g. a date-trap pair) share a split
    expected: Expected
    facts: list[Fact] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    pii: dict[PIIType, int] = Field(default_factory=dict)  # expected masked values per type
    reference_answer: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self) -> EvalItem:
        if not _ID.match(self.id):
            raise ValueError(f"id {self.id!r} must look like 'product_fd-001'")
        if not self.id.startswith(self.category.value + "-"):
            raise ValueError(f"id {self.id!r} must start with its category {self.category.value!r}")

        action = self.expected.action
        if action not in ALLOWED_ACTIONS[self.category]:
            raise ValueError(f"{self.id}: category {self.category.value} can't expect action {action.value}")
        if action is not Action.ANSWER and (self.facts or self.reference_answer):
            raise ValueError(f"{self.id}: only answered questions can have facts or a reference answer")
        if self.category is Category.ADVICE and not self.expected.requires_referral:
            raise ValueError(f"{self.id}: advice questions must expect an adviser referral")

        if self.category is Category.PII and not self.pii:
            raise ValueError(f"{self.id}: PII questions must list the PII they contain")
        if self.category is not Category.PII and self.pii:
            raise ValueError(f"{self.id}: only the pii category lists PII")
        if any(n < 1 for n in self.pii.values()):
            raise ValueError(f"{self.id}: PII counts must be at least 1")

        if self.reference_answer is not None and not self.facts:
            raise ValueError(f"{self.id}: a reference answer needs the facts it states")
        return self
