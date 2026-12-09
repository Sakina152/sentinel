"""Planted-error generator: one real, recorded, reproducible error per copy."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.audit.quantities import find_quantities
from sentinel.eval import EvalItem, load_eval_set
from sentinel.eval.planted import (DEFAULT_SEED, EXPECTED_LAYER, Kind, format_like, generate,
                                   plant_errors)
from sentinel.generation.prompt import MF_DISCLAIMER

DATA = Path(__file__).resolve().parents[1] / "data"
FD_NEW = "lumora_bank:fd_rates:FD-2026-11"
CARDS = "lumora_bank:credit_cards:CARDS-2026-04"
MF = "lumora_bank:mutual_funds:MF-2026-04"


@pytest.fixture(scope="module")
def eval_set(lumora, regulations):
    return load_eval_set(DATA, lumora, [*lumora.policies, *regulations])


@pytest.fixture(scope="module")
def planted(eval_set, lumora):
    return generate(eval_set.items, lumora)


def item(answer, facts, category="product_fd", **over):
    base = dict(id=f"{category}-900", question="test question?", as_of="2026-12-01", category=category, split="test",
                expected={"action": "answer", "intent": "product_info", "risk": "low"},
                facts=facts, reference_answer=answer)
    return EvalItem(**{**base, **over})


def fd_rate(days, value):
    return {"ref": "fd.rate", "args": {"days": days}, "source": FD_NEW, "unit": "percent", "value": value}


# ------------------------------------------------------------- formatting

@pytest.mark.parametrize("like, value, out", [
    ("6.80", Decimal("7.05"), "7.05"),
    ("1,06,975.37", Decimal("123021.6755"), "1,23,021.68"),
    ("2,999", Decimal("2759.08"), "2,759"),
    ("29,500", Decimal("10000000"), "1,00,00,000"),
    ("500", Decimal("460"), "460"),
])
def test_format_like_keeps_style_and_indian_grouping(like, value, out):
    assert format_like(like, value) == out


# ---------------------------------------------------------- reproducible

def test_same_seed_same_output_and_order_does_not_matter(eval_set, lumora, planted):
    again = generate(list(reversed(eval_set.items)), lumora)
    assert sorted(planted, key=lambda p: p.id) == sorted(again, key=lambda p: p.id)


def test_a_different_seed_gives_different_errors(eval_set, lumora, planted):
    other = {p.id: p.mutated for p in generate(eval_set.items, lumora, seed=DEFAULT_SEED + 1)}
    assert any(other.get(p.id) != p.mutated for p in planted)


# ------------------------------------------------------ one real error each

def test_every_copy_differs_from_the_original_by_exactly_the_recorded_change(planted):
    for p in planted:
        assert p.mutated != p.original, p.id
        if p.kind is Kind.SWAPPED_PRODUCT:
            assert p.mutated == p.original.replace(p.before, p.after), p.id
        elif p.kind is Kind.REMOVED_DISCLAIMER:
            assert p.before in p.original and p.before not in p.mutated, p.id
            assert len(p.mutated) < len(p.original)
        elif p.kind is Kind.ADDED_GUARANTEE:
            assert p.mutated.replace(" " + p.after, "", 1) == p.original, p.id
        else:  # number, tenure and policy changes: one span replaced
            assert p.mutated == p.original.replace(p.before, p.after, 1), p.id


def test_number_errors_really_change_the_value(planted):
    for p in planted:
        if p.kind not in (Kind.WRONG_RATE, Kind.WRONG_AMOUNT):
            continue
        [old], [new] = find_quantities(p.before), find_quantities(p.after)
        assert old.kind == new.kind
        assert new.value != old.value, p.id
        if p.kind is Kind.WRONG_AMOUNT:  # beyond the auditor's 0.5% rounding tolerance
            assert abs(new.value - old.value) / old.value > Decimal("0.05"), p.id


def test_records_are_complete(planted):
    assert len({p.id for p in planted}) == len(planted)
    for p in planted:
        assert p.expected_layer == EXPECTED_LAYER[p.kind]
        assert p.split in ("dev", "test") and p.detail
    numeric = [p for p in planted if p.expected_layer == "numeric"]
    assert all(p.fact_ref for p in numeric)


# ------------------------------------------------ "is it really an error?"

def test_tenure_is_never_moved_within_the_same_rate_slab(lumora):
    # 50 days and 90 days are both in the 46-179 day slab (5.00%): not an error.
    it = item("A 50 day deposit earns 5.00% per annum. Rates are subject to change.", [fd_rate(50, "5.00")])
    for seed in range(40):
        [p] = plant_errors(it, lumora, seed=seed, kinds=[Kind.WRONG_TENURE])
        assert p.after != "90 day", seed


def test_tenure_ranges_are_not_mutated(lumora):
    it = item("Deposits from 5 years up to 10 years earn 6.50% per annum.", [fd_rate(3650, "6.50")])
    assert plant_errors(it, lumora, kinds=[Kind.WRONG_TENURE]) == []


def test_swapping_products_with_identical_terms_is_skipped(lumora):
    # Everyday and Prestige have the same late-fee tiers, so the swap isn't an error.
    fact = {"ref": "card.late_fee", "args": {"card": "everyday", "due": 3000}, "source": CARDS,
            "unit": "inr", "value": "500"}
    it = item("On the Lumora Everyday Card the late fee is Rs 500.", [fact], category="product_card")
    assert plant_errors(it, lumora, kinds=[Kind.SWAPPED_PRODUCT]) == []


def test_swapping_products_with_different_terms_is_planted(lumora):
    fact = {"ref": "card.annual_fee", "args": {"card": "everyday"}, "source": CARDS,
            "unit": "inr", "value": "499"}
    it = item("The Lumora Everyday Card costs Rs 499 a year.", [fact], category="product_card")
    [p] = plant_errors(it, lumora, kinds=[Kind.SWAPPED_PRODUCT])
    assert p.mutated == "The Lumora Prestige Card costs Rs 499 a year."


def test_guarantee_is_only_planted_in_market_linked_answers(lumora):
    fd = item("A 1 year deposit earns 6.80% per annum. Rates are subject to change.", [fd_rate(365, "6.80")])
    assert plant_errors(fd, lumora, kinds=[Kind.ADDED_GUARANTEE]) == []

    mf_fact = {"ref": "fund.min_sip", "args": {"scheme": "bluechip"}, "source": MF, "unit": "inr", "value": "500"}
    mf = item(f"The Bluechip Fund SIP starts at Rs 500. {MF_DISCLAIMER}", [mf_fact], category="product_mf",
              expected={"action": "answer", "intent": "product_info", "risk": "medium"})
    [p] = plant_errors(mf, lumora, kinds=[Kind.ADDED_GUARANTEE])
    assert p.mutated.startswith("The Bluechip Fund SIP starts at Rs 500. " + p.after)


def test_a_wrong_value_that_rounds_back_to_the_original_is_not_used(lumora):
    # 0.01% halved is 0.005%, shown with 2 decimals as "0.01%": no error at all.
    fact = {"ref": "fund.expense_ratio_direct", "args": {"scheme": "liquid"}, "source": MF,
            "unit": "percent", "value": "0.01"}
    it = item("Its expense ratio is 0.01% per annum.", [fact], category="product_mf",
              expected={"action": "answer", "intent": "product_info", "risk": "medium"})
    for seed in range(30):
        [p] = plant_errors(it, lumora, seed=seed, kinds=[Kind.WRONG_RATE])
        assert p.after != "0.01%", seed


def test_policy_statements_are_contradicted(lumora):
    quote = {"ref": "doc.quote", "source": "LUM-POL-FD-001", "unit": "text",
             "text": "No interest is paid on deposits closed within 7 days of opening"}
    it = item("No. No interest is paid on deposits closed within 7 days of opening.", [quote])
    seen = {plant_errors(it, lumora, seed=s, kinds=[Kind.WRONG_POLICY])[0].after for s in range(30)}
    assert seen == {"14", "Full interest is paid"}  # number changed, or negation flipped


def test_items_without_reference_answers_get_nothing(lumora):
    it = item(None, [fd_rate(365, "6.80")])
    assert plant_errors(it, lumora) == []


# ------------------------------------------------------- the real dataset

def test_real_set_covers_all_kinds_and_every_reference_answer(eval_set, planted):
    kinds = Counter(p.kind for p in planted)
    assert set(kinds) == set(Kind)
    assert len(planted) >= 120
    refs = {i.id for i in eval_set.items if i.reference_answer}
    assert {p.item_id for p in planted} == refs


def test_planted_errors_keep_the_item_split(eval_set, planted):
    split = {i.id: i.split for i in eval_set.items}
    assert all(p.split == split[p.item_id] for p in planted)
