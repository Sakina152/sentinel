"""Turn documents and product data into searchable chunks.

Two sources:
1. Policy/regulation Markdown: split on '## ' headings. Each section is one
   self-contained rule, which is the right size for both search and the NLI
   check (an NLI model compares a claim to a short passage, not a whole PDF).
2. Structured product data: rendered into short "fact sheets" per product
   and per version, so the answering models can read rates in their context.
   The exact numbers still come from the typed data for the numeric checks.

Every chunk carries an effective date range, so search can return only what
was valid on a given date.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Sequence

from sentinel.kb.documents import Document
from sentinel.kb.loader import InstitutionData
from sentinel.kb.models import Versioned
from sentinel.kb.versioning import VersionHistory

DocType = Literal["policy", "regulation", "product_data"]


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    institution_id: str | None  # None = shared (regulations)
    doc_id: str
    doc_type: DocType
    title: str
    section: str | None
    content: str
    effective_from: date
    effective_to: date | None  # None = still in force

    @property
    def embed_text(self) -> str:
        # Title and section are prepended so a chunk like "No interest is
        # paid within 7 days" still carries its context ("FD withdrawal").
        header = f"{self.title} - {self.section}" if self.section else self.title
        return f"{header}\n{self.content}"

    def content_hash(self, model_name: str) -> str:
        return hashlib.sha256(f"{model_name}\n{self.embed_text}".encode()).hexdigest()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ------------------------------------------------------------------ documents

def chunk_document(doc: Document, doc_type: DocType, institution_id: str | None) -> list[Chunk]:
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in doc.body.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        else:
            sections[-1][1].append(line)

    chunks = []
    for heading, lines in sections:
        text = "\n".join(lines).strip()
        if not text:
            continue
        chunks.append(Chunk(
            chunk_id=f"{doc.doc_id}#{_slug(heading) if heading else 'intro'}",
            institution_id=institution_id,
            doc_id=doc.doc_id,
            doc_type=doc_type,
            title=doc.title,
            section=heading,
            content=text,
            effective_from=doc.effective_from,
            effective_to=None,
        ))
    return chunks


# ---------------------------------------------------------- product fact sheets

def _pct(value: Decimal) -> str:
    return f"{value}%"


def _rupees(value: Decimal | None) -> str:
    return "no limit" if value is None else f"Rs {value:,}"


def _validity(history: VersionHistory) -> list[tuple[Versioned, date | None]]:
    """Pair each version with the last day it was in force (None = current)."""
    versions = history.versions
    ends = [nxt.effective_from - timedelta(days=1) for nxt in versions[1:]] + [None]
    return list(zip(versions, ends))


def _fact(inst: str, kind: str, version: Versioned, end: date | None, item_id: str,
          title: str, content: str) -> Chunk:
    doc_id = f"{inst}:{kind}:{version.version}"
    return Chunk(
        chunk_id=f"{doc_id}#{item_id}",
        institution_id=inst,
        doc_id=doc_id,
        doc_type="product_data",
        title=title,
        section=f"rate card {version.version}, effective {version.effective_from}",
        content=content,
        effective_from=version.effective_from,
        effective_to=end,
    )


def product_fact_sheets(data: InstitutionData) -> list[Chunk]:
    inst = data.institution.id
    bank = data.institution.name
    chunks: list[Chunk] = []

    for card, end in _validity(data.fd_rates):
        slabs = "\n".join(f"- {s.min_days} to {s.max_days} days: {_pct(s.rate)} p.a."
                          for s in card.slabs)
        chunks.append(_fact(inst, "fd_rates", card, end, "fd", f"{bank} Fixed Deposit Interest Rates",
            f"Interest rates for fixed deposits, compounded {card.compounding}:\n{slabs}\n"
            f"Senior citizens (age {card.senior_citizen_age} and above) get an additional "
            f"{_pct(card.senior_citizen_premium)} p.a. Premature withdrawal penalty: "
            f"{_pct(card.premature_withdrawal_penalty)} p.a. Minimum deposit: "
            f"{_rupees(card.min_deposit)}."))

    for book, end in _validity(data.loans):
        for p in book.products:
            foreclosure = ("No foreclosure or prepayment charges." if p.foreclosure_charge_pct == 0
                           else f"Foreclosure charge: {_pct(p.foreclosure_charge_pct)} of outstanding "
                                f"principal, allowed after {p.foreclosure_allowed_after_emis} EMIs.")
            chunks.append(_fact(inst, "loans", book, end, p.id, p.name,
                f"{p.name}: {p.rate_type} interest rate of {_pct(p.interest_rate)} p.a. "
                f"Maximum tenure {p.max_tenure_months} months. Processing fee "
                f"{_pct(p.processing_fee_pct)} of the loan amount (minimum "
                f"{_rupees(p.processing_fee_min)}, maximum {_rupees(p.processing_fee_max)}) "
                f"plus GST at {_pct(book.gst_rate)}. {foreclosure}"))

    for book, end in _validity(data.credit_cards):
        for c in book.cards:
            waiver = (f" Annual fee waived on yearly spend of {_rupees(c.annual_fee_waiver_spend)} or more."
                      if c.annual_fee_waiver_spend else "")
            late = "; ".join(
                f"{'above previous tier' if t.max_due is None else f'due up to {_rupees(t.max_due)}'}: "
                f"{_rupees(t.fee)}" for t in c.late_payment_fee)
            chunks.append(_fact(inst, "credit_cards", book, end, c.id, c.name,
                f"{c.name}: joining fee {_rupees(c.joining_fee)}, annual fee "
                f"{_rupees(c.annual_fee)}.{waiver} Finance charges "
                f"{_pct(c.finance_charge_monthly_pct)} per month. Cash advance fee "
                f"{_pct(c.cash_advance_fee_pct)} (minimum {_rupees(c.cash_advance_fee_min)}). "
                f"Late payment fee by amount due: {late}. All fees exclude GST at {_pct(book.gst_rate)}."))

    for book, end in _validity(data.mutual_funds):
        for s in book.schemes:
            if s.exit_load:
                loads = "; ".join(f"{_pct(t.pct)} if redeemed within {t.within_days} days"
                                  for t in s.exit_load)
                exit_load = f"Exit load: {loads}; nil after that."
            else:
                exit_load = "No exit load."
            lock_in = (f" Lock-in period: {s.lock_in_years} years." if s.lock_in_years else "")
            chunks.append(_fact(inst, "mutual_funds", book, end, s.id, s.name,
                f"{s.name} ({book.amc}), category {s.category}. Riskometer: {s.riskometer}. "
                f"Benchmark: {s.benchmark}. Expense ratio: {_pct(s.expense_ratio_direct)} "
                f"(direct plan), {_pct(s.expense_ratio_regular)} (regular plan). Minimum SIP "
                f"{_rupees(s.min_sip)}, minimum lump sum {_rupees(s.min_lumpsum)}.{lock_in} "
                f"{exit_load}"))

    return chunks


def build_corpus(data: InstitutionData, regulations: Sequence[Document]) -> list[Chunk]:
    """Everything one institution's assistant can search over."""
    inst = data.institution.id
    chunks = product_fact_sheets(data)
    for doc in data.policies:
        chunks += chunk_document(doc, "policy", inst)
    for doc in regulations:
        chunks += chunk_document(doc, "regulation", None)

    ids = [c.chunk_id for c in chunks]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate chunk ids: {sorted(dupes)}")
    return chunks
