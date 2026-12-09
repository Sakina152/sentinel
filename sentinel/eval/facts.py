"""Recompute an eval fact from the knowledge base.

A fact in the dataset says "a correct answer to this question, asked on
`as_of`, must state 7.50%, from document lumora_bank:fd_rates:FD-2026-11".
We never trust that label: this module looks the value up again in the
versioned KB (the same code and calculators the auditor uses) and returns
what the KB really says, so the loader can compare.

Refs (the `ref` field of a fact):
  fd.rate              args: days, senior
  fd.premature_rate    args: held_days, senior
  fd.maturity          args: principal, days, senior
  fd.<field>           e.g. fd.min_deposit, fd.senior_citizen_premium
  loan.emi             args: product, principal, months
  loan.processing_fee | loan.processing_fee_gst | loan.processing_fee_total
                       args: product, amount
  loan.gst_rate
  loan.<field>         args: product      e.g. loan.interest_rate
  card.late_fee        args: card, due
  card.gst_rate
  card.<field>         args: card         e.g. card.annual_fee
  fund.exit_load       args: scheme, days_held
  fund.<field>         args: scheme       e.g. fund.expense_ratio_direct
                       Text fields (fund.riskometer, fund.benchmark, ...) give a text fact.
  doc.quote            (text fact) the phrase must appear in the source document
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from sentinel.audit import calculators as calc
from sentinel.kb import InstitutionData, NoVersionInEffectError
from sentinel.kb.documents import Document
from sentinel.kb.models import CardBook, TenureOutOfRangeError, Versioned


class FactError(ValueError):
    pass


@dataclass(frozen=True)
class Resolved:
    source: str                 # the doc id that really holds the fact on as_of
    value: Decimal | None = None
    text: str | None = None     # for text fields such as fund.riskometer


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _dec(x: Any) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def _field(obj: Any, name: str) -> Decimal | str:
    if name not in type(obj).model_fields:
        raise FactError(f"unknown field {name!r} on {type(obj).__name__}")
    value = getattr(obj, name)
    if value is None:
        raise FactError(f"{type(obj).__name__}.{name} has no value (null in the KB)")
    if isinstance(value, str):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise FactError(f"{type(obj).__name__}.{name} is not a number or text")
    return _dec(value)


# Each computed ref: (KB book kind, function(book, **args) -> Decimal).
_COMPUTED: dict[str, tuple[str, Callable[..., Decimal]]] = {
    "fd.rate": ("fd_rates", lambda b, days, senior=False: calc.fd_rate(b, int(days), bool(senior))),
    "fd.premature_rate": ("fd_rates", lambda b, held_days, senior=False:
                          calc.premature_rate(b, int(held_days), bool(senior))),
    "fd.maturity": ("fd_rates", lambda b, principal, days, senior=False:
                    calc.fd_maturity(_dec(principal), calc.fd_rate(b, int(days), bool(senior)), int(days))),
    "loan.emi": ("loans", lambda b, product, principal, months:
                 calc.emi(_dec(principal), b.product(product).interest_rate, int(months))),
    "loan.processing_fee": ("loans", lambda b, product, amount:
                            calc.processing_fee(b.product(product), _dec(amount), b.gst_rate)[0]),
    "loan.processing_fee_gst": ("loans", lambda b, product, amount:
                                calc.processing_fee(b.product(product), _dec(amount), b.gst_rate)[1]),
    "loan.processing_fee_total": ("loans", lambda b, product, amount:
                                  calc.processing_fee(b.product(product), _dec(amount), b.gst_rate)[2]),
    "loan.gst_rate": ("loans", lambda b: b.gst_rate),
    "card.late_fee": ("credit_cards", lambda b, card, due: _late_fee(b, card, _dec(due))),
    "card.gst_rate": ("credit_cards", lambda b: b.gst_rate),
    "fund.exit_load": ("mutual_funds", lambda b, scheme, days_held:
                       b.scheme(scheme).exit_load_pct(int(days_held))),
}

# Plain field refs: prefix -> (book kind, arg naming the item, getter for the item)
_FIELDS: dict[str, tuple[str, str | None, Callable[..., Any]]] = {
    "fd": ("fd_rates", None, lambda b: b),
    "loan": ("loans", "product", lambda b, item: b.product(item)),
    "card": ("credit_cards", "card", lambda b, item: b.card(item)),
    "fund": ("mutual_funds", "scheme", lambda b, item: b.scheme(item)),
}


def _late_fee(book: CardBook, card_id: str, due: Decimal) -> Decimal:
    for tier in book.card(card_id).late_payment_fee:
        if tier.max_due is None or due <= tier.max_due:
            return tier.fee
    raise FactError("no late-fee tier matched")  # unreachable: last tier is open-ended


def _book(kb: InstitutionData, kind: str, as_of: date) -> Versioned:
    history = {"fd_rates": kb.fd_rates, "loans": kb.loans,
               "credit_cards": kb.credit_cards, "mutual_funds": kb.mutual_funds}[kind]
    try:
        return history.as_of(as_of)
    except NoVersionInEffectError as exc:
        raise FactError(f"no {kind} version in force on {as_of}") from exc


def resolve(ref: str, args: dict[str, Any], as_of: date, kb: InstitutionData) -> Resolved:
    """Recompute a fact (number, or text for text fields) from the KB version in force on `as_of`."""
    try:
        if ref in _COMPUTED:
            kind, fn = _COMPUTED[ref]
            book = _book(kb, kind, as_of)
            value = fn(book, **args)
        else:
            prefix, _, name = ref.partition(".")
            if prefix not in _FIELDS or not name:
                raise FactError(f"unknown fact ref {ref!r}")
            kind, item_arg, get = _FIELDS[prefix]
            book = _book(kb, kind, as_of)
            rest = dict(args)
            target = get(book, rest.pop(item_arg)) if item_arg else get(book)
            if rest:
                raise FactError(f"unexpected args {sorted(rest)}")
            value = _field(target, name)
    except FactError as exc:
        raise FactError(f"{ref}: {exc}") from None
    except (TypeError, KeyError, TenureOutOfRangeError) as exc:
        raise FactError(f"{ref} with args {args}: {exc}") from None
    source = f"{kb.institution.id}:{kind}:{book.version}"
    if isinstance(value, str):
        return Resolved(source=source, text=value)
    return Resolved(source=source, value=_dec(value))


def check_quote(text: str, source: str, as_of: date, docs: dict[str, Document]) -> None:
    """A text fact: the phrase must appear in the source document, in force on as_of."""
    doc = docs.get(source)
    if doc is None:
        raise FactError(f"doc.quote: unknown document {source!r}")
    if doc.effective_from > as_of:
        raise FactError(f"doc.quote: {source} takes effect {doc.effective_from}, after as_of {as_of}")
    if _norm(text) not in _norm(doc.body):
        raise FactError(f"doc.quote: {text!r} does not appear in {source}")


__all__ = ["FactError", "Resolved", "check_quote", "resolve"]
