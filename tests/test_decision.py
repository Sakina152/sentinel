"""Decision rules: issue classification, consistency, choosing, code fixes, after-repair outcomes."""

from sentinel.audit.compliance import ComplianceFinding, Severity
from sentinel.audit.decision import (ADVISER_NOTE, FALLBACK_REPLY, PARTIAL_NOTE, SUBJECT_TO_CHANGE_NOTE, Action,
                                     CandidateAudit, IssueSeverity, Review, after_repair, apply_code_fixes, choose,
                                     classify, compare, finalize, no_answer, safe_partial)
from sentinel.audit.grounding import GroundingFinding, GroundVerdict
from sentinel.audit.numeric import NumericFinding, NumVerdict
from sentinel.generation.prompt import MF_DISCLAIMER

S = ["The personal loan rate is 11.25% p.a.", "The late fee is Rs 500.", "Branches open at 9 am."]


def num(i, text, verdict, rule="rate_card_value", expected=None):
    return NumericFinding(i, text, "percent" if "%" in text else "money", verdict, rule, expected)


def ground(i, verdict, sid="S1"):
    return GroundingFinding(i, S[i], verdict, 0.5, 0.5, sid if verdict is not GroundVerdict.NOT_MENTIONED else None)


def codes(issues):
    return [(i.code, i.severity) for i in issues]


# ---------- classify ----------

def test_wrong_and_unsupported_numbers_need_repair():
    issues = classify(S, [num(0, "12.25%", NumVerdict.CONTRADICTED, expected="11.25%"),
                          num(1, "Rs 500", NumVerdict.UNSUPPORTED)], [], [])
    assert codes(issues) == [("NUM_CONTRADICTED", IssueSeverity.REPAIR), ("NUM_UNSUPPORTED", IssueSeverity.REPAIR)]
    assert "expected 11.25%" in issues[0].message and issues[0].sentence_index == 0


def test_compliance_severities_map_to_actions():
    issues = classify(S, [], [
        ComplianceFinding("MF_NO_GUARANTEE", Severity.BLOCK, "guarantee", S[0]),
        ComplianceFinding("MF_DISCLAIMER", Severity.REPAIR, "no disclaimer"),
        ComplianceFinding("SOME_FLAG", Severity.FLAG, "look at this"),
    ], [])
    assert codes(issues) == [("MF_NO_GUARANTEE", IssueSeverity.BLOCK), ("MF_DISCLAIMER", IssueSeverity.CODE_FIX),
                             ("SOME_FLAG", IssueSeverity.FLAG)]
    assert issues[0].sentence_index == 0


def test_nli_is_not_used_on_sentences_with_a_rate_or_amount():
    """User's policy (2026-12-10), measured on the eval: NLI can't tell which rate-table row applies,
    so amounts are left to the exact numeric checker."""
    assert classify(S, [num(1, "Rs 500", NumVerdict.VERIFIED)], [], [ground(1, GroundVerdict.CONTRADICTED)]) == []
    assert classify(S, [], [], [ground(0, GroundVerdict.CONTRADICTED), ground(1, GroundVerdict.NOT_MENTIONED)]) == []
    # a wrong amount is still caught, by the numeric layer
    issues = classify(S, [num(1, "Rs 500", NumVerdict.UNSUPPORTED)], [], [ground(1, GroundVerdict.CONTRADICTED)])
    assert codes(issues) == [("NUM_UNSUPPORTED", IssueSeverity.REPAIR)]


def test_nli_contradiction_on_a_sentence_without_amounts_needs_repair():
    issues = classify(S, [], [], [ground(2, GroundVerdict.CONTRADICTED)])
    assert codes(issues) == [("NLI_CONTRADICTED", IssueSeverity.REPAIR)]


def test_not_mentioned_only_asks_for_review():
    # "no source says this" flagged 68% of correct answers in the eval: a reviewer samples it, no rewrite
    issues = classify(S, [], [], [ground(2, GroundVerdict.NOT_MENTIONED)])
    assert codes(issues) == [("NLI_NOT_MENTIONED", IssueSeverity.FLAG)]


def test_supported_and_skipped_sentences_raise_nothing():
    assert classify(S, [], [], [ground(0, GroundVerdict.SUPPORTED), ground(2, GroundVerdict.SKIPPED)]) == []


# ---------- audits, choosing, consistency ----------

def audit(model, numeric=(), compliance=(), grounding=(), sentences=S):
    numeric, compliance, grounding = list(numeric), list(compliance), list(grounding)
    return CandidateAudit(model, " ".join(sentences), list(sentences), numeric, compliance, grounding,
                          classify(list(sentences), numeric, compliance, grounding))


def test_choose_prefers_fewer_serious_problems():
    wrong = audit("a", numeric=[num(0, "12.25%", NumVerdict.CONTRADICTED)])
    missing_note = audit("b", compliance=[ComplianceFinding("RATES_SUBJECT_TO_CHANGE", Severity.REPAIR, "x")])
    assert choose([wrong, missing_note]).model == "b"
    assert choose([]) is None


def test_choose_breaks_ties_by_supported_sentences_then_order():
    a = audit("a", grounding=[ground(0, GroundVerdict.SUPPORTED)])
    b = audit("b", grounding=[ground(0, GroundVerdict.SUPPORTED), ground(1, GroundVerdict.SUPPORTED)])
    assert choose([a, b]).model == "b"
    assert choose([a, audit("c", grounding=[ground(0, GroundVerdict.SUPPORTED)])]).model == "a"


def test_consistency_compares_the_numbers_each_model_states():
    a = audit("a", numeric=[num(0, "11.25%", NumVerdict.VERIFIED), num(1, "Rs 500", NumVerdict.VERIFIED)])
    b = audit("b", numeric=[num(0, "11.250%", NumVerdict.VERIFIED), num(1, "Rs 950", NumVerdict.CONTRADICTED)])
    c = compare([a, b])
    assert c.agree == ["percent"] and c.conflict == ["money"] and c.only_one == []
    assert c.agreement == 0.5 and c.compared


def test_extra_details_are_not_a_conflict():
    """One model also mentions GST 18%: that adds a detail, it doesn't contradict the other."""
    a = audit("a", numeric=[num(0, "11.25%", NumVerdict.VERIFIED)])
    b = audit("b", numeric=[num(0, "11.25%", NumVerdict.VERIFIED), num(0, "18%", NumVerdict.VERIFIED)])
    assert compare([a, b]).conflict == [] and compare([a, b]).only_one == ["percent"]
    assert not compare([a]).compared and compare([a]).agreement is None


# ---------- fixes ----------

def test_code_fixes_append_standard_sentences_disclaimer_last():
    issues = classify(S, [], [ComplianceFinding("MF_DISCLAIMER", Severity.REPAIR, "x"),
                              ComplianceFinding("RATES_SUBJECT_TO_CHANGE", Severity.REPAIR, "x"),
                              ComplianceFinding("ADVISER_REFERRAL", Severity.REPAIR, "x")], [])
    text, fixed = apply_code_fixes("The rate is 11.25% p.a", issues)
    assert text == f"The rate is 11.25% p.a. {SUBJECT_TO_CHANGE_NOTE} {ADVISER_NOTE} {MF_DISCLAIMER}"
    assert fixed == ["RATES_SUBJECT_TO_CHANGE", "ADVISER_REFERRAL", "MF_DISCLAIMER"]
    assert apply_code_fixes("Hello.", []) == ("Hello.", [])


def test_safe_partial_keeps_only_verified_sentences():
    a = audit("a", numeric=[num(1, "Rs 950", NumVerdict.CONTRADICTED)])
    partial = safe_partial(a)
    assert S[1] not in partial and S[0] in partial and partial.endswith(PARTIAL_NOTE)
    everything_wrong = audit("a", numeric=[num(0, "12.25%", NumVerdict.CONTRADICTED), num(1, "Rs 950", NumVerdict.CONTRADICTED)],
                             grounding=[ground(2, GroundVerdict.CONTRADICTED)])
    assert safe_partial(everything_wrong) is None and safe_partial(None) is None


# ---------- decisions ----------

def test_clean_answer_is_allowed_without_review():
    d = finalize(audit("a"), repaired=False, single_model=False, consistency=compare([audit("a"), audit("b")]))
    assert d.action is Action.ALLOW and d.review is Review.NONE and d.text == " ".join(S)


def test_single_model_or_disagreement_asks_for_a_low_priority_review():
    d = finalize(audit("a"), repaired=False, single_model=True, consistency=compare([audit("a")]))
    assert d.action is Action.ALLOW and d.review is Review.LOW


def test_successful_repair():
    d = after_repair(audit("a", numeric=[num(0, "12.25%", NumVerdict.CONTRADICTED)]), audit("repair:q"), None,
                     single_model=False, consistency=compare([audit("a"), audit("b")]))
    assert d.action is Action.REPAIR and d.model == "repair:q"


def test_repair_that_still_has_wrong_facts_gives_a_safe_partial_answer():
    bad = audit("a", numeric=[num(1, "Rs 950", NumVerdict.CONTRADICTED)])
    d = after_repair(bad, bad, None, single_model=False, consistency=compare([bad, bad]))
    assert d.action is Action.FLAG and d.review is Review.HIGH
    assert S[1] not in d.text and PARTIAL_NOTE in d.text


def test_blocking_rule_left_after_repair_blocks():
    bad = audit("a", compliance=[ComplianceFinding("MF_NO_GUARANTEE", Severity.BLOCK, "guarantee", S[0])])
    d = after_repair(bad, bad, None, single_model=False, consistency=compare([bad, bad]))
    assert d.action is Action.BLOCK and d.text == FALLBACK_REPLY and d.review is Review.HIGH


def test_failed_repair_falls_back_on_the_original():
    bad = audit("a", numeric=[num(1, "Rs 950", NumVerdict.CONTRADICTED)])
    d = after_repair(bad, None, "timeout", single_model=False, consistency=compare([bad, bad]))
    assert d.action is Action.FLAG and d.reasons[0] == "repair failed: timeout"


def test_no_answer():
    d = no_answer(["gemini: timeout"])
    assert d.action is Action.FLAG and d.text == FALLBACK_REPLY and "gemini: timeout" in d.reasons


def test_a_real_answer_beats_i_dont_know_even_with_a_fixable_problem():
    """Real run 2026-12-09: 'I do not have that information.' (0 issues) was chosen over a correct
    EMI answer with one unsupported hedge sentence."""
    dont_know = CandidateAudit("gemini", "I do not have that information.", ["I do not have that information."],
                               grounding=[GroundingFinding(0, "x", GroundVerdict.SKIPPED)], insufficient=True)
    useful = audit("gpt", grounding=[ground(0, GroundVerdict.SUPPORTED), ground(2, GroundVerdict.CONTRADICTED)])
    assert useful.needs_repair
    assert choose([dont_know, useful]).model == "gpt"


def test_i_dont_know_still_beats_an_answer_with_a_blocking_rule():
    dont_know = CandidateAudit("gemini", "x", ["x"], insufficient=True)
    blocked = audit("gpt", compliance=[ComplianceFinding("MF_NO_GUARANTEE", Severity.BLOCK, "guarantee", S[0])])
    assert choose([blocked, dont_know]).model == "gemini"
