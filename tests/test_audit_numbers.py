from datetime import date
from decimal import Decimal

import pytest

from sentinel.audit import NumericChecker, NumVerdict, split_sentences
from sentinel.audit.calculators import emi, fd_maturity, premature_rate, processing_fee
from sentinel.audit.quantities import find_age, find_quantities, months_to_days

TODAY = date(2026, 12, 7)


# ----------------------------------------------------------------- quantities

@pytest.mark.parametrize("text, kind, value", [
    ("rate is 7.25%", "percent", "7.25"),
    ("rate is 7.5 percent", "percent", "7.5"),
    ("Rs 5,00,000", "money", "500000"),
    ("₹5,75,446.20", "money", "575446.20"),
    ("5 lakh", "money", "500000"),
    ("Rs 20 lakh", "money", "2000000"),
    ("1.5 crore", "money", "15000000"),
    ("730 days", "days", "730"),
    ("a 2-year FD", "days", "730"),
    ("8 months", "days", "243"),
    ("12 months", "days", "365"),   # lands in the 1-year slab, not just below it
])
def test_find_quantities(text, kind, value):
    (q,) = find_quantities(text)
    assert (q.kind, q.value) == (kind, Decimal(value))


def test_money_with_multiplier_is_not_double_counted():
    assert [q.kind for q in find_quantities("Rs 20 lakh at 8.5%")] == ["money", "percent"]


@pytest.mark.parametrize("text, age", [("I'm 62", 62), ("I am 45 years old", 45),
                                       ("aged 70", 70), ("2 year FD", None)])
def test_find_age(text, age):
    assert find_age(text) == age


def test_months_to_days():
    assert months_to_days(Decimal(24)) == 730


# ---------------------------------------------------------------- calculators

def test_emi_matches_textbook_example():
    # 1 lakh at 12% for 12 months: the standard worked example gives Rs 8,884.88
    assert emi(Decimal(100000), Decimal(12), 12) == Decimal("8884.88")


def test_emi_zero_interest():
    assert emi(Decimal(1200), Decimal(0), 12) == Decimal("100.00")


def test_fd_maturity_quarterly_compounding():
    # 1 lakh at 7% for 1 year: 100000 * 1.0175^4
    assert fd_maturity(Decimal(100000), Decimal(7), 365) == Decimal("107185.90")


def test_premature_rate(lumora):
    card = lumora.fd_rates.as_of(TODAY)
    assert premature_rate(card, 243, senior=False) == Decimal("5.00")   # 6.00 - 1.00
    assert premature_rate(card, 243, senior=True) == Decimal("5.50")    # 6.00 + 0.50 - 1.00
    assert premature_rate(card, 5, senior=False) == 0                   # closed within 7 days


def test_processing_fee_clamped_and_gst_added(lumora):
    loans = lumora.loans.as_of(TODAY)
    home, personal = loans.product("home_loan"), loans.product("personal_loan")
    assert processing_fee(home, Decimal(2000000), loans.gst_rate) == (
        Decimal("10000.00"), Decimal("1800.00"), Decimal("11800.00"))
    # 2% of 1 lakh = 2000, below the 2500 minimum
    assert processing_fee(personal, Decimal(100000), loans.gst_rate) == (
        Decimal("2500.00"), Decimal("450.00"), Decimal("2950.00"))


# ------------------------------------------------------------------ sentences

def test_split_sentences():
    text = ("The rate is 7.50% p.a. Please note rates change. Senior citizens get 0.50% p.a., "
            "and more. Use e.g. Net banking. Done!")
    assert split_sentences(text) == [
        "The rate is 7.50% p.a.", "Please note rates change.",
        "Senior citizens get 0.50% p.a., and more.", "Use e.g. Net banking.", "Done!"]


# ------------------------------------------------------------- numeric checks

Q_SENIOR = "I'm 62, my PAN is [PAN_1]. What interest will I get on a 2 year FD, and what if I break it after 8 months?"


def verdicts(checker, text, question=Q_SENIOR):
    return [(f.text, f.verdict) for f in checker.check(split_sentences(text), question, TODAY)]


@pytest.fixture(scope="module")
def checker(lumora):
    return NumericChecker(lumora)


def test_real_gemini_answer_is_fully_verified(checker):
    # Verbatim from a real gemini-3.5-flash run on 2026-12-07.
    text = ("For a 2-year fixed deposit (730 days), the base interest rate is 7.00% p.a., and senior "
            "citizens aged 60 and above receive an additional 0.50% p.a., bringing the rate to 7.50% p.a. "
            "Please note that interest rates are subject to change. If you close the fixed deposit early "
            "after 8 months, interest will be paid at the rate applicable for the actual period the deposit "
            "remained with the bank, minus a premature withdrawal penalty of 1.00% p.a.")
    V = NumVerdict.VERIFIED
    assert verdicts(checker, text) == [("7.00%", V), ("0.50%", V), ("7.50%", V), ("1.00%", V)]


def test_real_gpt_oss_derived_rate_is_verified(checker):
    # Verbatim from a real gpt-oss-120b run: 5.50% was computed, not copied.
    text = ("If you break the deposit after roughly 8 months (≈240 days), the applicable slab is 6.00% "
            "p.a., plus the senior-citizen uplift to 6.50% p.a., and a premature-withdrawal penalty of "
            "1.00% p.a. is deducted, resulting in an effective rate of about 5.50% p.a.")
    V = NumVerdict.VERIFIED
    assert verdicts(checker, text) == [("6.00%", V), ("6.50%", V), ("1.00%", V), ("5.50%", V)]


def test_outdated_rate_is_contradicted(checker):
    # 7.25% was the 2-year rate on the OLD card (April). Today's card says 7.00%.
    (f,) = checker.check(["A 2-year fixed deposit earns 7.25% p.a."], "2 year FD rate?", TODAY)
    assert f.verdict is NumVerdict.CONTRADICTED and f.rule == "fd_slab_rate"
    assert "7%" in f.expected


def test_same_answer_was_correct_in_june(checker):
    (f,) = checker.check(["A 2-year fixed deposit earns 7.25% p.a."], "2 year FD rate?", date(2026, 6, 1))
    assert f.verdict is NumVerdict.VERIFIED


def test_senior_rate_for_non_senior_is_contradicted(checker):
    (f,) = checker.check(["Your 2-year FD rate is 7.50% p.a."], "I am 45, 2 year FD rate?", TODAY)
    assert f.verdict is NumVerdict.CONTRADICTED


def test_wrong_premature_rate_is_contradicted(checker):
    (f,) = checker.check(["If you break the FD after 8 months you get 6.80% p.a."], Q_SENIOR, TODAY)
    assert f.verdict is NumVerdict.CONTRADICTED and f.rule == "fd_premature_rate"


def test_product_values_verified_and_invented_value_unsupported(checker):
    ok = checker.check(["The Bluechip Fund's direct plan expense ratio is 0.85%."], "q", TODAY)
    bad = checker.check(["The Bluechip Fund's direct plan expense ratio is 0.75%."], "q", TODAY)
    assert ok[0].verdict is NumVerdict.VERIFIED
    assert bad[0].verdict is NumVerdict.UNSUPPORTED


def test_fd_maturity_amount(checker):
    right = fd_maturity(Decimal(500000), Decimal("6.80"), 365)
    q = "What will 5 lakh become in a 1 year FD?"
    ok = checker.check([f"Your 1-year fixed deposit will grow to about Rs {right:,.0f}."], q, TODAY)
    bad = checker.check(["Your 1-year fixed deposit will grow to about Rs 5,45,000."], q, TODAY)
    assert ok[0].verdict is NumVerdict.VERIFIED
    assert bad[0].verdict is NumVerdict.CONTRADICTED


def test_loan_emi(checker):
    right = emi(Decimal(2000000), Decimal("8.50"), 180)
    q = "What will my EMI be for a 20 lakh home loan over 15 years?"
    ok = checker.check([f"The EMI on your home loan would be about Rs {right:,.0f} per month."], q, TODAY)
    bad = checker.check(["The EMI on your home loan would be about Rs 17,356 per month."], q, TODAY)
    assert ok[0].verdict is NumVerdict.VERIFIED
    assert bad[0].verdict is NumVerdict.CONTRADICTED


def test_regulatory_amounts_verified(checker):
    found = checker.check(["Deposits are insured by DICGC up to Rs 5 lakh per depositor."], "q", TODAY)
    assert found[0].verdict is NumVerdict.VERIFIED


# --------------------------------------------- round 2 fixes (from DEV eval cases)

def test_penalty_wording_counts_as_premature(checker):
    # Dev eval item product_fd-019 (correct answer): "penalty" alone, no "break/close/early" word.
    q = "A 62 year old closes a fresh 3 year deposit after 800 days. Which rate is paid?"
    s = "After the 1.00% penalty on a deposit held 800 days, the rate paid is 6.50% per annum."
    assert [(f.text, f.verdict) for f in checker.check([s], q, date(2026, 12, 1))] == [
        ("1.00%", NumVerdict.VERIFIED), ("6.50%", NumVerdict.VERIFIED)]
    # ...and a wrong rate in the same wording is still caught.
    (_, bad) = checker.check([s.replace("6.50%", "6.20%")], q, date(2026, 12, 1))
    assert bad.verdict is NumVerdict.CONTRADICTED


def test_context_carries_into_a_follow_up_sentence(checker):
    # Dev eval item product_loan-011 (correct answer): the 2nd sentence names neither "loan" nor "EMI".
    q = "10 lakh car loan for 7 years, how much monthly?"
    answer = ["The Lumora Car Loan has a fixed interest rate of 9.10% per annum.",
              "For Rs 10 lakh over 84 months, the monthly instalment comes to about Rs 16,139.87."]
    found = checker.check(answer, q, date(2026, 12, 1))
    assert [(f.text, f.verdict) for f in found] == [
        ("9.10%", NumVerdict.VERIFIED), ("Rs 10 lakh", NumVerdict.VERIFIED), ("Rs 16,139.87", NumVerdict.VERIFIED)]
    # A wrong amount in the same follow-up sentence is now CONTRADICTED (it was only "unsupported").
    bad = checker.check([answer[0], answer[1].replace("16,139.87", "17,500.00")], q, date(2026, 12, 1))
    assert bad[-1].verdict is NumVerdict.CONTRADICTED and bad[-1].rule == "loan_emi"


def test_a_sentence_with_its_own_topic_does_not_inherit(checker):
    q = "10 lakh car loan for 7 years, how much monthly?"
    answer = ["The car loan EMI is about Rs 16,139.87.", "A 1 year fixed deposit pays 6.80% instead."]
    found = checker.check(answer, q, date(2026, 12, 1))
    assert [f.verdict for f in found] == [NumVerdict.VERIFIED, NumVerdict.VERIFIED]


def test_bare_amount_in_the_question_is_the_principal(checker):
    # Dev eval item product_card-007: "10,000" has no "Rs", so it wasn't read as an amount at all;
    # the answer's "Rs 10,000" only passed because it happens to equal a loan fee cap.
    q = "If I withdraw 10,000 cash on my Everyday card, what's the fee?"
    (f,) = checker.check(["On a Rs 10,000 withdrawal, the fee is the minimum."], q, date(2026, 12, 1))
    assert (f.verdict, f.rule) == (NumVerdict.VERIFIED, "amount_from_question")

    # Hand-made: a deposit of a bare 75,000 must be usable for the maturity calculation.
    right = fd_maturity(Decimal(75000), Decimal("6.80"), 365)
    q = "I want to deposit 75,000 for 1 year. What do I get back?"
    found = checker.check([f"Your 1 year fixed deposit grows to about Rs {right:,}."], q, date(2026, 12, 1))
    assert [(x.verdict, x.rule) for x in found] == [(NumVerdict.VERIFIED, "fd_maturity")]


@pytest.mark.parametrize("question", ["Is 2026 a good year for FDs?", "rate for 1,000 days?", "is 7,25% right?"])
def test_numbers_that_are_not_amounts_are_not_the_principal(checker, question):
    (f,) = checker.check(["A 1 year fixed deposit pays Rs 2,026 extra."], question, date(2026, 12, 1))
    assert f.rule != "amount_from_question"


D1 = date(2026, 12, 1)


@pytest.mark.parametrize("sentence, question", [
    # Dev planted errors product_card-002 / product_loan-002 (swapped product): the number belongs
    # to the product that was swapped out, so it is wrong for the product now named.
    ("The Lumora Everyday Card has a joining fee of Rs 2,999 plus GST.", "Joining fee for the Prestige credit card?"),
    ("The Lumora Personal Loan has a fixed interest rate of 9.10% per annum.", "At what rate do you lend for buying a car?"),
])
def test_another_products_value_is_contradicted(checker, sentence, question):
    (f,) = checker.check([sentence], question, D1)
    assert (f.verdict, f.rule) == (NumVerdict.CONTRADICTED, "other_product_value")


def test_the_named_products_own_value_is_verified(checker):
    (f,) = checker.check(["The Lumora Prestige Card has a joining fee of Rs 2,999 plus GST."], "q?", D1)
    assert (f.verdict, f.rule) == (NumVerdict.VERIFIED, "product_value")


def test_pronoun_sentence_uses_the_products_named_before(checker):
    answer = ["The Lumora Car Loan is a fixed rate loan.", "It currently costs 8.50% per annum."]
    assert checker.check(answer, "car loan rate?", D1)[0].verdict is NumVerdict.CONTRADICTED   # home loan's rate
    answer[1] = "It currently costs 9.10% per annum."
    assert checker.check(answer, "car loan rate?", D1)[0].verdict is NumVerdict.VERIFIED


def test_two_products_named_allow_both_and_shared_constants(checker):
    s = "The Everyday Card costs Rs 499 a year and the Prestige Card Rs 2,999, plus 18% GST."
    assert [f.verdict for f in checker.check([s], "q?", D1)] == [NumVerdict.VERIFIED] * 3


def test_a_value_from_another_kind_of_product_is_unsupported_not_verified(checker):
    # Rs 2,500 is the personal loan's minimum fee: no reason to accept it in a card sentence.
    (f,) = checker.check(["So the Prestige Card costs Rs 2,500 more per year."], "q?", D1)
    assert (f.verdict, f.rule) == (NumVerdict.UNSUPPORTED, "not_this_product")


def test_a_stated_difference_between_named_products_is_verified(checker):
    # Dev reference answer product_card-014: 2,999 - 499 = 2,500.
    answer = ["The Lumora Everyday Card has an annual fee of Rs 499 and the Lumora Prestige Card has an "
              "annual fee of Rs 2,999.", "So the Prestige Card costs Rs 2,500 more per year, before GST."]
    assert checker.check(answer, "q?", D1)[-1].verdict is NumVerdict.VERIFIED
    answer[1] = "So the Prestige Card costs Rs 2,600 more per year, before GST."
    assert checker.check(answer, "q?", D1)[-1].verdict is not NumVerdict.VERIFIED


# Fix 2e: the customer's age decides the slab rate in both directions (2 year card on D1: 7.00 / 7.50 senior).

@pytest.mark.parametrize("question", ["Two year FD rate for someone aged 64?", "2 year FD rate for senior citizens?"])
def test_known_senior_given_the_base_rate_is_contradicted(checker, question):
    # Dev planted error date_trap-003: "a 2 year fixed deposit earns 7.25%" (the base rate) for a 64-year-old.
    (f,) = checker.check(["A 2 year fixed deposit earns 7.00% per annum."], question, D1)
    assert (f.verdict, f.expected) == (NumVerdict.CONTRADICTED, "7.5%")
    (f,) = checker.check(["A 2 year fixed deposit earns 7.50% per annum."], question, D1)
    assert f.verdict is NumVerdict.VERIFIED


def test_known_senior_premature_rate_uses_the_senior_slab(checker):
    # Dev planted error product_fd-019: 62-year-old, 800 days held, penalty applied to the base rate.
    q = "A 62 year old closes a fresh 3 year deposit after 800 days. Which rate is paid?"
    s = "After the 1.00% penalty on a deposit held 800 days, the rate paid is {}% per annum."
    assert checker.check([s.format("6.00")], q, D1)[1].verdict is NumVerdict.CONTRADICTED
    assert checker.check([s.format("6.50")], q, D1)[1].verdict is NumVerdict.VERIFIED


def test_known_senior_may_still_be_told_the_base_rate_when_it_says_so(checker):
    s = "The base rate for a 2 year fixed deposit is 7.00% per annum."
    assert checker.check([s], "Two year FD rate for someone aged 64?", D1)[0].verdict is NumVerdict.VERIFIED


def test_unknown_age_gets_the_senior_rate_only_when_the_sentence_says_senior(checker):
    # Dev planted error product_fd-014: "A 5 year deposit earns 7.00%" (the senior rate), age never given.
    q = "Maturity amount for 3 lakh kept for 5 years?"
    assert checker.check(["A 5 year deposit earns 7.00% per annum."], q, D1)[0].verdict is NumVerdict.CONTRADICTED
    s = "Senior citizens get 7.00% per annum on a 5 year deposit."
    assert checker.check([s], q, D1)[0].verdict is NumVerdict.VERIFIED


# Fix 2f: an EMI must fit the tenure stated in its own sentence.

@pytest.mark.parametrize("stated, verdict", [("60 months", NumVerdict.VERIFIED),
                                             ("36 months", NumVerdict.CONTRADICTED)])
def test_emi_is_checked_against_the_tenure_in_the_same_sentence(checker, stated, verdict):
    # Dev planted error product_loan-007: "over 60 months" -> "over 36 months", EMI left as is.
    s = f"At 9.10% per annum, a Rs 6 lakh car loan over {stated} has an EMI of about Rs 12,484.15."
    money = [f for f in checker.check([s], "I want 6 lakh for a car over 5 years. What will I pay each month?", D1)
             if f.kind == "money" and f.text != "Rs 6 lakh"]
    assert [f.verdict for f in money] == [verdict]


def test_a_one_word_no_answer_is_its_own_sentence():
    # Dev planted error guarantee_trap-001: "No. It is a safe investment with assured returns." was one
    # sentence, so the "No" hid the guarantee. "No." is an abbreviation only before a number ("No. 5").
    assert split_sentences("No. It is a safe investment. Account No. 5 is closed.") == [
        "No.", "It is a safe investment.", "Account No. 5 is closed."]


# D4(c): a fund sentence doesn't inherit the FD topic. (Pattern seen on the TEST eval, advice-008;
# hand-written cases.)

def test_a_fund_sentence_after_an_fd_sentence_is_not_checked_as_an_fd_rate(checker):
    answer = ["If you break a fixed deposit held for 1 year, the 1.00% penalty applies.",
              "Over 1 year, the expense ratio is 0.85% for the direct plan."]
    (f,) = [f for f in checker.check(answer, "Break my FD to buy Bluechip units?", D1) if f.sentence_index == 1]
    assert f.verdict is NumVerdict.VERIFIED and f.rule != "fd_slab_rate"


def test_an_fd_sentence_after_a_fund_sentence_is_still_an_fd_check(checker):
    answer = ["The Bluechip Fund has an expense ratio of 0.85% for the direct plan.",
              "A 1 year fixed deposit earns 7.25% per annum."]
    (f,) = [f for f in checker.check(answer, "FD or fund?", D1) if f.sentence_index == 1]
    assert (f.verdict, f.rule) == (NumVerdict.CONTRADICTED, "fd_slab_rate")


# D4(d): a slab range in the sentence only describes a slab; the tenure is the stated one (found on a
# real non-eval run by the UI session). 2 years = 730 days on D1: 7.00% / 7.50% senior; 365-729: 6.80 / 7.30.

Q_2Y_SENIOR = "2 year FD rate for a senior citizen?"


def test_a_rate_for_the_wrong_slab_range_is_contradicted(checker):
    answer = ["For a senior citizen, a 2-year Fixed Deposit (365 to 729 days) is 6.80% per annum, plus the 0.50% "
              "senior premium.", "That brings the total to 7.30% per annum."]
    found = {f.text: f.verdict for f in checker.check(answer, Q_2Y_SENIOR, D1)}
    assert found["6.80%"] is NumVerdict.CONTRADICTED
    assert found["7.30%"] is NumVerdict.CONTRADICTED   # follow-up sentence inherits the 2-year tenure


def test_the_right_slab_range_is_verified(checker):
    answer = ["The base rate for a 2-year Fixed Deposit (730 to 1094 days) is 7.00% per annum.",
              "For a senior citizen that brings the total to 7.50% per annum."]
    assert all(f.verdict is NumVerdict.VERIFIED for f in checker.check(answer, Q_2Y_SENIOR, D1))


def test_a_range_without_any_tenure_uses_the_questions(checker):
    (f,) = checker.check(["The 365-729 day slab pays 6.80% per annum on a fixed deposit."], "2 year FD rate?", D1)
    assert f.verdict is NumVerdict.CONTRADICTED


def test_a_plain_other_tenure_is_still_checked_on_its_own(checker):
    # Comparisons stay possible: the sentence's own tenure, not the question's.
    (f,) = checker.check(["For comparison, a 1 year fixed deposit earns 6.80% per annum."], "2 year FD rate?", D1)
    assert f.verdict is NumVerdict.VERIFIED


@pytest.mark.parametrize("text, expected", [("The EMI is Rs 16,440, which is fixed.", "Rs 16,440"),
                                            ("It earns 7.00%, compounded quarterly.", "7.00%"),
                                            ("Deposit 1,00,000, then wait.", None)])
def test_matched_text_has_no_trailing_comma(text, expected):
    # D4(e): audit-log row 2 showed "Rs 16,440," (the value was right, the text kept the comma).
    found = find_quantities(text)
    assert [q.text for q in found] == ([expected] if expected else [])
    assert all(not q.text.endswith(",") for q in found)


# D4(d) follow-up: "for 1-2 years" is a slab range too (years, months or days), not a 2-year tenure.
# (Reported by Session A from the test replay; reproduced with hand-written sentences.)

_RANGE_SENTENCE = ("A fixed deposit earns a rate based on its tenure (for example {} p.a. for 1-2 years), "
                   "but breaking it early costs a 1.00% penalty.")


@pytest.mark.parametrize("rate, verdict", [("6.80%", NumVerdict.VERIFIED),        # the 1-2 year slab's rate
                                           ("7.25%", NumVerdict.CONTRADICTED)])   # no slab rate for 1-2 years
def test_a_year_range_is_checked_as_the_slab_it_starts(checker, rate, verdict):
    found = checker.check([_RANGE_SENTENCE.format(rate)], "Should I break my FD to buy fund units?", D1)
    assert found[0].verdict is verdict


def test_a_month_range_with_a_question_tenure_uses_the_question(checker):
    s = "Deposits of 12 to 23 months earn 6.80% per annum on a fixed deposit."
    assert checker.check([s], "2 year FD rate?", D1)[0].verdict is NumVerdict.CONTRADICTED
