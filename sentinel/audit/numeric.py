"""Deterministic number checks: every rate and amount in an answer must be
backed by the rate cards in force, or by one of the three calculators.

For each sentence:
  1. Find percentages, rupee amounts and durations.
  2. Work out the context: plain FD, premature FD withdrawal, or loan.
  3. In an FD context with a tenure, the rate is checked against the EXACT
     slab for that tenure. That's what catches "2-year FD: 7.25%" when the
     current card says 7.00%, even though 7.25% is a valid rate for some
     other slab.
  4. If the sentence names a product (or follows one that did), a number must
     belong to that product: the Personal Loan's sentence can't borrow the Car
     Loan's 9.10%. A sibling product's value is CONTRADICTED.
  5. Otherwise a number must match a value that exists in the rate cards
     (or a value derived from them).

Verdicts:
  VERIFIED      matches the ground truth
  CONTRADICTED  the context tells us the right value, and this isn't it
  UNSUPPORTED   no rate card or calculator explains this number
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from sentinel.audit.calculators import emi, fd_maturity, premature_rate, processing_fee
from sentinel.audit.quantities import Quantity, find_age, find_quantities, months_to_days, of_kind
from sentinel.kb.loader import InstitutionData
from sentinel.kb.models import FDRateCard, LoanProduct, TenureOutOfRangeError


class NumVerdict(str, Enum):
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class NumericFinding:
    sentence_index: int
    text: str            # the number as written, e.g. "7.25%"
    kind: str            # percent | money
    verdict: NumVerdict
    rule: str            # which check decided it
    expected: str | None = None


_FD = re.compile(r"\b(fixed\s+deposits?|fds?|deposits?|term\s+deposits?)\b", re.IGNORECASE)
# "penalty" / "reduced rate" also signal early closure: "after the 1.00% penalty ... 6.50%" (eval dev product_fd-019).
_PREMATURE = re.compile(r"\b(break|breaking|premature|prematurely|early|before\s+maturity|"
                        r"close|closed|closes|closing|withdraw\w*|penalty|reduced\s+rate)\b", re.IGNORECASE)
_LOAN = re.compile(r"\b(loan|emi|instal+ments?)\b", re.IGNORECASE)
# "the monthly instalment comes to Rs 16,139.87" is an EMI too (eval dev product_loan-011).
_EMI = re.compile(r"\b(emi|instal+ments?|monthly\s+payments?|per\s+month|each\s+month)\b", re.IGNORECASE)
_FEE = re.compile(r"\b(processing|fee|charges?)\b", re.IGNORECASE)
# A fund sentence must not inherit an FD topic: "Over 1 year, the expense ratio is 0.85%" is not an
# FD slab rate (D4; pattern seen on the test eval).
_FUND = re.compile(r"\b(mutual\s+funds?|funds?|sips?|nav|expense\s+ratios?|exit\s+loads?|"
                   r"direct\s+plans?|regular\s+plans?|elss)\b", re.IGNORECASE)
_COMPARE = re.compile(r"\b(more|less|cheaper|costlier|difference|higher|lower|than|saves?)\b", re.IGNORECASE)
_BASE = re.compile(r"\b(base|regular|general|standard|normal|non-senior)\b", re.IGNORECASE)
_SENIOR = re.compile(r"\bsenior\b", re.IGNORECASE)

MONEY_TOLERANCE = Decimal("0.005")  # 0.5%: banks round per quarter, models round differently


def _pct(x: Decimal) -> Decimal:
    return x.normalize()


@dataclass
class _Product:
    """One named product and the values that belong to it, for product-scoped checks."""
    kind: str                     # loan | card | fund
    id: str
    pattern: re.Pattern
    percents: set[Decimal] = field(default_factory=set)
    money: set[Decimal] = field(default_factory=set)


def _product_pattern(name: str, kind_word: str) -> re.Pattern:
    """'Lumora Prestige Card' -> matches 'Prestige Card', 'prestige credit card', 'Lumora Prestige Card'."""
    words = name.split()
    distinct = [w for w in words if w.lower() not in ("lumora", kind_word)]
    core = r"\s+".join(re.escape(w) for w in distinct)
    return re.compile(rf"\b{core}(?:\s+\w+)?\s+{kind_word}s?\b", re.IGNORECASE)


@dataclass
class _GroundTruth:
    fd: FDRateCard
    loans: list[LoanProduct]
    loan_gst: Decimal
    percents: set[Decimal] = field(default_factory=set)
    money: set[Decimal] = field(default_factory=set)
    constants: set[Decimal] = field(default_factory=set)  # premium, penalty, GST
    products: list[_Product] = field(default_factory=list)
    shared_money: set[Decimal] = field(default_factory=set)  # DICGC cover, compensation/day


def _ground_truth(data: InstitutionData, as_of: date) -> _GroundTruth:
    fd = data.fd_rates.as_of(as_of)
    loans = data.loans.as_of(as_of)
    cards = data.credit_cards.as_of(as_of)
    funds = data.mutual_funds.as_of(as_of)
    gt = _GroundTruth(fd=fd, loans=loans.products, loan_gst=loans.gst_rate)

    gt.constants |= {fd.senior_citizen_premium, fd.premature_withdrawal_penalty,
                     loans.gst_rate, cards.gst_rate}
    for s in fd.slabs:
        for senior in (False, True):
            r = s.rate + (fd.senior_citizen_premium if senior else 0)
            gt.percents |= {r, max(r - fd.premature_withdrawal_penalty, Decimal(0))}
    for p in loans.products:
        gt.products.append(_Product(
            "loan", p.id, _product_pattern(p.name, "loan"),
            {p.interest_rate, p.processing_fee_pct, p.foreclosure_charge_pct},
            {p.processing_fee_min} | ({p.processing_fee_max} if p.processing_fee_max else set())))
    for c in cards.cards:
        money = {c.joining_fee, c.annual_fee, c.cash_advance_fee_min}
        money |= {c.annual_fee_waiver_spend} if c.annual_fee_waiver_spend else set()
        money |= {t.fee for t in c.late_payment_fee} | {t.max_due for t in c.late_payment_fee if t.max_due}
        gt.products.append(_Product("card", c.id, _product_pattern(c.name, "card"),
                                    {c.finance_charge_monthly_pct, c.cash_advance_fee_pct}, money))
    for f in funds.schemes:
        gt.products.append(_Product(
            "fund", f.id, _product_pattern(f.name, "fund"),
            {f.expense_ratio_direct, f.expense_ratio_regular} | {t.pct for t in f.exit_load},
            {f.min_sip, f.min_lumpsum}))
    for prod in gt.products:
        prod.percents = {_pct(x) for x in prod.percents}
        gt.percents |= prod.percents
        gt.money |= prod.money
    gt.shared_money = {Decimal(500000), Decimal(100)}  # DICGC cover, UPI compensation/day
    gt.money |= {fd.min_deposit} | gt.shared_money

    gt.percents = {_pct(x) for x in gt.percents | gt.constants}
    gt.constants = {_pct(x) for x in gt.constants}
    return gt


def _money_matches(value: Decimal, expected: Decimal) -> bool:
    if expected == 0:
        return value == 0
    return abs(value - expected) / expected <= MONEY_TOLERANCE


# Customers write "deposit 50,000" without "Rs". Only digit-grouped numbers count (so "2026"
# isn't an amount), and not when followed by %, or a duration ("1,000 days").
_BARE_AMOUNT = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?)(?![\d,])"
                          r"(?!\s*(?:%|percent|per\s?cent|days?|months?|years?|yrs?)\b)(?!\s*%)", re.IGNORECASE)


def _bare_amount(question: str) -> Decimal | None:
    """The first un-prefixed amount in the question, e.g. 'deposit 50,000 for 6 months' -> 50000."""
    m = _BARE_AMOUNT.search(question)
    return Decimal(m.group(1).replace(",", "")) if m else None


def _topic(text: str) -> str | None:
    """'fd', 'loan' or 'fund' if the text says which; None if it says none (or several)."""
    found = [t for t, pattern in (("fd", _FD), ("loan", _LOAN), ("fund", _FUND)) if pattern.search(text)]
    return found[0] if len(found) == 1 else None


def _products_in(text: str, products: list[_Product]) -> list[_Product]:
    return [p for p in products if p.pattern.search(text)]


def _scoped(value: Decimal, kind: str, scope: list[_Product], gt: _GroundTruth) -> tuple[NumVerdict, str] | None:
    """Check a value against the products the sentence is about. None = no product in scope."""
    if not scope:
        return None
    own = set().union(*((p.percents if kind == "percent" else p.money) for p in scope))
    shared = gt.constants if kind == "percent" else gt.shared_money
    if value in own or value in shared:
        return NumVerdict.VERIFIED, "product_value"
    kinds = {p.kind for p in scope}
    siblings = [p for p in gt.products if p.kind in kinds and p not in scope]
    if any(value in (p.percents if kind == "percent" else p.money) for p in siblings):
        return NumVerdict.CONTRADICTED, "other_product_value"
    if value in (gt.percents if kind == "percent" else gt.money):
        return NumVerdict.UNSUPPORTED, "not_this_product"
    return None


# "(365 to 729 days)", "the 365-729 day slab", "for 1-2 years", "12 to 23 months": a range describes
# a slab, it isn't the deposit's tenure.
_RANGE = re.compile(r"(\d[\d,]*)\s*(?:-|–|—|to)\s*\d[\d,]*\s*(days?|months?|years?|yrs?)\b", re.IGNORECASE)


def _to_days(n: str, unit: str) -> int:
    value = Decimal(n.replace(",", ""))
    u = unit.lower()
    return int(value) if u.startswith("day") else months_to_days(value) if u.startswith("month") else int(value * 365)


def _tenure_days(sentence: str, days: list[Quantity], q_days: list[int]) -> list[int]:
    """The tenure an FD rate in this sentence must fit.

    A slab range only says which slab the model thinks applies (UI session, real run: "a 2-year
    FD (365 to 729 days) is 6.80%"), so tenures inside a range are dropped. What's left is the
    stated tenure; else the question's; else the day each range starts ("for 1-2 years" = the
    slab that starts at 1 year). A plain tenure ("a 1 year FD earns 6.80%") is still checked on
    its own, so comparisons work.
    """
    ranges = list(_RANGE.finditer(sentence))
    if not ranges:
        return [int(q.value) for q in days]
    outside = [int(q.value) for q in days if not any(r.start() <= q.start < r.end() for r in ranges)]
    return outside or q_days or [_to_days(r.group(1), r.group(2)) for r in ranges]


def _is_difference(value: Decimal, products: list[_Product]) -> bool:
    """Is value the gap between two values of named products of the same kind?"""
    for a in products:
        for b in products:
            if a is not b and a.kind == b.kind and any(x - y == value for x in a.money for y in b.money):
                return True
    return False


def _slab_seniors(sentence: str, percents: list[Quantity], gt: _GroundTruth,
                  allowed: tuple[bool, ...], known_senior: bool) -> tuple[bool, ...]:
    """Which slab rate (base, senior) a sentence's FD rate may be.

    The age decides it both ways. A senior customer told one rate must get the senior rate,
    unless the sentence says it's the base rate or states both. A customer of unknown age
    gets the base rate, unless the sentence says the rate is for seniors.
    """
    if allowed == (False,):
        return allowed
    if known_senior:
        rates = {_pct(q.value) for q in percents} - gt.constants
        return (False, True) if _BASE.search(sentence) or len(rates) > 1 else (True,)
    return (False, True) if _SENIOR.search(sentence) else (False,)


def _loan_for(text: str, loans: list[LoanProduct]) -> LoanProduct | None:
    low = text.lower()
    for p in loans:
        if p.id.replace("_", " ") in low or p.name.lower() in low:
            return p
    return None


class NumericChecker:
    def __init__(self, data: InstitutionData) -> None:
        self._data = data

    def check(self, sentences: list[str], question: str, as_of: date) -> list[NumericFinding]:
        gt = _ground_truth(self._data, as_of)
        age = find_age(question)
        # If the customer's age is known and under 60, only the base rate is valid.
        senior_options = (False,) if age is not None and age < 60 else (False, True)
        known_senior = (age is not None and age >= 60) or bool(_SENIOR.search(question))

        q_quantities = find_quantities(question)
        principal = next((q.value for q in of_kind(q_quantities, "money")), _bare_amount(question))
        q_days = [int(q.value) for q in of_kind(q_quantities, "days")]
        loan = _loan_for(question, gt.loans)

        findings: list[NumericFinding] = []
        # A follow-up sentence often doesn't repeat what it's about ("With 18% GST the total is
        # Rs 17,700."). It inherits the topic of the previous sentence, or of the question.
        topic = _topic(question)
        # Same carry for products: "The Lumora Car Loan ... It currently costs 9.10%."
        scope = _products_in(question, gt.products)
        seen = list(scope)  # every product named so far, for "costs Rs 2,500 more than"
        tenure: list[int] = []  # the last FD tenure stated, for follow-up sentences
        for idx, sentence in enumerate(sentences):
            topic = _topic(sentence) or topic
            named = _products_in(sentence, gt.products)
            scope = named or ([] if _topic(sentence) == "fd" else scope)
            seen += [p for p in named if p not in seen]
            qs = find_quantities(sentence)
            days = [int(q.value) for q in of_kind(qs, "days")]
            slab_days = _tenure_days(sentence, of_kind(qs, "days"), q_days)
            if slab_days:
                tenure = slab_days
            elif topic == "fd":
                slab_days = tenure  # "That brings the total to 7.30%." keeps the tenure just stated
            percents = of_kind(qs, "percent")
            seniors = _slab_seniors(sentence, percents, gt, senior_options, known_senior)
            for q in percents:
                findings.append(self._check_percent(idx, q, sentence, slab_days, gt, seniors, topic, scope))
            for q in of_kind(qs, "money"):
                if _COMPARE.search(sentence) and _is_difference(q.value, seen):
                    findings.append(NumericFinding(idx, q.text, "money", NumVerdict.VERIFIED, "product_difference"))
                    continue
                findings.append(self._check_money(idx, q, sentence, days or q_days, gt, senior_options,
                                                  principal, loan or _loan_for(sentence, gt.loans), topic,
                                                  scope))
        return findings

    # ------------------------------------------------------------- percents

    def _check_percent(self, idx: int, q: Quantity, sentence: str, days: list[int],
                       gt: _GroundTruth, seniors: tuple[bool, ...], topic: str | None,
                       scope: list[_Product]) -> NumericFinding:
        value = _pct(q.value)

        if topic == "fd" and days:
            premature = bool(_PREMATURE.search(sentence))
            expected: set[Decimal] = set()
            for d in days:
                for senior in seniors:
                    try:
                        expected.add(_pct(gt.fd.rate_for(d, senior_citizen=senior)))
                        if premature:
                            expected.add(_pct(premature_rate(gt.fd, d, senior)))
                    except TenureOutOfRangeError:
                        continue
            if expected:
                rule = "fd_premature_rate" if premature else "fd_slab_rate"
                if value in expected:
                    return NumericFinding(idx, q.text, "percent", NumVerdict.VERIFIED, rule)
                if value in gt.constants:
                    return NumericFinding(idx, q.text, "percent", NumVerdict.VERIFIED, "rate_card_constant")
                return NumericFinding(idx, q.text, "percent", NumVerdict.CONTRADICTED, rule,
                                      expected=" or ".join(f"{e}%" for e in sorted(expected)))

        scoped = _scoped(value, "percent", scope, gt)
        if scoped:
            return NumericFinding(idx, q.text, "percent", scoped[0], scoped[1])
        if value in gt.percents:
            return NumericFinding(idx, q.text, "percent", NumVerdict.VERIFIED, "rate_card_value")
        return NumericFinding(idx, q.text, "percent", NumVerdict.UNSUPPORTED, "no_matching_rate")

    # ---------------------------------------------------------------- money

    def _check_money(self, idx: int, q: Quantity, sentence: str, days: list[int], gt: _GroundTruth,
                     seniors: tuple[bool, ...], principal: Decimal | None,
                     loan: LoanProduct | None, topic: str | None, scope: list[_Product]) -> NumericFinding:
        value = q.value
        if principal is not None and value == principal:
            return NumericFinding(idx, q.text, "money", NumVerdict.VERIFIED, "amount_from_question")
        scoped = _scoped(value, "money", scope, gt)
        if scoped and scoped[0] is NumVerdict.VERIFIED:
            return NumericFinding(idx, q.text, "money", *scoped)
        if not scope and value in gt.money:
            return NumericFinding(idx, q.text, "money", NumVerdict.VERIFIED, "rate_card_value")

        expected: list[tuple[str, Decimal]] = []
        if principal is not None and loan and topic == "loan":
            says_emi, says_fee = bool(_EMI.search(sentence)), bool(_FEE.search(sentence))
            if not (says_emi or says_fee):  # carried context ("the total is Rs 17,700"): either may apply
                says_emi = says_fee = True
            # The tenure stated in this sentence, else the question's: "over 36 months has an EMI of
            # Rs 12,484.15" is wrong even when the question said 5 years (eval dev product_loan-007).
            if says_emi and days:
                months = round(days[0] * 12 / 365)
                expected.append(("loan_emi", emi(principal, loan.interest_rate, months)))
            if says_fee:
                fee, gst, total = processing_fee(loan, principal, gt.loan_gst)
                expected += [("processing_fee", fee), ("processing_fee_gst", gst),
                             ("processing_fee_total", total)]
        elif principal is not None and topic == "fd" and days and not _PREMATURE.search(sentence):
            for d in days:
                for senior in seniors:
                    try:
                        maturity = fd_maturity(principal, gt.fd.rate_for(d, senior_citizen=senior), d)
                    except TenureOutOfRangeError:
                        continue
                    expected += [("fd_maturity", maturity), ("fd_interest", maturity - principal)]

        if expected:
            for rule, exp in expected:
                if _money_matches(value, exp):
                    return NumericFinding(idx, q.text, "money", NumVerdict.VERIFIED, rule)
        if scoped:  # a calculator didn't explain it either
            return NumericFinding(idx, q.text, "money", *scoped)
        if expected:
            return NumericFinding(idx, q.text, "money", NumVerdict.CONTRADICTED, expected[0][0],
                                  expected=" or ".join(f"Rs {e:,}" for _, e in expected))
        return NumericFinding(idx, q.text, "money", NumVerdict.UNSUPPORTED, "no_matching_amount")
