from datetime import date

from sentinel.kb.documents import parse_document
from sentinel.retrieval.chunks import build_corpus, chunk_document, product_fact_sheets

DOC = parse_document(
    "---\ndoc_id: D1\ntitle: FD Policy\nsource: S\neffective_from: 2026-04-01\n---\n"
    "Intro text.\n\n## Eligibility\nAll FDs.\n\n## Penalty\n1% p.a.\n\n## Empty\n\n", "d.md")


def test_document_split_by_headings():
    chunks = chunk_document(DOC, "policy", "bank")
    assert [c.chunk_id for c in chunks] == ["D1#intro", "D1#eligibility", "D1#penalty"]
    assert chunks[2].content == "1% p.a."
    assert chunks[2].section == "Penalty"


def test_embed_text_carries_title_and_section():
    penalty = chunk_document(DOC, "policy", "bank")[2]
    assert penalty.embed_text.startswith("FD Policy - Penalty\n")


def test_content_hash_changes_with_model_and_text():
    a = chunk_document(DOC, "policy", "bank")[2]
    assert a.content_hash("m1") != a.content_hash("m2")
    assert a.content_hash("m1") == a.content_hash("m1")


def test_fd_fact_sheets_have_validity_ranges(lumora):
    fd = {c.doc_id: c for c in product_fact_sheets(lumora) if c.chunk_id.endswith("#fd")}
    old, new = fd["lumora_bank:fd_rates:FD-2026-04"], fd["lumora_bank:fd_rates:FD-2026-11"]
    assert (old.effective_from, old.effective_to) == (date(2026, 4, 1), date(2026, 11, 14))
    assert (new.effective_from, new.effective_to) == (date(2026, 11, 15), None)
    assert "730 to 1094 days: 7.00% p.a." in new.content
    assert "730 to 1094 days: 7.25% p.a." in old.content


def test_fact_sheets_render_key_facts(lumora):
    by_id = {c.chunk_id: c.content for c in product_fact_sheets(lumora)}
    assert "No foreclosure or prepayment charges." in by_id["lumora_bank:loans:LOANS-2026-04#home_loan"]
    assert "Lock-in period: 3 years." in by_id["lumora_bank:mutual_funds:MF-2026-04#tax_saver"]
    assert "Riskometer: Very High" in by_id["lumora_bank:mutual_funds:MF-2026-04#bluechip"]


def test_corpus_scopes_regulations_as_shared(lumora, regulations):
    corpus = build_corpus(lumora, regulations)
    regs = [c for c in corpus if c.doc_type == "regulation"]
    assert regs and all(c.institution_id is None for c in regs)
    assert all(c.institution_id == "lumora_bank" for c in corpus if c.doc_type != "regulation")
    assert len({c.chunk_id for c in corpus}) == len(corpus)
