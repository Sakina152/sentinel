"""Bad data must be rejected at load time, before it can become 'ground truth'."""

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from sentinel.kb.documents import DocumentFormatError, parse_document
from sentinel.kb.loader import DataFileError, _load_history
from sentinel.kb.models import FDRateCard, LoanProduct, MutualFundScheme
from sentinel.kb.versioning import VersionHistory

FD_BASE = dict(version="v", effective_from=date(2026, 1, 1), compounding="quarterly",
               min_deposit=1000, senior_citizen_age=60, senior_citizen_premium="0.5",
               premature_withdrawal_penalty="1.0")


def test_fd_slabs_with_gap_rejected():
    with pytest.raises(ValidationError, match="no gaps or overlaps"):
        FDRateCard(**FD_BASE, slabs=[{"min_days": 7, "max_days": 45, "rate": "3.5"},
                                     {"min_days": 50, "max_days": 90, "rate": "5"}])


def test_fd_slabs_with_overlap_rejected():
    with pytest.raises(ValidationError, match="no gaps or overlaps"):
        FDRateCard(**FD_BASE, slabs=[{"min_days": 7, "max_days": 45, "rate": "3.5"},
                                     {"min_days": 40, "max_days": 90, "rate": "5"}])


def test_negative_rate_rejected():
    with pytest.raises(ValidationError):
        FDRateCard(**FD_BASE, slabs=[{"min_days": 7, "max_days": 45, "rate": "-1"}])


LOAN_BASE = dict(id="x", name="X", interest_rate="9", processing_fee_pct="1",
                 processing_fee_min=1000, processing_fee_max=5000, max_tenure_months=60)


def test_floating_loan_with_foreclosure_charge_rejected():
    with pytest.raises(ValidationError, match="RBI"):
        LoanProduct(**LOAN_BASE, rate_type="floating", foreclosure_charge_pct="2")


def test_fixed_loan_may_have_foreclosure_charge():
    assert LoanProduct(**LOAN_BASE, rate_type="fixed", foreclosure_charge_pct="2")


FUND_BASE = dict(id="f", name="F", riskometer="Very High", benchmark="B",
                 expense_ratio_direct="0.5", expense_ratio_regular="1.5",
                 min_sip=500, min_lumpsum=500, exit_load=[])


def test_elss_without_three_year_lock_in_rejected():
    with pytest.raises(ValidationError, match="SEBI"):
        MutualFundScheme(**FUND_BASE, category="ELSS", lock_in_years=1)


def test_invalid_riskometer_rejected():
    with pytest.raises(ValidationError):
        MutualFundScheme(**{**FUND_BASE, "riskometer": "Safe"}, category="Large Cap",
                         lock_in_years=0)


def test_duplicate_effective_dates_rejected():
    card = FDRateCard(**FD_BASE, slabs=[{"min_days": 7, "max_days": 45, "rate": "3.5"}])
    with pytest.raises(ValueError, match="share an effective date"):
        VersionHistory([card, card])


def test_file_name_must_match_effective_date(tmp_path: Path):
    (tmp_path / "2026-02-01.yaml").write_text(
        "version: v\neffective_from: 2026-01-01\ncompounding: quarterly\n"
        "min_deposit: 1000\nsenior_citizen_age: 60\nsenior_citizen_premium: 0.5\n"
        "premature_withdrawal_penalty: 1.0\n"
        "slabs:\n  - {min_days: 7, max_days: 45, rate: 3.5}\n", encoding="utf-8")
    with pytest.raises(DataFileError, match="file name must be the effective date"):
        _load_history(tmp_path, FDRateCard)


def test_document_without_front_matter_rejected():
    with pytest.raises(DocumentFormatError):
        parse_document("# Just a heading\n", "x.md")


def test_document_with_windows_line_endings_parses():
    text = "---\r\ndoc_id: D1\r\ntitle: T\r\nsource: S\r\neffective_from: 2026-01-01\r\n---\r\nBody\r\n"
    doc = parse_document(text, "x.md")
    assert doc.doc_id == "D1" and doc.body == "Body"
