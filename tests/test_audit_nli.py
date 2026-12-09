"""NLI model wrapper + grounding checker."""

import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
import yaml

from sentinel.audit.grounding import (GroundingChecker, GroundingConfig, GroundVerdict, is_boilerplate,
                                      strip_boilerplate)
from sentinel.audit.nli import DEFAULT_MODEL_DIR, NLIScores, _softmax, read_label_order
from sentinel.generation.prompt import MF_DISCLAIMER, number_sources
from sentinel.retrieval.chunks import Chunk
from tests.fakes import FakeNLI

CAL = Path(__file__).resolve().parents[1] / "data" / "nli_calibration"
D = date(2026, 4, 1)
PERSONAL = Chunk("pl", "bank", "LOANS", "product_data", "Loans", "personal_loan",
                 "Lumora Personal Loan: fixed interest rate of 11.25% p.a. Maximum tenure 60 months. "
                 "Processing fee 2.00% of the loan amount.", D, None)
CAR = Chunk("cl", "bank", "LOANS", "product_data", "Loans", "car_loan",
            "Lumora Car Loan: fixed interest rate of 9.10% p.a. Maximum tenure 84 months. "
            "Processing fee Rs 3,000 flat.", D, None)
CARD = Chunk("cc", "bank", "CARDS", "product_data", "Cards", "prestige",
             "Lumora Prestige Card: annual fee Rs 2,999. Finance charges 3.40% per month.", D, None)
SOURCES = number_sources([PERSONAL, CAR, CARD])  # S1, S2, S3


# ---------- model wrapper ----------

def test_label_order_is_read_from_config(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"id2label": {"0": "CONTRADICTION", "1": "ENTAILMENT", "2": "NEUTRAL"}}))
    assert read_label_order(cfg) == {0: "contradiction", 1: "entailment", 2: "neutral"}


def test_unexpected_labels_fail_loudly(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"id2label": {"0": "LABEL_0", "1": "LABEL_1", "2": "LABEL_2"}}))
    with pytest.raises(ValueError):
        read_label_order(cfg)


def test_softmax_rows_sum_to_one_and_keep_order():
    p = _softmax(np.array([[2.0, 0.0, -1.0], [1000.0, 0.0, 0.0]]))  # large logit must not overflow
    assert np.allclose(p.sum(axis=1), 1.0)
    assert p[0].argmax() == 0 and p[1][0] == pytest.approx(1.0)


def test_scores_label():
    assert NLIScores(0.1, 0.8, 0.1).label == "contradiction"


# ---------- boilerplate ----------

@pytest.mark.parametrize("sentence", [
    "Please note that interest rates are subject to change.",
    MF_DISCLAIMER,
    "I do not have information on the exact EMI calculation for a Rs 5 lakh loan.",
    "For your own account details, please visit a branch or use net banking.",
])
def test_boilerplate_is_skipped(sentence):
    assert is_boilerplate(sentence)


@pytest.mark.parametrize("sentence, expected", [
    ("The annual fee of the Lumora Prestige Card is Rs 2,999 (subject to change).",
     "The annual fee of the Lumora Prestige Card is Rs 2,999."),
    ("The rate is 6.80% per annum, subject to change.", "The rate is 6.80% per annum."),
    ("The card has an annual fee of Rs 2,999, though please note that fees are subject to change.",
     "The card has an annual fee of Rs 2,999."),
    ("This fee is applied at the time of loan processing and rates are subject to change.",
     "This fee is applied at the time of loan processing."),
    # real answer, 2026-12-09: used to become "(fees exclude GST and are)."
    ("The fee is Rs 500 (fees exclude GST and are subject to change).", "The fee is Rs 500 (fees exclude GST)."),
])
def test_boilerplate_clause_is_removed_before_checking(sentence, expected):
    assert strip_boilerplate(sentence) == expected


def test_facts_are_not_skipped():
    assert not is_boilerplate("The processing fee is 2.00% of the loan amount.")
    assert not is_boilerplate("Mutual fund returns are not guaranteed.")


# ---------- grounding verdicts (fake model) ----------

def test_supported_with_evidence():
    nli = FakeNLI([("Personal Loan", "11.25%", (0.95, 0.02, 0.03))])
    [f] = GroundingChecker(nli).check(["The Lumora Personal Loan rate is 11.25% p.a."], SOURCES)
    assert f.verdict is GroundVerdict.SUPPORTED
    assert f.source_id == "S1" and "Personal Loan" in f.evidence


def test_contradicted_by_relevant_source():
    nli = FakeNLI([("Personal Loan", "84 months", (0.01, 0.97, 0.02))])
    [f] = GroundingChecker(nli).check(["The Lumora Personal Loan tenure is 84 months."], SOURCES)
    assert f.verdict is GroundVerdict.CONTRADICTED and f.source_id == "S1"


def test_irrelevant_sources_are_not_even_scored():
    """Real failure: the CAR loan source 'contradicted' a correct personal-loan sentence (0.99)."""
    nli = FakeNLI([("Car Loan", "", (0.0, 0.99, 0.01)), ("Prestige", "", (0.0, 0.99, 0.01))])
    [f] = GroundingChecker(nli).check(["The Lumora Personal Loan has a processing fee of 2.00%."], SOURCES)
    assert f.verdict is not GroundVerdict.CONTRADICTED
    scored = {p for p, _ in nli.pairs}
    assert all("Personal Loan" in p for p in scored)
    assert not any("Prestige" in p for p in scored)


def test_entailment_from_another_product_does_not_count():
    """Real failure: 'Bluechip has a Low riskometer' was 'entailed' by ANOTHER fund's line."""
    nli = FakeNLI([("Prestige", "", (0.99, 0.0, 0.01))])
    [f] = GroundingChecker(nli).check(["The Lumora Personal Loan has no processing fee."], SOURCES)
    assert f.verdict is GroundVerdict.NOT_MENTIONED


def test_sentence_sharing_no_words_with_sources_skips_the_model():
    nli = FakeNLI()
    [f] = GroundingChecker(nli).check(["Branches open at nine on weekdays."], SOURCES)
    assert f.verdict is GroundVerdict.NOT_MENTIONED and nli.pairs == []


def test_boilerplate_clause_is_stripped_before_scoring():
    nli = FakeNLI([("Prestige", "Rs 2,999.", (0.9, 0.05, 0.05))])
    [f] = GroundingChecker(nli).check(
        ["The Lumora Prestige Card annual fee is Rs 2,999 (subject to change)."], SOURCES)
    assert f.verdict is GroundVerdict.SUPPORTED
    assert "subject to change" not in nli.pairs[0][1]


def test_skipped_sentences_keep_their_position():
    nli = FakeNLI([("Personal Loan", "60 months", (0.9, 0.05, 0.05))])
    findings = GroundingChecker(nli).check(
        ["Please note that rates are subject to change.", "The Lumora Personal Loan runs up to 60 months."],
        SOURCES)
    assert [f.verdict for f in findings] == [GroundVerdict.SKIPPED, GroundVerdict.SUPPORTED]
    assert [f.index for f in findings] == [0, 1]


def test_too_long_source_is_checked_in_windows():
    nli = FakeNLI([("Lumora Personal Loan: Maximum tenure 60 months.", "60 months", (0.9, 0.05, 0.05))],
                  max_tokens=70)  # the whole chunk no longer fits next to a sentence
    [f] = GroundingChecker(nli).check(["The Lumora Personal Loan tenure is 60 months."], SOURCES)
    assert f.verdict is GroundVerdict.SUPPORTED
    assert f.evidence == "Lumora Personal Loan: Maximum tenure 60 months."
    assert PERSONAL.content not in {p for p, _ in nli.pairs}


def test_thresholds_come_from_config():
    nli = FakeNLI([("Personal Loan", "", (0.35, 0.1, 0.55))])
    sent = ["The Lumora Personal Loan rate is 11.25%."]
    assert GroundingChecker(nli, GroundingConfig(support_threshold=0.3)).check(sent, SOURCES)[0].verdict \
        is GroundVerdict.SUPPORTED
    assert GroundingChecker(nli, GroundingConfig(support_threshold=0.5)).check(sent, SOURCES)[0].verdict \
        is GroundVerdict.NOT_MENTIONED


# ---------- calibration data ----------

def test_calibration_set_is_consistent():
    raw = (CAL / "raw_answers.jsonl").read_text(encoding="utf-8").splitlines()
    items = yaml.safe_load((CAL / "labelled.yaml").read_text(encoding="utf-8"))["items"]
    assert len(items) >= 80
    for it in items:
        assert it["label"] in {"supported", "contradicted", "not_mentioned", "skip"}
        assert 0 <= it["q"] < len(raw) and json.loads(raw[it["q"]])["sources"]
    real = [it for it in items if it["origin"] not in {"mutated", "fabricated"}]
    answers = {json.loads(line)["candidates"][0]["answer"] for line in raw if json.loads(line)["candidates"]}
    answers |= {c["answer"] for line in raw for c in json.loads(line)["candidates"]}
    for it in real:  # "real" sentences really come from a saved model answer
        assert any(it["sentence"] in a for a in answers), it["sentence"]


# ---------- real ONNX model (skipped until scripts/export_nli.py has run) ----------

needs_model = pytest.mark.skipif(not (DEFAULT_MODEL_DIR / "model_int8.onnx").exists(),
                                 reason="run scripts/export_nli.py first")


@pytest.fixture(scope="module")
def onnx_model():
    from sentinel.audit.nli import OnnxNLIModel
    return OnnxNLIModel()


@needs_model
def test_real_model_entails_and_contradicts(onnx_model):
    premise = "Lumora Bank offers 7.10% p.a. on a 1 year fixed deposit."
    ok, bad = onnx_model.predict_batch([(premise, "The 1 year FD rate is 7.10%."),
                                        (premise, "The 1 year FD rate is 8.25%.")])
    assert ok.label == "entailment" and bad.label == "contradiction"


@needs_model
def test_real_model_batch_order_is_preserved(onnx_model):
    """predict_batch sorts pairs by length internally; results must come back in caller order.

    Scores are compared with a small tolerance: with DYNAMIC int8 quantization the
    activation scale is computed per batch, so batch neighbours shift scores slightly
    (measured: up to 0.003; fp32 gives identical numbers). Labels never changed.
    """
    long_p = PERSONAL.content + " " + CAR.content
    pairs = [(long_p, "The personal loan rate is 11.25%."),            # entailment, longest
             ("Fee is Rs 2,999.", "The branch opens at 9 am."),        # neutral, shortest
             (CARD.content, "Finance charges are 9% per month.")]      # contradiction
    batched = onnx_model.predict_batch(pairs)
    single = [onnx_model.predict_batch([p])[0] for p in pairs]
    assert [b.label for b in batched] == ["entailment", "neutral", "contradiction"]
    for b, s in zip(batched, single):
        assert b.entailment == pytest.approx(s.entailment, abs=0.02)


@needs_model
def test_real_model_on_real_sources(onnx_model):
    checker = GroundingChecker(onnx_model)
    findings = checker.check([
        "The processing fee for the Lumora Personal Loan is 2.00% of the loan amount.",  # real, true
        "The maximum tenure for a Lumora Personal Loan is 84 months.",                   # mutated
        "Please note that all fees and rates are subject to change.",                     # boilerplate
    ], SOURCES)
    assert [f.verdict for f in findings] == [GroundVerdict.SUPPORTED, GroundVerdict.CONTRADICTED,
                                             GroundVerdict.SKIPPED]


def test_hedges_without_numbers_are_skipped_but_numbers_are_checked():
    # real gpt-oss sentence, 2026-12-09
    assert is_boilerplate("This is an approximation; the exact amount may vary based on rounding and any "
                          "applicable fees.")
    assert not is_boilerplate("The estimated EMI is about Rs 16,500 per month.")
