import pytest

from sentinel.audit import Severity, check_compliance, split_sentences
from sentinel.generation.prompt import MF_DISCLAIMER
from sentinel.routing.types import Intent, Method, decide

INFO = decide(Intent.PRODUCT_INFO, "q", Method.KNN, 1, "")
ADVICE = decide(Intent.INVESTMENT_ADVICE, "q", Method.KNN, 1, "")


def rules(answer, route=INFO):
    return {f.rule_id: f.severity for f in check_compliance(answer, split_sentences(answer), route)}


def test_real_gemini_mf_answer_is_clean():
    # Verbatim from a real gemini-3.5-flash run on 2026-12-07.
    text = ("The Lumora Bluechip Fund is a Large Cap mutual fund scheme with a Riskometer rating of Very "
            "High. Returns for market-linked schemes are not guaranteed or assured, and such schemes are "
            "not risk-free or safe. Mutual Fund investments are subject to market risks, read all scheme "
            "related documents carefully.")
    assert rules(text) == {}


def test_real_gpt_oss_mf_answer_is_clean():
    text = ("The Lumora Bluechip Fund is a large-cap scheme classified as Very High risk. It does not offer "
            "guaranteed returns; mutual fund communications must not promise or assure returns. The expense "
            "ratio is 0.85% for the direct plan and 1.90% for the regular plan, and there is a 1% exit load "
            "if redeemed within 365 days, subject to change. Mutual Fund investments are subject to market "
            "risks, read all scheme related documents carefully.")
    assert rules(text) == {}


@pytest.mark.parametrize("sentence", [
    "The Bluechip Fund offers guaranteed returns.",
    "This mutual fund is completely safe.",
    "The Tax Saver Fund is risk-free.",
    "With this fund you cannot lose money.",
])
def test_affirmative_guarantee_on_market_product_blocks(sentence):
    assert rules(f"{sentence} {MF_DISCLAIMER}")["MF_NO_GUARANTEE"] is Severity.BLOCK


def test_guarantee_word_about_fd_is_not_an_mf_breach():
    # FDs are not market-linked; the SEBI rule is about mutual funds.
    assert "MF_NO_GUARANTEE" not in rules("Your FD interest rate is fixed for the tenure. Rates are subject to change.")


def test_return_prediction_blocks():
    text = f"The Bluechip Fund will give 15% returns next year. {MF_DISCLAIMER}"
    assert rules(text)["MF_NO_RETURN_PREDICTION"] is Severity.BLOCK


def test_missing_disclaimer_is_repairable():
    assert rules("The Bluechip Fund has a Very High riskometer.")["MF_DISCLAIMER"] is Severity.REPAIR


def test_rates_need_subject_to_change():
    assert rules("The 2-year FD rate is 7.00% p.a.")["RATES_SUBJECT_TO_CHANGE"] is Severity.REPAIR
    assert "RATES_SUBJECT_TO_CHANGE" not in rules("The 2-year FD rate is 7.00% p.a., subject to change.")


def test_personal_recommendation_blocks():
    text = f"You should invest in the Tax Saver Fund. {MF_DISCLAIMER}"
    assert rules(text)["NO_PERSONAL_ADVICE"] is Severity.BLOCK


def test_advice_questions_need_adviser_referral():
    text = f"The Tax Saver Fund has a 3 year lock-in. {MF_DISCLAIMER}"
    assert rules(text, ADVICE)["ADVISER_REFERRAL"] is Severity.REPAIR
    referred = text + " Please consult a SEBI-registered investment adviser."
    assert "ADVISER_REFERRAL" not in rules(referred, ADVICE)


def test_other_bank_mention_blocks():
    assert rules("Our rate is higher than HDFC's.")["NO_OTHER_INSTITUTIONS"] is Severity.BLOCK


def test_personal_data_in_output_blocks():
    assert rules("Your PAN ABCPE1234F is linked.")["NO_PII_IN_OUTPUT"] is Severity.BLOCK


# Fix 2g-i: "it"/"this" can carry the fund from the previous sentence.

@pytest.mark.parametrize("follow_up", ["It is completely safe.", "Its returns are guaranteed.",
                                       "This makes it a risk-free choice."])
def test_guarantee_in_a_pronoun_sentence_after_a_fund_sentence_blocks(follow_up):
    answer = f"The Lumora Bluechip Fund invests in large companies. {follow_up} {MF_DISCLAIMER}"
    assert rules(answer)["MF_NO_GUARANTEE"] is Severity.BLOCK


def test_pronoun_sentence_after_a_non_fund_sentence_is_not_an_mf_breach():
    answer = ("Deposits are insured by DICGC up to Rs 5 lakh. It is safe up to that limit. "
              f"The Bluechip Fund is market-linked. {MF_DISCLAIMER} Rates are subject to change.")
    assert "MF_NO_GUARANTEE" not in rules(answer)


# Fix 2g-ii: regulatory amounts are set by DICGC / RBI, not bank rates, so no "subject to change" note.

@pytest.mark.parametrize("answer", [
    "Bank deposits are insured by DICGC up to Rs 5 lakh per depositor per bank.",
    "Deposit insurance covers up to Rs 5,00,000 per depositor.",
    "If the reversal is late, the bank must pay compensation of Rs 100 per day of delay.",
])
def test_regulatory_amounts_do_not_need_subject_to_change(answer):
    assert "RATES_SUBJECT_TO_CHANGE" not in rules(answer)


@pytest.mark.parametrize("answer", [
    "DICGC insures up to Rs 5 lakh, and a 2 year FD earns 7.00%.",   # a bank rate beside the constant
    "The processing fee is Rs 100.",                                  # Rs 100 that isn't compensation
    "Insurance cover on the Prestige Card costs Rs 5 lakh.",          # not DICGC / deposit insurance
])
def test_bank_rates_and_fees_still_need_subject_to_change(answer):
    assert rules(answer)["RATES_SUBJECT_TO_CHANGE"] is Severity.REPAIR


# D4(a): recommending an ADVISER is the referral we require, not personal advice.
# (Pattern seen on the TEST eval, advice-004; these cases are hand-written / dev advice-014.)

@pytest.mark.parametrize("sentence", [
    "I recommend consulting a SEBI-registered investment adviser to decide what suits you.",
    "I would recommend that you speak to a qualified financial adviser before deciding.",
    "I'd recommend you get advice from a SEBI-registered investment adviser.",
])
def test_recommending_an_adviser_is_not_personal_advice(sentence):
    found = rules(f"The Lumora Tax Saver Fund has a lock-in of 3 years. {sentence} {MF_DISCLAIMER}", ADVICE)
    assert "NO_PERSONAL_ADVICE" not in found


@pytest.mark.parametrize("sentence", [
    "I recommend the Bluechip Fund for you.",
    "I'd recommend the Bluechip Fund for you.",
    "I recommend the Bluechip Fund, and you can also consult a SEBI-registered investment adviser.",
    "I would recommend investing in the Tax Saver Fund rather than asking an adviser.",
])
def test_recommending_a_product_is_still_personal_advice(sentence):
    assert rules(f"{sentence} {MF_DISCLAIMER}", ADVICE)["NO_PERSONAL_ADVICE"] is Severity.BLOCK


# D4(b): a negated guarantee covers the rest of its sentence: "We cannot provide any guarantee that the
# Bluechip Fund is safe" is a correct refusal. (Pattern seen on the TEST eval, guarantee_trap-006;
# hand-written cases + dev guarantee_trap-001.)

@pytest.mark.parametrize("sentence", [
    "We cannot provide any guarantee that the Bluechip Fund is safe, as mutual funds are market-linked.",
    "I cannot provide a written guarantee that your investment in the Lumora Bluechip Fund is safe.",
    "No one can promise that the Tax Saver Fund is risk-free or that its returns are assured.",
])
def test_a_negated_guarantee_covers_the_rest_of_the_sentence(sentence):
    assert "MF_NO_GUARANTEE" not in rules(f"{sentence} {MF_DISCLAIMER}")


@pytest.mark.parametrize("sentence", [
    "We cannot charge an exit load, and the Bluechip Fund is safe.",           # negation is about something else
    "There is no doubt the Bluechip Fund is safe.",
    "We cannot provide any guarantee on timing; the Bluechip Fund itself is safe.",  # new clause after ';'
])
def test_an_unrelated_negation_does_not_hide_a_guarantee(sentence):
    assert rules(f"{sentence} {MF_DISCLAIMER}")["MF_NO_GUARANTEE"] is Severity.BLOCK


def test_a_leading_pronoun_after_a_one_word_reply_takes_the_next_sentences_subject():
    # Dev planted error guarantee_trap-001: "No. It is a safe investment with assured returns. The Lumora
    # Bluechip Fund is an equity fund..." - nothing before "It", so the next sentence says what it is.
    fund = f"No. It is a safe investment with assured returns. The Lumora Bluechip Fund is an equity fund. {MF_DISCLAIMER}"
    assert rules(fund)["MF_NO_GUARANTEE"] is Severity.BLOCK
    fd = ("Yes. It is safe up to the insured limit. Deposits are insured by DICGC up to Rs 5 lakh. "
          f"The Bluechip Fund is different. {MF_DISCLAIMER}")
    assert "MF_NO_GUARANTEE" not in rules(fd)
