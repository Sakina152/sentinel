"""The LangGraph audit workflow end to end: real numeric + compliance checks,
fake NLI model, fake repair model. No network."""

import json
from datetime import date

import pytest

from sentinel.audit.decision import FALLBACK_REPLY, SUBJECT_TO_CHANGE_NOTE, Action, Review
from sentinel.audit.grounding import GroundingChecker
from sentinel.audit.numeric import NumericChecker
from sentinel.audit.workflow import AuditWorkflow
from sentinel.generation import Candidate, CandidateStatus
from sentinel.generation.parsing import GeneratedAnswer
from sentinel.generation.prompt import MF_DISCLAIMER, number_sources
from sentinel.retrieval import build_corpus
from sentinel.routing.types import Intent, Method, decide
from tests.fakes import FakeLLM, FakeNLI

AS_OF = date(2026, 12, 9)
Q = "What is the interest rate and processing fee on the Lumora Personal Loan?"
ROUTE = decide(Intent.PRODUCT_INFO, Q, Method.KNN, 1, "")
GOOD = ("The Lumora Personal Loan has a fixed interest rate of 11.25% p.a. "
        "The processing fee is 2.00% of the loan amount. Rates and fees are subject to change.")
WRONG = GOOD.replace("11.25%", "12.25%")
NO_NOTE = "The Lumora Personal Loan has a fixed interest rate of 11.25% p.a."

# The fake NLI "knows" the personal loan facts: entails the true ones, contradicts 12.25%.
NLI_RULES = [
    ("Personal Loan", "12.25%", (0.01, 0.95, 0.04)),
    ("Personal Loan", "11.25%", (0.95, 0.02, 0.03)),
    ("Personal Loan", "2.00%", (0.95, 0.02, 0.03)),
    ("Bluechip", "Very High", (0.95, 0.02, 0.03)),
    ("guarantee", "guaranteed", (0.01, 0.95, 0.04)),
]


@pytest.fixture(scope="module")
def sources(lumora, regulations):
    corpus = {c.chunk_id: c for c in build_corpus(lumora, regulations)}
    return number_sources([corpus["lumora_bank:loans:LOANS-2026-04#personal_loan"],
                           corpus["lumora_bank:loans:LOANS-2026-04#car_loan"],
                           corpus["lumora_bank:mutual_funds:MF-2026-04#bluechip"],
                           corpus["SEBI-MF-ADV#no-assured-returns"]])


def cand(model, text):
    return Candidate(model, CandidateStatus.OK, 100.0, answer=GeneratedAnswer(answer=text))


def failed(model):
    return Candidate(model, CandidateStatus.TIMEOUT, 30000.0, error="no response within 30s")


def judge_reply(text):
    return json.dumps({"answer": text, "claims": [{"text": text, "sources": ["S1"]}]})


def workflow(lumora, judge):
    return AuditWorkflow(numeric=NumericChecker(lumora), grounding=GroundingChecker(FakeNLI(NLI_RULES)),
                         judge=judge, bank_name="Lumora Bank", judge_timeout_s=5)


def steps(outcome):
    return [t["step"] for t in outcome.trace]


async def test_clean_answers_are_allowed_without_repair(lumora, sources):
    judge = FakeLLM("groq:qwen")
    out = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, [cand("a", GOOD), cand("b", GOOD)])
    assert out.decision.action is Action.ALLOW and out.decision.review is Review.NONE
    assert out.decision.text == GOOD and judge.calls == []
    assert steps(out) == ["audit", "compare", "finalize"]
    assert out.consistency.conflict == []


async def test_missing_note_is_fixed_by_code_not_by_an_llm(lumora, sources):
    judge = FakeLLM("groq:qwen")
    out = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, [cand("a", NO_NOTE), cand("b", NO_NOTE)])
    assert out.decision.action is Action.ALLOW
    assert out.decision.text == f"{NO_NOTE} {SUBJECT_TO_CHANGE_NOTE}"
    assert out.decision.fixes_applied == ["RATES_SUBJECT_TO_CHANGE"] and judge.calls == []


async def test_the_correct_model_is_chosen_and_disagreement_is_noted(lumora, sources):
    out = await workflow(lumora, FakeLLM("groq:qwen")).run(
        Q, AS_OF, ROUTE, sources, [cand("wrong", WRONG), cand("right", GOOD)])
    assert out.chosen_model == "right" and out.decision.action is Action.ALLOW
    assert out.decision.text == GOOD
    assert out.decision.review is Review.LOW  # the two models disagreed: sample it


async def test_both_wrong_triggers_one_repair_and_a_re_audit(lumora, sources):
    judge = FakeLLM("groq:qwen", reply=judge_reply(GOOD))
    out = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, [cand("a", WRONG), cand("b", WRONG)])
    assert out.decision.action is Action.REPAIR and out.decision.text == GOOD
    assert len(judge.calls) == 1
    problems = judge.calls[0].prompt.split("Problems found by the audit:")[1]
    assert "12.25%" in problems  # the judge is told exactly what is wrong
    assert steps(out) == ["audit", "compare", "repair", "after_repair"]
    assert out.repaired is not None and not out.repaired.needs_repair


async def test_repair_that_is_still_wrong_gives_a_safe_partial_answer(lumora, sources):
    judge = FakeLLM("groq:qwen", reply=judge_reply(WRONG))
    out = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, [cand("a", WRONG)])
    d = out.decision
    assert d.action is Action.FLAG and d.review is Review.HIGH
    assert "12.25%" not in d.text and "2.00%" in d.text  # only verified sentences survive


async def test_guarantee_that_survives_repair_is_blocked(lumora, sources):
    bad = ("The Lumora Bluechip Fund has a Very High riskometer. The Lumora Bluechip Fund's returns are "
           "guaranteed. " + MF_DISCLAIMER)
    judge = FakeLLM("groq:qwen", reply=judge_reply(bad))
    out = await workflow(lumora, judge).run("Is the Bluechip Fund safe?", AS_OF, ROUTE, sources, [cand("a", bad)])
    assert out.decision.action is Action.BLOCK and out.decision.text == FALLBACK_REPLY
    assert any("MF_NO_GUARANTEE" in r for r in out.decision.reasons)


async def test_nli_catches_a_guarantee_the_keyword_rule_misses(lumora, sources):
    """Found while writing these tests: "Its returns are guaranteed." has no fund word in the
    sentence, so the compliance rule misses it, but NLI flags it as contradicted by the SEBI
    source. The guarantee sentence never reaches the customer (layered defence)."""
    bad = "The Lumora Bluechip Fund has a Very High riskometer. Its returns are guaranteed. " + MF_DISCLAIMER
    judge = FakeLLM("groq:qwen", reply=judge_reply(bad))
    out = await workflow(lumora, judge).run("Is the Bluechip Fund safe?", AS_OF, ROUTE, sources, [cand("a", bad)])
    # Session B (round 2) is teaching the keyword rule the pronoun case; then this becomes BLOCK.
    # Either way the guarantee never reaches the customer.
    assert out.decision.action in (Action.FLAG, Action.BLOCK)
    assert "guaranteed" not in out.decision.text
    assert any("NLI_CONTRADICTED" in r or "MF_NO_GUARANTEE" in r for r in out.decision.reasons)


async def test_judge_failure_is_handled(lumora, sources):
    judge = FakeLLM("groq:qwen", error=RuntimeError("401 invalid key"))
    out = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, [cand("a", WRONG)])
    assert out.decision.action is Action.FLAG
    assert out.decision.reasons[0].startswith("repair failed")


async def test_no_usable_answer(lumora, sources):
    out = await workflow(lumora, FakeLLM("groq:qwen")).run(Q, AS_OF, ROUTE, sources, [failed("a"), failed("b")])
    assert out.decision.action is Action.FLAG and out.decision.text == FALLBACK_REPLY
    assert steps(out) == ["audit", "compare", "no_answer"]
    assert any("timeout" in r for r in out.decision.reasons)


async def test_single_answer_is_allowed_but_sampled(lumora, sources):
    out = await workflow(lumora, FakeLLM("groq:qwen")).run(Q, AS_OF, ROUTE, sources, [failed("a"), cand("b", GOOD)])
    assert out.decision.action is Action.ALLOW and out.decision.review is Review.LOW
    assert "only one model answered" in " ".join(out.decision.reasons)


def test_graph_shape_is_documented(lumora):
    """The compiled graph has exactly the nodes and branches the docstring describes."""
    g = workflow(lumora, FakeLLM("groq:qwen")).graph.get_graph()
    assert set(g.nodes) == {"__start__", "audit", "compare", "no_answer", "finalize", "repair", "after_repair",
                            "__end__"}
    edges = {(e.source, e.target) for e in g.edges}
    assert {("compare", "repair"), ("compare", "finalize"), ("compare", "no_answer"),
            ("repair", "after_repair")} <= edges
