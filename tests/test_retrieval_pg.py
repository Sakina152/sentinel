"""Integration tests against the real Supabase database.

Each run uses its own temporary table, which is dropped afterwards, so the
real `kb_chunks` table is never touched. Skipped when SUPABASE_DB_URL is empty.
"""

import uuid
from datetime import date

import pytest

from sentinel.config import Settings
from sentinel.db import connect
from sentinel.retrieval import Retriever, build_corpus, sync_corpus
from sentinel.retrieval.store import PgChunkStore
from tests.fakes import HashEmbedder

DB_URL = Settings().supabase_db_url
pytestmark = pytest.mark.skipif(not DB_URL, reason="SUPABASE_DB_URL not set")


@pytest.fixture
async def store():
    conn = await connect(DB_URL)
    s = PgChunkStore(conn, table=f"kb_chunks_test_{uuid.uuid4().hex[:8]}")
    await s.migrate()
    try:
        yield s
    finally:
        await s.drop()
        await conn.close()


async def test_sync_is_idempotent_and_removes_stale_chunks(store, lumora, regulations):
    embedder = HashEmbedder()
    corpus = build_corpus(lumora, regulations)

    first = await sync_corpus(store, embedder, corpus, "lumora_bank")
    assert (first.embedded, first.deleted) == (len(corpus), 0)

    second = await sync_corpus(store, embedder, corpus, "lumora_bank")
    assert (second.embedded, second.unchanged) == (0, len(corpus))

    third = await sync_corpus(store, embedder, corpus[1:], "lumora_bank")
    assert third.deleted == 1


async def test_search_returns_only_the_rate_card_in_force(store, lumora, regulations):
    await sync_corpus(store, HashEmbedder(), build_corpus(lumora, regulations), "lumora_bank")
    retriever = Retriever(store, HashEmbedder())

    def fd_cards(hits):
        return {h.chunk.doc_id for h in hits if h.chunk.chunk_id.endswith("#fd")}

    june = await retriever.search("fixed deposit interest rates", "lumora_bank", date(2026, 6, 1), top_n=10)
    dec = await retriever.search("fixed deposit interest rates", "lumora_bank", date(2026, 12, 1), top_n=10)
    assert fd_cards(june) == {"lumora_bank:fd_rates:FD-2026-04"}
    assert fd_cards(dec) == {"lumora_bank:fd_rates:FD-2026-11"}


async def test_keyword_search_finds_exact_terms(store, lumora, regulations):
    await sync_corpus(store, HashEmbedder(), build_corpus(lumora, regulations), "lumora_bank")
    hits = await Retriever(store, HashEmbedder()).search(
        "ELSS lock-in period", "lumora_bank", date(2026, 12, 1))
    assert hits[0].keyword_rank is not None
    assert {"SEBI-ELSS-IA", "lumora_bank:mutual_funds:MF-2026-04"} & {h.chunk.doc_id for h in hits[:3]}


async def test_other_institutions_data_is_not_returned(store, lumora, regulations):
    await sync_corpus(store, HashEmbedder(), build_corpus(lumora, regulations), "lumora_bank")
    hits = await Retriever(store, HashEmbedder()).search(
        "fixed deposit rates", "some_other_bank", date(2026, 12, 1), top_n=20)
    assert hits and all(h.chunk.institution_id is None for h in hits)  # only shared regulations
