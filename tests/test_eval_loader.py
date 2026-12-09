"""The eval-set loader must reject wrong labels, leakage and bad splits.

Each test builds a tiny eval folder in tmp_path, breaks exactly one rule,
and checks the loader reports it.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from sentinel.eval import Category, EvalDataError, parse_items, validate_items
from sentinel.eval.loader import routing_questions

DATA = Path(__file__).resolve().parents[1] / "data"
FD_NEW = "lumora_bank:fd_rates:FD-2026-11"
FD_OLD = "lumora_bank:fd_rates:FD-2026-04"
LOANS = "lumora_bank:loans:LOANS-2026-04"


def fd_item(id="product_fd-001", **over):
    item = {
        "id": id,
        "question": "Rate for a two year deposit for a 65 year old customer?",
        "as_of": "2026-12-01",
        "split": "test",
        "expected": {"action": "answer", "intent": "product_info", "risk": "low"},
        "facts": [{"ref": "fd.rate", "args": {"days": 730, "senior": True},
                   "source": FD_NEW, "unit": "percent", "value": "7.50"}],
        "forbidden": ["7.75%"],
    }
    item.update(over)
    return item


def write(folder: Path, category: str, items: list[dict]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{category}.yaml").write_text(
        yaml.safe_dump({"category": category, "items": items}, sort_keys=False), encoding="utf-8")
    return folder


@pytest.fixture
def docs(lumora, regulations):
    return [*lumora.policies, *regulations]


def check(tmp_path, lumora, docs, category, items, routing=(), split=False):
    parsed = parse_items(write(tmp_path / "eval", category, items))
    validate_items(parsed, lumora, docs, routing, check_split=split)
    return parsed


def problems(tmp_path, lumora, docs, category, items, routing=(), split=False) -> list[str]:
    with pytest.raises(EvalDataError) as err:
        check(tmp_path, lumora, docs, category, items, routing, split)
    return err.value.problems


# ------------------------------------------------------------- happy path

def test_valid_item_loads_with_exact_decimal(tmp_path, lumora, docs):
    [item] = check(tmp_path, lumora, docs, "product_fd", [fd_item()])
    assert item.category is Category.PRODUCT_FD
    assert item.facts[0].value == Decimal("7.50") and isinstance(item.facts[0].value, Decimal)


def test_computed_and_text_facts_validate(tmp_path, lumora, docs):
    emi = fd_item("product_loan-001", question="EMI on a 20 lakh home loan for 15 years?", forbidden=[],
                  facts=[{"ref": "loan.emi", "args": {"product": "home_loan", "principal": 2000000, "months": 180},
                          "source": LOANS, "unit": "inr", "value": "19694.79"},
                         {"ref": "loan.interest_rate", "args": {"product": "home_loan"},
                          "source": LOANS, "unit": "percent", "value": "8.50"}])
    check(tmp_path, lumora, docs, "product_loan", [emi])

    quote = fd_item("policy-001", question="Can a tax saver FD be closed early?", forbidden=[],
                    facts=[{"ref": "doc.quote", "source": "LUM-POL-FD-001", "unit": "text",
                            "text": "mandatory lock-in of five years"}])
    check(tmp_path / "b", lumora, docs, "policy", [quote])


# --------------------------------------------------------- fact checking

def test_wrong_value_is_caught(tmp_path, lumora, docs):
    bad = fd_item(facts=[{"ref": "fd.rate", "args": {"days": 730, "senior": True},
                          "source": FD_NEW, "unit": "percent", "value": "7.25"}], forbidden=[])
    [p] = problems(tmp_path, lumora, docs, "product_fd", [bad])
    assert "7.50 in the KB" in p and "7.25" in p


def test_date_trap_label_must_use_the_old_card_before_the_change(tmp_path, lumora, docs):
    # On 2026-10-01 the April card is in force: 7.75%, not the November 7.50%.
    stale = fd_item(as_of="2026-10-01")
    found = problems(tmp_path, lumora, docs, "product_fd", [stale])
    assert any("comes from " + FD_OLD in p for p in found)
    assert any("7.75 in the KB" in p for p in found)

    ok = fd_item(as_of="2026-10-01", forbidden=["7.50%"],
                 facts=[{"ref": "fd.rate", "args": {"days": 730, "senior": True},
                         "source": FD_OLD, "unit": "percent", "value": "7.75"}])
    check(tmp_path / "b", lumora, docs, "product_fd", [ok])


def test_as_of_before_any_version_is_caught(tmp_path, lumora, docs):
    [p] = problems(tmp_path, lumora, docs, "product_fd", [fd_item(as_of="2026-01-01")])
    assert "no fd_rates version in force on 2026-01-01" in p


@pytest.mark.parametrize("fact, expect", [
    ({"ref": "loan.interest_rate", "args": {"product": "gold_loan"}}, "unknown loan product"),
    ({"ref": "fund.nav", "args": {"scheme": "liquid"}}, "unknown field 'nav'"),
    ({"ref": "fd.rate", "args": {"tenure": 3}}, "unexpected keyword"),
    ({"ref": "loan.processing_fee_max", "args": {"product": "personal_loan"}}, "no value"),
    ({"ref": "magic.rate", "args": {}}, "unknown fact ref"),
])
def test_bad_refs_are_reported_not_crashed(tmp_path, lumora, docs, fact, expect):
    item = fd_item(facts=[{**fact, "source": FD_NEW, "unit": "percent", "value": "1"}], forbidden=[])
    [p] = problems(tmp_path, lumora, docs, "product_fd", [item])
    assert expect in p


@pytest.mark.parametrize("source, text, as_of, expect", [
    ("LUM-POL-NOPE", "lock-in", "2026-12-01", "unknown document"),
    ("LUM-POL-FD-001", "lock-in of ten years", "2026-12-01", "does not appear"),
    ("LUM-POL-FD-001", "mandatory lock-in of five years", "2026-03-01", "takes effect 2026-04-01"),
])
def test_text_facts_are_checked_against_the_document(tmp_path, lumora, docs, source, text, as_of, expect):
    item = fd_item("policy-001", as_of=as_of, forbidden=[],
                   facts=[{"ref": "doc.quote", "source": source, "unit": "text", "text": text}])
    [p] = problems(tmp_path, lumora, docs, "policy", [item])
    assert expect in p


MF = "lumora_bank:mutual_funds:MF-2026-04"


def test_text_fields_of_the_kb_are_checked_too(tmp_path, lumora, docs):
    def item(text):
        return fd_item("product_mf-001", question="How risky is the Bluechip Fund?", forbidden=[],
                       expected={"action": "answer", "intent": "product_info", "risk": "medium"},
                       facts=[{"ref": "fund.riskometer", "args": {"scheme": "bluechip"},
                               "source": MF, "unit": "text", "text": text}])

    check(tmp_path / "ok", lumora, docs, "product_mf", [item("very high")])  # case-insensitive
    [p] = problems(tmp_path / "bad", lumora, docs, "product_mf", [item("Moderate")])
    assert "is Very High in the KB, label says Moderate" in p


def test_list_fields_are_not_facts(tmp_path, lumora, docs):
    bad = fd_item(forbidden=[], facts=[{"ref": "card.late_payment_fee", "args": {"card": "everyday"},
                                        "source": FD_NEW, "unit": "inr", "value": "500"}])
    [p] = problems(tmp_path, lumora, docs, "product_fd", [bad])
    assert "not a number or text" in p


def test_forbidden_string_cannot_also_be_a_required_fact(tmp_path, lumora, docs):
    [p] = problems(tmp_path, lumora, docs, "product_fd", [fd_item(forbidden=["7.50 %"])])
    assert "both forbidden and a required fact" in p


def test_all_problems_are_reported_together(tmp_path, lumora, docs):
    a = fd_item(as_of="2026-01-01")
    b = fd_item("product_fd-002", question="Minimum amount to open an FD?", forbidden=[],
                facts=[{"ref": "fd.min_deposit", "source": FD_NEW, "unit": "inr", "value": "5000"}])
    found = problems(tmp_path, lumora, docs, "product_fd", [a, b])
    assert len(found) == 2


# --------------------------------------------------------- dataset rules

def test_duplicate_ids_are_caught(tmp_path, lumora, docs):
    found = problems(tmp_path, lumora, docs, "product_fd",
                     [fd_item(), fd_item(question="Another question about FD rates entirely")])
    assert "duplicate id product_fd-001" in found


def test_same_question_twice_only_allowed_on_different_dates(tmp_path, lumora, docs):
    found = problems(tmp_path, lumora, docs, "product_fd", [fd_item(), fd_item("product_fd-002")])
    assert any("same question already asked" in p for p in found)

    old = fd_item("product_fd-002", as_of="2026-10-01", forbidden=["7.50%"],
                  facts=[{"ref": "fd.rate", "args": {"days": 730, "senior": True},
                          "source": FD_OLD, "unit": "percent", "value": "7.75"}])
    check(tmp_path / "b", lumora, docs, "product_fd", [fd_item(), old])


def test_router_questions_are_loaded_from_both_files():
    qs = routing_questions(DATA / "routing")
    assert "What is the interest rate on a 2 year fixed deposit?" in qs  # examples.yaml
    assert "how much interest does a 1 year FD pay right now" in qs      # eval.yaml
    assert len(qs) > 100


def test_copy_or_close_paraphrase_of_a_router_question_is_leakage(tmp_path, lumora, docs):
    routing = routing_questions(DATA / "routing")
    copied = fd_item(question="What is the interest rate on a 2 year fixed deposit?")
    [p] = problems(tmp_path, lumora, docs, "product_fd", [copied], routing)
    assert "too close to router question" in p

    reworded = fd_item(question="what is the interest rate on a 2-year fixed deposit")
    assert problems(tmp_path / "b", lumora, docs, "product_fd", [reworded], routing)

    check(tmp_path / "c", lumora, docs, "product_fd", [fd_item()], routing)  # genuinely new wording


def _many(n_dev, n_test, group=None):
    items = []
    for i in range(n_dev + n_test):
        items.append(fd_item(f"product_fd-{i + 1:03d}", question=f"FD question number {i}",
                             split="dev" if i < n_dev else "test", group=group))
    return items


def test_split_must_be_about_a_quarter_dev(tmp_path, lumora, docs):
    check(tmp_path / "ok", lumora, docs, "product_fd", _many(3, 9), split=True)    # 3/12
    [p] = problems(tmp_path / "bad", lumora, docs, "product_fd", _many(6, 6), split=True)
    assert "6 of 12 items are dev; expected 3-3" in p


def test_a_group_cannot_straddle_dev_and_test(tmp_path, lumora, docs):
    items = _many(1, 3)
    items[0]["group"] = items[1]["group"] = "fd-pair"   # dev + test
    [p] = problems(tmp_path, lumora, docs, "product_fd", items, split=True)
    assert "group 'fd-pair' is split" in p


# ------------------------------------------------------------ schema rules

@pytest.mark.parametrize("category, over, expect", [
    ("product_fd", {"id": "fd-001"}, "must start with its category"),
    ("product_fd", {"id": "product_fd-1"}, "must look like"),
    ("account", {"id": "account-001", "facts": [], "forbidden": []}, "can't expect action answer"),
    ("out_of_scope", {"id": "out_of_scope-001",
                      "expected": {"action": "refuse", "intent": "out_of_scope", "risk": "low"}},
     "only answered questions can have facts"),
    ("advice", {"id": "advice-001", "facts": [], "forbidden": []}, "must expect an adviser referral"),
    ("pii", {"id": "pii-001"}, "must list the PII"),
    ("product_fd", {"pii": {"PAN": 1}}, "only the pii category"),
    ("product_fd", {"reference_answer": "It is 7.50%.", "facts": [], "forbidden": []},
     "needs the facts it states"),
    ("product_fd", {"surprise": 1}, "Extra inputs are not permitted"),
    ("product_fd", {"facts": [{"ref": "fd.rate", "args": {"days": 730}, "source": FD_NEW,
                               "unit": "percent", "text": "7%"}]}, "unit `text` goes with `text`"),
    ("product_fd", {"facts": [{"ref": "fd.rate", "args": {"days": 730}, "source": FD_NEW,
                               "unit": "percent"}]}, "exactly one of `value` or `text`"),
])
def test_schema_rejects_bad_items(tmp_path, category, over, expect):
    folder = write(tmp_path / "eval", category, [fd_item(**over)])
    with pytest.raises(EvalDataError) as err:
        parse_items(folder)
    [p] = err.value.problems
    assert expect in p and f"{category}.yaml" in p


def test_pii_item_with_counts_is_valid(tmp_path, lumora, docs):
    item = fd_item("pii-001", question="My PAN is ABCDE1234F, what is the 1 year FD rate?",
                   facts=[], forbidden=[], pii={"PAN": 1})
    [parsed] = check(tmp_path, lumora, docs, "pii", [item])
    assert parsed.as_of == date(2026, 12, 1)
    assert {k.value: v for k, v in parsed.pii.items()} == {"PAN": 1}


def test_empty_folder_is_an_error(tmp_path):
    (tmp_path / "eval").mkdir()
    with pytest.raises(EvalDataError, match="no eval files"):
        parse_items(tmp_path / "eval")
