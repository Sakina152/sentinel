"""High-level retrieval: sync the corpus, and hybrid-search it."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
from typing import Sequence

from sentinel.retrieval.chunks import Chunk
from sentinel.retrieval.embedder import Embedder
from sentinel.retrieval.fusion import rrf_fuse
from sentinel.retrieval.store import PgChunkStore


@dataclass(frozen=True)
class SyncReport:
    embedded: int
    unchanged: int
    deleted: int


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float
    vector_rank: int | None
    keyword_rank: int | None


async def sync_corpus(store: PgChunkStore, embedder: Embedder, chunks: Sequence[Chunk],
                      institution_id: str) -> SyncReport:
    """Make the store match `chunks` exactly, re-embedding only what changed.

    Idempotent: running it twice in a row embeds nothing the second time.
    Embedding is the slow part, so skipping unchanged chunks (compared by a
    hash of text + model name) makes re-syncs near-instant.
    """
    if embedder.dim != store.dim:
        raise ValueError(f"embedder produces {embedder.dim}-d vectors, table expects {store.dim}")
    foreign = {c.institution_id for c in chunks} - {institution_id, None}
    if foreign:
        raise ValueError(f"chunks belong to other institutions: {foreign}")

    existing = await store.existing_hashes(institution_id)
    hashes = {c.chunk_id: c.content_hash(embedder.model_name) for c in chunks}
    changed = [c for c in chunks if existing.get(c.chunk_id) != hashes[c.chunk_id]]

    if changed:
        # Embedding is CPU-bound: run it in a worker thread so the event loop stays free.
        vectors = await asyncio.to_thread(embedder.embed_documents, [c.embed_text for c in changed])
        await store.upsert([(c, embedder.model_name, hashes[c.chunk_id], v)
                            for c, v in zip(changed, vectors)])

    stale = sorted(set(existing) - set(hashes))
    await store.delete(stale)
    return SyncReport(embedded=len(changed), unchanged=len(chunks) - len(changed), deleted=len(stale))


class Retriever:
    def __init__(self, store: PgChunkStore, embedder: Embedder, candidates: int = 20) -> None:
        self._store = store
        self._embedder = embedder
        self._candidates = candidates

    async def search(self, query: str, institution_id: str, as_of: date,
                     top_n: int = 5) -> list[SearchHit]:
        query_vec = await asyncio.to_thread(self._embedder.embed_query, query)
        ranked = await self._store.ranked_ids(query, query_vec, institution_id, as_of,
                                              k=self._candidates)
        fused = rrf_fuse([ranked.vector, ranked.keyword])[:top_n]
        chunks = await self._store.get_chunks([cid for cid, _ in fused])

        vec_rank = {cid: i for i, cid in enumerate(ranked.vector, start=1)}
        kw_rank = {cid: i for i, cid in enumerate(ranked.keyword, start=1)}
        return [SearchHit(chunks[cid], score, vec_rank.get(cid), kw_rank.get(cid))
                for cid, score in fused if cid in chunks]
