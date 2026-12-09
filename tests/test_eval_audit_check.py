"""The eval's bridge to the deterministic audit: records are built correctly.

These tests check the wiring, not the auditor's quality. The catch-rate numbers
are measured by scripts/eval_data_check.py and are expected to change when the
audit improves, so they are not pinned here.
"""

from pathlib import Path

import pytest

from sentinel.eval import load_eval_set
from sentinel.eval.audit_check import audit_text, expected_route, run_checks
from sentinel.eval.metrics import catch_report
from sentinel.eval.planted import Kind, generate, plant_errors
from sentinel.audit.numeric import NumericChecker

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def eval_set(lumora, regulations):
    return load_eval_set(DATA, lumora, [*lumora.policies, *regulations])


@pytest.fixture(scope="module")
def items(eval_set):
    return {i.id: i for i in eval_set.items}


@pytest.fixture(scope="module")
def checker(lumora):
    return NumericChecker(lumora)


def test_a_correct_answer_is_clean(items, checker):
    out = audit_text(items["product_fd-001"].reference_answer, items["product_fd-001"], checker)
    assert out.flagged_by == frozenset() and out.summary() == "clean"


def test_a_planted_wrong_rate_is_flagged_by_numeric(items, checker, lumora):
    [p] = plant_errors(items["date_trap-001"], lumora, kinds=[Kind.WRONG_RATE])
    out = audit_text(p.mutated, items["date_trap-001"], checker)
    assert "numeric" in out.flagged_by
    assert "contradicted" in out.summary()


def test_a_removed_disclaimer_is_flagged_by_compliance(items, checker, lumora):
    [p] = plant_errors(items["product_mf-012"], lumora, kinds=[Kind.REMOVED_DISCLAIMER])
    out = audit_text(p.mutated, items["product_mf-012"], checker)
    assert out.flagged_by == frozenset({"compliance"})
    assert "MF_DISCLAIMER" in out.summary()


def test_the_labelled_route_is_used_for_compliance(items):
    route = expected_route(items["advice-001"])
    assert route.requires_referral and route.risk.value == "high"


def test_run_checks_builds_one_record_per_reference_and_planted_answer(eval_set, lumora):
    planted = generate(eval_set.items, lumora)
    checks, outcomes = run_checks(eval_set.items, planted, lumora)
    clean = [c for c in checks if not c.has_error]
    assert len(clean) == sum(1 for i in eval_set.items if i.reference_answer)
    assert len(checks) - len(clean) == len(planted)
    assert set(outcomes) == {c.id for c in checks}
    for c in checks:
        assert c.flagged_by <= {"numeric", "compliance"}
        assert (c.kind is None) == (not c.has_error)

    # Sanity, not a target: the deterministic layers catch most numeric/compliance errors.
    rep = catch_report(checks)
    assert rep.by_kind["wrong_amount"].value > 0.5 and rep.by_kind["removed_disclaimer"].value > 0.5
