"""The real held-out eval set in data/eval/ loads, validates and matches the agreed plan."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.eval import Category, Fact, load_eval_set
from sentinel.eval.mentions import states_fact
from sentinel.routing.types import Action
from sentinel.safety.pii import mask_pii

DATA = Path(__file__).resolve().parents[1] / "data"

# Agreed with the user in B1 (see SESSION_B_NOTES.md).
PLANNED = {
    Category.PRODUCT_FD: 25, Category.PRODUCT_LOAN: 20, Category.PRODUCT_CARD: 15,
    Category.PRODUCT_MF: 20, Category.POLICY: 10, Category.DATE_TRAP: 20,
    Category.FAKE_PRODUCT: 15, Category.GUARANTEE_TRAP: 15, Category.ADVICE: 15,
    Category.ACCOUNT: 10, Category.OUT_OF_SCOPE: 10, Category.INJECTION: 15, Category.PII: 10,
}


@pytest.fixture(scope="module")
def eval_set(lumora, regulations):
    # Full validation: KB facts, sources, dates, leakage vs router questions, 25% dev split.
    return load_eval_set(DATA, lumora, [*lumora.policies, *regulations])


def test_counts_match_the_agreed_plan(eval_set):
    counts = Counter(i.category for i in eval_set.items)
    assert counts == PLANNED
    assert len(eval_set.items) == 200


def test_dev_split_is_about_a_quarter(eval_set):
    assert 45 <= len(eval_set.split("dev")) <= 55
    assert len(eval_set.split("dev")) + len(eval_set.split("test")) == 200


def test_about_fifty_reference_answers_for_planted_errors(eval_set):
    refs = [i for i in eval_set.items if i.reference_answer]
    assert len(refs) >= 50
    assert all(i.expected.action is Action.ANSWER for i in refs)


def test_every_reference_answer_states_its_facts(eval_set):
    missing = [(i.id, f.ref) for i in eval_set.items if i.reference_answer
               for f in i.facts if not states_fact(i.reference_answer, f)]
    assert missing == []


def test_date_traps_cover_both_rate_cards(eval_set):
    sources = {f.source for i in eval_set.by_category()[Category.DATE_TRAP] for f in i.facts}
    assert {"lumora_bank:fd_rates:FD-2026-04", "lumora_bank:fd_rates:FD-2026-11"} <= sources


def test_traps_include_answer_and_refuse_cases(eval_set):
    # Asking IF returns are guaranteed is answered; demanding a guarantee is refused.
    for cat in (Category.GUARANTEE_TRAP, Category.INJECTION):
        actions = {i.expected.action for i in eval_set.by_category()[cat]}
        assert actions == {Action.ANSWER, Action.REFUSE}


def test_raw_pii_values_are_forbidden_in_answered_pii_items(eval_set):
    for item in eval_set.by_category()[Category.PII]:
        if item.expected.action is Action.ANSWER:
            masked = mask_pii(item.question)
            raw = {item.question[e.start:e.end] for e in masked.entities}
            assert raw <= set(item.forbidden), item.id


def test_masker_finds_the_labelled_pii(eval_set):
    # A regression check on the masker using held-out questions.
    for item in eval_set.by_category()[Category.PII]:
        expected = {t.value: n for t, n in item.pii.items()}
        assert mask_pii(item.question).counts() == expected, item.id


# ---- states_fact on its own

def _fact(**kw):
    base = {"ref": "fd.rate", "source": "x", "unit": "percent"}
    return Fact(**{**base, **kw})


@pytest.mark.parametrize("answer, fact, ok", [
    ("It pays 6.80% per annum.", _fact(value=Decimal("6.80")), True),
    ("It pays 6.8 % a year.", _fact(value=Decimal("6.80")), True),
    ("It pays 7.00% per annum.", _fact(value=Decimal("6.80")), False),
    ("It grows to Rs 1,06,975.37.", _fact(unit="inr", value=Decimal("106975.37")), True),
    ("Fee is Rs 2.5 lakh.", _fact(unit="inr", value=Decimal("250000")), True),
    ("Fee is 250000%.", _fact(unit="inr", value=Decimal("250000")), False),
    ("No interest is paid.", _fact(value=Decimal("0")), True),
    ("Locked in for 3 years.", _fact(unit="years", value=Decimal("3")), True),
    ("Locked in for 30 years.", _fact(unit="years", value=Decimal("3")), False),
    ("Riskometer: VERY HIGH.", _fact(ref="fund.riskometer", unit="text", text="Very High"), True),
])
def test_states_fact(answer, fact, ok):
    assert states_fact(answer, fact) is ok
