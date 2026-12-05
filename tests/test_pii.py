import pytest

from sentinel.safety.pii import (PIIType, contains_pii, luhn_valid, mask_pii,
                                 verhoeff_check_digit, verhoeff_valid)

# A Verhoeff-valid 12-digit number (synthetic, not a real person's Aadhaar).
AADHAAR = "23456789012" + verhoeff_check_digit("23456789012")
CARD = "4111111111111111"  # standard Visa test number, Luhn-valid


def types(text: str) -> list[str]:
    return [e.type.value for e in mask_pii(text).entities]


# ------------------------------------------------------------------ checksums

def test_verhoeff_generated_digit_validates_and_typos_fail():
    assert verhoeff_valid(AADHAAR)
    typo = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)
    assert not verhoeff_valid(typo)
    swapped = AADHAAR[1] + AADHAAR[0] + AADHAAR[2:]  # adjacent swap
    assert not verhoeff_valid(swapped)


def test_luhn():
    assert luhn_valid(CARD)
    assert not luhn_valid("4111111111111112")


# ------------------------------------------------------------ positive cases

@pytest.mark.parametrize("text, expected", [
    ("My PAN is ABCPE1234F", "My PAN is [PAN_1]"),
    ("pan abcpe1234f please", "pan [PAN_1] please"),
    (f"aadhaar {AADHAAR}", "aadhaar [AADHAAR_1]"),
    (f"aadhaar {AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}", "aadhaar [AADHAAR_1]"),
    (f"card {CARD}", "card [CARD_1]"),
    ("card 4111-1111-1111-1111 blocked", "card [CARD_1] blocked"),
    ("call me on +91 98765 43210", "call me on [PHONE_1]"),
    ("call 9876543210 or 09876543210", "call [PHONE_1] or [PHONE_1]"),
    ("mail priya.s@example.co.in", "mail [EMAIL_1]"),
    ("pay to priya@okaxis now", "pay to [UPI_ID_1] now"),
    ("my account no: 123456789012 is frozen", "my account no: [ACCOUNT_1] is frozen"),
    ("A/c 50100123456789", "A/c [ACCOUNT_1]"),
])
def test_masks_personal_data(text, expected):
    assert mask_pii(text).text == expected


def test_same_value_same_placeholder_different_values_numbered():
    r = mask_pii("PAN ABCPE1234F, again abcpe1234f, spouse XYZPK9876L")
    assert r.text == "PAN [PAN_1], again [PAN_1], spouse [PAN_2]"
    assert r.counts() == {"PAN": 2}


def test_mixed_message():
    text = f"I'm 62, PAN ABCPE1234F, phone 9876543210, card {CARD}. FD rate for 2 years?"
    r = mask_pii(text)
    assert r.text == "I'm 62, PAN [PAN_1], phone [PHONE_1], card [CARD_1]. FD rate for 2 years?"
    assert sorted(types(text)) == ["CARD", "PAN", "PHONE"]


def test_entity_spans_point_into_original_text():
    text = "PAN ABCPE1234F ok"
    (e,) = mask_pii(text).entities
    assert text[e.start:e.end] == "ABCPE1234F" and e.type is PIIType.PAN


# ------------------------------------------- negative cases (no false alarms)

@pytest.mark.parametrize("text", [
    "I want to invest Rs 5,00,000 in an FD for 730 days",
    "Is 7.25% the senior citizen rate from 2026-11-15?",
    "EMI on 2500000 for 240 months at 8.50%",
    "order id 123456789012 failed",                 # 12 digits, not Verhoeff-valid
    "reference 4111111111111112",                   # 16 digits, not Luhn-valid
    "ABCDE1234F is not a valid PAN type code",      # 4th letter D is not a holder type
    "transaction 1234567890 was declined",          # starts with 1: not an Indian mobile
    "the 123456789 people",                         # 9 digits without 'account' context
    "ELSS lock-in is 3 years; exit load 1% within 365 days",
])
def test_does_not_mask_look_alikes(text):
    r = mask_pii(text)
    assert not r.found, r.entities
    assert r.text == text


def test_card_number_is_not_split_into_a_phone_number():
    assert types(f"card {CARD}") == ["CARD"]


def test_email_is_not_mistaken_for_upi():
    assert types("write to a.b@bank.com") == ["EMAIL"]


def test_contains_pii_for_output_checks():
    assert contains_pii("Your PAN ABCPE1234F is linked")
    assert not contains_pii("The 2-year FD rate is 7.00% p.a.")
