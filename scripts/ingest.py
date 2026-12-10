"""Load an institution's knowledge base into Supabase (embeddings + full-text).

Usage:
    .venv/Scripts/python scripts/ingest.py               # defaults to lumora_bank
    .venv/Scripts/python scripts/ingest.py lumora_bank

Safe to re-run: unchanged chunks are not re-embedded, removed ones are deleted.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from sentinel.audit.log import AuditLogStore, ReviewStore
from sentinel.config import get_settings
from sentinel.db import connect
from sentinel.kb import load_institution, load_regulations
from sentinel.retrieval import build_corpus, sync_corpus
from sentinel.retrieval.embedder import FastEmbedEmbedder
from sentinel.retrieval.store import PgChunkStore
from sentinel.runtime import run

DATA = Path(__file__).resolve().parents[1] / "data"


async def main(institution_id: str) -> None:
    data = load_institution(DATA / "institutions" / institution_id)
    corpus = build_corpus(data, load_regulations(DATA / "regulations"))
    print(f"{data.institution.name}: {len(corpus)} chunks")

    start = time.perf_counter()
    embedder = FastEmbedEmbedder()  # first run downloads the model (~130 MB)
    conn = await connect(get_settings().supabase_db_url)
    try:
        store = PgChunkStore(conn)
        await store.migrate()
        await AuditLogStore(conn).migrate()  # append-only decision log (Step 4C)
        await ReviewStore(conn).migrate()  # append-only reviewer verdicts
        report = await sync_corpus(store, embedder, corpus, institution_id)
    finally:
        await conn.close()

    print(f"embedded {report.embedded}, unchanged {report.unchanged}, "
          f"deleted {report.deleted} in {time.perf_counter() - start:.1f}s")


if __name__ == "__main__":
    run(main(sys.argv[1] if len(sys.argv) > 1 else "lumora_bank"))
