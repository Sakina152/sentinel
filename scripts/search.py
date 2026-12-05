"""Try hybrid search from the command line.

Usage:
    .venv/Scripts/python scripts/search.py "can I break my FD early?"
    .venv/Scripts/python scripts/search.py "2 year FD rate" --as-of 2026-06-01
"""

from __future__ import annotations

import argparse
from datetime import date

from sentinel.config import get_settings
from sentinel.db import connect
from sentinel.retrieval import Retriever
from sentinel.retrieval.embedder import FastEmbedEmbedder
from sentinel.retrieval.store import PgChunkStore
from sentinel.runtime import run


async def main(query: str, as_of: date, institution: str, top_n: int) -> None:
    embedder = FastEmbedEmbedder()
    conn = await connect(get_settings().supabase_db_url)
    try:
        hits = await Retriever(PgChunkStore(conn), embedder).search(query, institution, as_of, top_n)
    finally:
        await conn.close()

    print(f'"{query}"  (as of {as_of})\n')
    for i, h in enumerate(hits, start=1):
        c = h.chunk
        print(f"{i}. [{c.doc_id}] {c.title}" + (f" / {c.section}" if c.section else ""))
        print(f"   score {h.score:.4f}  vector rank {h.vector_rank}  keyword rank {h.keyword_rank}")
        print(f"   {c.content[:160].replace(chr(10), ' ')}...\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("query")
    p.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    p.add_argument("--institution", default="lumora_bank")
    p.add_argument("--top", type=int, default=5)
    a = p.parse_args()
    run(main(a.query, a.as_of, a.institution, a.top))
