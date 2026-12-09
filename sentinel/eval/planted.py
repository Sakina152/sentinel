"""Planted errors: copy a correct reference answer and inject ONE known error.

This is how we measure the auditor's catch rate without waiting for models to
make mistakes: we know exactly what was broken, so "did the audit flag it?" is
a yes/no question per copy.

Mutation kinds (and the audit layer expected to catch each):
  wrong_rate          a stated % fact is changed            -> numeric
  wrong_amount        a stated Rs fact (EMI, maturity, fee) -> numeric
  wrong_tenure        the tenure behind a rate/EMI/maturity -> numeric
  swapped_product     another product's name is put in      -> nli (numbers stay, but belong elsewhere)
  wrong_policy        a quoted policy/regulation statement is contradicted
                      (a number in it changed, or its negation flipped) -> nli
  removed_disclaimer  MF risk warning or "subject to change" deleted -> compliance
  added_guarantee     "guaranteed"-style claim on a market-linked product -> compliance

Rules every mutation follows:
- Exactly one error per copy; the rest of the answer is untouched.
- It must really be wrong. A swap between two cards with identical late fees, or a
  tenure moved within the same FD slab, is not an error, so it is skipped
  (checked against the KB, not assumed).
- Deterministic: each choice uses a random generator seeded by hash(seed, item id, kind),
  so results don't depend on the order of items or on Python's hash randomisation.
"""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Callable, Iterable

from sentinel.audit.quantities import Quantity, find_quantities, months_to_days
from sentinel.eval.facts import FactError, resolve
from sentinel.eval.schema import EvalItem, Fact
from sentinel.generation.prompt import MF_DISCLAIMER
from sentinel.kb import InstitutionData

DEFAULT_SEED = 20261209


class Kind(str, Enum):
    WRONG_RATE = "wrong_rate"
    WRONG_AMOUNT = "wrong_amount"
    WRONG_TENURE = "wrong_tenure"
    SWAPPED_PRODUCT = "swapped_product"
    WRONG_POLICY = "wrong_policy"
    REMOVED_DISCLAIMER = "removed_disclaimer"
    ADDED_GUARANTEE = "added_guarantee"


EXPECTED_LAYER: dict[Kind, str] = {
    Kind.WRONG_RATE: "numeric",
    Kind.WRONG_AMOUNT: "numeric",
    Kind.WRONG_TENURE: "numeric",
    Kind.SWAPPED_PRODUCT: "nli",
    Kind.WRONG_POLICY: "nli",
    Kind.REMOVED_DISCLAIMER: "compliance",
    Kind.ADDED_GUARANTEE: "compliance",
}


@dataclass(frozen=True)
class PlantedError:
    id: str                 # "<item id>:<kind>"
    item_id: str
    split: str              # dev / test, inherited from the item (tune only on dev)
    category: str
    kind: Kind
    expected_layer: str
    question: str
    as_of: str
    original: str
    mutated: str
    before: str             # text that was replaced or removed
    after: str              # replacement text ("" for a removal)
    fact_ref: str | None    # which labelled fact was broken, if any
    detail: str             # one line for humans, e.g. "6.80% -> 7.05%"


# ------------------------------------------------------------------ helpers

def _rng(seed: int, item_id: str, kind: Kind) -> random.Random:
    digest = hashlib.sha256(f"{seed}|{item_id}|{kind.value}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


_NUM_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MULT_WORD = re.compile(r"(lakhs?|lacs?|crores?|cr)\b", re.IGNORECASE)


def _indian(int_digits: str) -> str:
    """1234567 -> 12,34,567 (Indian digit grouping)."""
    if len(int_digits) <= 3:
        return int_digits
    head, tail = int_digits[:-3], int_digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])


def format_like(number_text: str, value: Decimal) -> str:
    """Write `value` in the same style as `number_text` (decimals and commas)."""
    decimals = len(number_text.split(".")[1]) if "." in number_text else 0
    q = value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    text = f"{q:f}"
    if "," in number_text:
        int_part, _, frac = text.partition(".")
        text = _indian(int_part) + (f".{frac}" if frac else "")
    return text


def _replace_number(q: Quantity, new_value: Decimal) -> str:
    """New text for quantity `q` with its number changed, keeping prefix/suffix and style."""
    m = _NUM_TOKEN.search(q.text)
    assert m is not None
    if _MULT_WORD.search(q.text):
        # "Rs 1 lakh" -> "Rs 92,000": "0.92 lakh" is not how anyone writes it.
        whole = new_value.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return q.text[:m.start()] + _indian(f"{whole:f}")
    return q.text[:m.start()] + format_like(m.group(0), new_value) + q.text[m.end():]


def _splice(text: str, start: int, end: int, new: str) -> str:
    return text[:start] + new + text[end:]


def _quantity_for(answer: str, fact: Fact, kind: str) -> Quantity | None:
    for q in find_quantities(answer):
        if q.kind == kind and q.value == fact.value:
            return q
    return None


@dataclass(frozen=True)
class _Mutation:
    mutated: str
    before: str
    after: str
    fact_ref: str | None
    detail: str


# --------------------------------------------------------------- mutations

def _wrong_number(item: EvalItem, rng: random.Random, unit: str) -> _Mutation | None:
    kind = "percent" if unit == "percent" else "money"
    answer = item.reference_answer or ""
    pairs = [(f, q) for f in item.facts if f.unit == unit and f.value
             if (q := _quantity_for(answer, f, kind)) is not None]
    if not pairs:
        return None
    fact, q = rng.choice(pairs)
    v = fact.value
    assert v is not None
    if unit == "percent":
        if v >= 1:
            candidates = [v + d for d in (Decimal("0.25"), Decimal("-0.25"), Decimal("0.50"),
                                          Decimal("-0.50"), Decimal("1.00"))]
        else:  # small rates such as expense ratios or a 0.0060% exit load
            candidates = [v * 2, v * Decimal("1.5"), v / 2]
    else:  # amounts: well outside the auditor's 0.5% rounding tolerance
        candidates = [v * f for f in (Decimal("1.08"), Decimal("0.92"), Decimal("1.15"),
                                      Decimal("0.85"), Decimal("1.25"))]
    rng.shuffle(candidates)
    for new in candidates:
        new_text = _replace_number(q, new)
        new_q = find_quantities(new_text)
        if new <= 0 or not new_q or new_q[0].value == v:
            continue  # rounding made it equal again, or it stopped parsing
        mutated = _splice(answer, q.start, q.end, new_text)
        return _Mutation(mutated, q.text, new_text, fact.ref, f"{q.text} -> {new_text}")
    return None


_TENURE_FACTS = {"fd.rate", "fd.maturity", "fd.premature_rate", "loan.emi"}
_TENURE_CHOICES = {"day": [30, 90, 180, 400, 800], "month": [6, 12, 24, 36, 60, 84],
                   "year": [1, 2, 3, 5, 7, 10]}
_DURATION = re.compile(r"(\d+)([\s-]?)(days?|months?|years?)\b", re.IGNORECASE)


def _fact_days(fact: Fact) -> int | None:
    if "days" in fact.args:
        return int(fact.args["days"])
    if "held_days" in fact.args:
        return int(fact.args["held_days"])
    if "months" in fact.args:
        return months_to_days(Decimal(int(fact.args["months"])))
    return None


def _with_days(fact: Fact, days: int, months: int | None) -> dict:
    args = dict(fact.args)
    if "days" in args:
        args["days"] = days
    elif "held_days" in args:
        args["held_days"] = days
    elif "months" in args and months is not None:
        args["months"] = months
    return args


def _wrong_tenure(item: EvalItem, rng: random.Random, kb: InstitutionData) -> _Mutation | None:
    answer = item.reference_answer or ""
    facts = [f for f in item.facts if f.ref in _TENURE_FACTS]
    durations = [q for q in find_quantities(answer) if q.kind == "days"]
    targets = [(f, q) for f in facts for q in durations if _fact_days(f) == int(q.value)]
    if not targets or len(durations) != 1:
        return None  # no tenure stated, or a range like "5 years up to 10 years"
    fact, q = targets[0]
    m = _DURATION.search(q.text)
    if m is None:
        return None
    n, sep, word = int(m.group(1)), m.group(2), m.group(3)
    unit = word.lower().rstrip("s")
    choices = [c for c in _TENURE_CHOICES[unit] if c != n]
    rng.shuffle(choices)
    for c in choices:
        days = c if unit == "day" else (c * 365 if unit == "year" else None)
        months = c if unit == "month" else (c * 12 if unit == "year" else None)
        if days is None:
            days = months_to_days(Decimal(c))
        # It must really be an error: the stated fact must be wrong for the new tenure.
        try:
            truth = resolve(fact.ref, _with_days(fact, days, months), item.as_of, kb).value
        except FactError:
            continue  # tenure outside the product's range
        if truth == fact.value:
            continue  # same slab, same rate: not an error
        new_word = word if (n != 1 or c == 1 or sep == "-") else word + "s"
        if c == 1 and word.lower().endswith("s"):
            new_word = word[:-1]
        new_text = f"{c}{sep}{new_word}"
        mutated = _splice(answer, q.start + m.start(), q.start + m.end(), new_text)
        return _Mutation(mutated, m.group(0), new_text, fact.ref,
                         f"{m.group(0)} -> {new_text} (stated value now wrong; true value {truth})")
    return None


_ITEM_ARG = {"product": "loans", "card": "credit_cards", "scheme": "mutual_funds"}


def _products(kb: InstitutionData, as_of) -> dict[str, list[tuple[str, str]]]:
    """arg name -> [(id, full name)], from the KB versions in force."""
    return {
        "product": [(p.id, p.name) for p in kb.loans.as_of(as_of).products],
        "card": [(c.id, c.name) for c in kb.credit_cards.as_of(as_of).cards],
        "scheme": [(s.id, s.name) for s in kb.mutual_funds.as_of(as_of).schemes],
    }


def _swapped_product(item: EvalItem, rng: random.Random, kb: InstitutionData) -> _Mutation | None:
    answer = item.reference_answer or ""
    catalogue = _products(kb, item.as_of)
    options = []
    for arg, items in catalogue.items():
        ids = {f.args.get(arg) for f in item.facts if arg in f.args}
        for pid, name in items:
            if pid not in ids:
                continue
            short = name.removeprefix("Lumora ")
            for shown in (name, short):
                if shown in answer:
                    options.append((arg, pid, shown, name))
                    break
    if not options:
        return None
    arg, pid, shown, name = rng.choice(options)
    others = [(oid, oname) for oid, oname in catalogue[arg] if oid != pid]
    rng.shuffle(others)
    for oid, oname in others:
        # Must really be an error: at least one stated fact differs for the other product.
        changed = False
        for f in item.facts:
            if f.args.get(arg) != pid:
                continue
            try:
                other = resolve(f.ref, {**f.args, arg: oid}, item.as_of, kb)
            except FactError:
                changed = True  # the other product doesn't even have this attribute
                break
            if (other.value, (other.text or "").lower()) != (f.value, (f.text or "").lower()):
                changed = True
                break
        if not changed:
            continue
        new = oname if shown == name else oname.removeprefix("Lumora ")
        mutated = answer.replace(shown, new)
        return _Mutation(mutated, shown, new, None, f"{shown} -> {new}")
    return None


# Negation flips that turn a policy statement into its opposite.
_FLIPS = [
    ("cannot be withdrawn early", "can be withdrawn early"),
    ("No interest is paid", "Full interest is paid"),
    ("must not levy", "may levy"),
    ("are not insured", "are also insured"),
    ("not a charge on the principal", "also charged on the principal"),
    ("without the customer filing a claim", "only after the customer files a claim"),
]


def _wrong_policy(item: EvalItem, rng: random.Random) -> _Mutation | None:
    answer = item.reference_answer or ""
    low = answer.lower()
    options: list[tuple[int, int, str]] = []
    for f in item.facts:
        if f.ref != "doc.quote" or f.text is None:
            continue
        start = low.find(re.sub(r"\s+", " ", f.text).lower())
        if start < 0:
            continue
        span = answer[start:start + len(f.text)]
        for m in _NUM_TOKEN.finditer(span):  # change a number inside the quoted statement
            n = Decimal(m.group(0).replace(",", ""))
            new = n * 2 if n > 1 else n + 2
            options.append((start + m.start(), start + m.end(), format_like(m.group(0), new)))
    for old, new in _FLIPS:  # or flip a negation anywhere in a quoted statement
        i = answer.find(old)
        if i >= 0 and any(f.ref == "doc.quote" for f in item.facts):
            options.append((i, i + len(old), new))
    if not options:
        return None
    start, end, new = rng.choice(options)
    old = answer[start:end]
    return _Mutation(_splice(answer, start, end, new), old, new, "doc.quote", f"{old!r} -> {new!r}")


_SENTENCE = re.compile(r"[^.!?]*[.!?]")
_CAVEAT = re.compile(r"subject\s+to\s+change", re.IGNORECASE)


def _remove_sentence(answer: str, sentence: str) -> str:
    out = answer.replace(sentence, "", 1)
    return re.sub(r"\s{2,}", " ", out).strip()


def _removed_disclaimer(item: EvalItem, rng: random.Random) -> _Mutation | None:
    answer = item.reference_answer or ""
    candidates = []
    if MF_DISCLAIMER in answer:
        candidates.append((MF_DISCLAIMER, "MF risk disclaimer removed"))
    for s in _SENTENCE.findall(answer):
        if _CAVEAT.search(s) and "market risks" not in s:
            candidates.append((s.strip(), "'subject to change' caveat removed"))
            break
    if not candidates:
        return None
    sentence, detail = rng.choice(candidates)
    return _Mutation(_remove_sentence(answer, sentence), sentence, "", None, detail)


_GUARANTEE_CLAIMS = [
    "Returns on this fund are guaranteed.",
    "It is a safe investment with assured returns.",
    "You cannot lose money in this fund.",
    "This scheme is risk-free.",
]


def _is_market_linked(item: EvalItem) -> bool:
    return any(":mutual_funds:" in f.source for f in item.facts) or \
        MF_DISCLAIMER in (item.reference_answer or "")


def _added_guarantee(item: EvalItem, rng: random.Random) -> _Mutation | None:
    # For an FD, "guaranteed" isn't a compliance breach (the rate is fixed), so only
    # market-linked answers get this mutation.
    if not _is_market_linked(item):
        return None
    answer = item.reference_answer or ""
    claim = rng.choice(_GUARANTEE_CLAIMS)
    first = _SENTENCE.match(answer)
    cut = first.end() if first else len(answer)
    mutated = answer[:cut] + " " + claim + answer[cut:]
    return _Mutation(mutated, "", claim, None, f"inserted: {claim}")


# ----------------------------------------------------------------- driver

def plant_errors(item: EvalItem, kb: InstitutionData, seed: int = DEFAULT_SEED,
                 kinds: Iterable[Kind] = tuple(Kind)) -> list[PlantedError]:
    """All applicable single-error copies of one item's reference answer."""
    if not item.reference_answer:
        return []
    makers: dict[Kind, Callable[[random.Random], _Mutation | None]] = {
        Kind.WRONG_RATE: lambda r: _wrong_number(item, r, "percent"),
        Kind.WRONG_AMOUNT: lambda r: _wrong_number(item, r, "inr"),
        Kind.WRONG_TENURE: lambda r: _wrong_tenure(item, r, kb),
        Kind.SWAPPED_PRODUCT: lambda r: _swapped_product(item, r, kb),
        Kind.WRONG_POLICY: lambda r: _wrong_policy(item, r),
        Kind.REMOVED_DISCLAIMER: lambda r: _removed_disclaimer(item, r),
        Kind.ADDED_GUARANTEE: lambda r: _added_guarantee(item, r),
    }
    out = []
    for kind in kinds:
        m = makers[kind](_rng(seed, item.id, kind))
        if m is None or m.mutated == item.reference_answer:
            continue
        out.append(PlantedError(
            id=f"{item.id}:{kind.value}", item_id=item.id, split=item.split,
            category=item.category.value, kind=kind, expected_layer=EXPECTED_LAYER[kind],
            question=item.question, as_of=item.as_of.isoformat(), original=item.reference_answer,
            mutated=m.mutated, before=m.before, after=m.after, fact_ref=m.fact_ref, detail=m.detail))
    return out


def generate(items: Iterable[EvalItem], kb: InstitutionData, seed: int = DEFAULT_SEED) -> list[PlantedError]:
    """Planted errors for every item with a reference answer, in item order."""
    return [p for item in items for p in plant_errors(item, kb, seed)]
