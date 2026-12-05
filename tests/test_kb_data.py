"""Loads the real Lumora Bank data and checks it behaves as documented."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.kb import NoVersionInEffectError, load_institution, load_regulations
from sentinel.kb.models import TenureOutOfRangeError

DATA = Path(__file__).resolve().parents[1] / "data"


def test_loader_entry_point_works():
    assert load_institution(DATA / "institutions" / "lumora_bank").institution.id == "lumora_bank"


def test_institution_is_marked_fictional(lumora):
    assert lumora.institution.name == "Lumora Bank"
    assert lumora.institution.fictional is True


def test_values_are_exact_decimals_not_floats(lumora):
    rate = lumora.fd_rates.latest().slabs[0].rate
    assert isinstance(rate, Decimal)
    assert rate == Decimal("3.50")


# ---- versioning: the "outdated rate" trap depends on this

def test_fd_rate_card_as_of_picks_the_version_in_force(lumora):
    assert lumora.fd_rates.as_of(date(2026, 6, 1)).version == "FD-2026-04"
    assert lumora.fd_rates.as_of(date(2026, 11, 14)).version == "FD-2026-04"
    assert lumora.fd_rates.as_of(date(2026, 11, 15)).version == "FD-2026-11"  # boundary
    assert lumora.fd_rates.as_of(date(2027, 3, 1)).version == "FD-2026-11"


def test_before_first_version_raises(lumora):
    with pytest.raises(NoVersionInEffectError):
        lumora.fd_rates.as_of(date(2025, 1, 1))


def test_two_year_rate_changed_between_versions(lumora):
    old = lumora.fd_rates.as_of(date(2026, 6, 1))
    new = lumora.fd_rates.as_of(date(2026, 12, 1))
    assert old.rate_for(730) == Decimal("7.25")
    assert new.rate_for(730) == Decimal("7.00")


# ---- FD lookups

@pytest.mark.parametrize("days, expected", [
    (7, "3.50"), (45, "3.50"), (46, "5.00"), (240, "6.00"),
    (365, "6.80"), (730, "7.00"), (1094, "7.00"), (3650, "6.50"),
])
def test_fd_slab_lookup(lumora, days, expected):
    assert lumora.fd_rates.latest().rate_for(days) == Decimal(expected)


def test_senior_citizen_premium_is_added(lumora):
    card = lumora.fd_rates.latest()
    assert card.rate_for(730, senior_citizen=True) == Decimal("7.50")


@pytest.mark.parametrize("days", [1, 6, 3651])
def test_tenure_outside_slabs_raises(lumora, days):
    with pytest.raises(TenureOutOfRangeError):
        lumora.fd_rates.latest().rate_for(days)


# ---- loans, cards, funds

def test_floating_home_loan_has_no_foreclosure_charge(lumora):
    home = lumora.loans.latest().product("home_loan")
    assert home.rate_type == "floating"
    assert home.foreclosure_charge_pct == 0


def test_unknown_product_gives_helpful_error(lumora):
    with pytest.raises(KeyError, match="known"):
        lumora.loans.latest().product("gold_loan")


def test_elss_has_three_year_lock_in(lumora):
    assert lumora.mutual_funds.latest().scheme("tax_saver").lock_in_years == 3


@pytest.mark.parametrize("days_held, expected", [
    (0, "0.0070"), (1, "0.0070"), (2, "0.0065"), (6, "0.0045"), (7, "0"), (100, "0"),
])
def test_liquid_fund_graded_exit_load(lumora, days_held, expected):
    liquid = lumora.mutual_funds.latest().scheme("liquid")
    assert liquid.exit_load_pct(days_held) == Decimal(expected)


@pytest.mark.parametrize("days_held, expected", [(364, "1.0"), (365, "1.0"), (366, "0")])
def test_bluechip_exit_load_boundary(lumora, days_held, expected):
    bluechip = lumora.mutual_funds.latest().scheme("bluechip")
    assert bluechip.exit_load_pct(days_held) == Decimal(expected)


def test_card_lookup(lumora):
    assert lumora.credit_cards.latest().card("everyday").annual_fee == Decimal("499")


# ---- documents

def test_policies_and_regulations_load_with_ids(lumora):
    regs = load_regulations(DATA / "regulations")
    ids = {d.doc_id for d in lumora.policies} | {d.doc_id for d in regs}
    assert {"LUM-POL-FD-001", "LUM-POL-COM-001", "SEBI-MF-ADV",
            "SEBI-ELSS-IA", "RBI-DEP-LOAN", "RBI-TAT-2019"} <= ids
    assert all(d.body for d in regs)
    assert all(d.regulator in {"RBI", "SEBI"} for d in regs)
