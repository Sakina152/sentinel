"""Chunk storage and hybrid search in Postgres (pgvector + full-text search).

One SQL round trip runs both searches with the same filters:
  - vector search: cosine distance on the embedding (meaning)
  - keyword search: Postgres full-text search (exact terms like "ELSS", "EMI")
and returns each list's ranks. Python then merges them with RRF (fusion.py),
so the fusion logic lives in one tested place.

Why both: embeddings are good at paraphrases ("break my FD early" ≈
"premature withdrawal") but weak on exact codes and numbers. Keyword search is
the opposite. Each covers the other's blind spot.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import psycopg
from pgvector import Vector
from psycopg import sql

from sentinel.retrieval.chunks import Chunk

_COLUMNS = ("chunk_id, institution_id, doc_id, doc_type, title, section, content, "
            "effective_from, effective_to")

# Only chunks of this institution (or shared regulations) that were in force on as_of.
_SCOPE = """(institution_id = %(inst)s or institution_id is null)
    and effective_from <= %(as_of)s
    and (effective_to is null or effective_to >= %(as_of)s)"""


@dataclass(frozen=True)
class RankedIds:
    vector: list[str]
    keyword: list[str]


class PgChunkStore:
    def __init__(self, conn: psycopg.AsyncConnection, table: str = "kb_chunks", dim: int = 384) -> None:
        self._conn = conn
        self._table = table
        self._t = sql.Identifier(table)
        self.dim = dim

    async def migrate(self) -> None:
        """Create the table and indexes if they don't exist (safe to re-run)."""
        t, name = self._t, self._table
        statements = [
            sql.SQL("""
                create table if not exists {t} (
                    chunk_id        text primary key,
                    institution_id  text,
                    doc_id          text not null,
                    doc_type        text not null
                        check (doc_type in ('policy', 'regulation', 'product_data')),
                    title           text not null,
                    section         text,
                    content         text not null,
                    effective_from  date not null,
                    effective_to    date,
                    embedding_model text not null,
                    content_hash    text not null,
                    embedding       vector({dim}) not null,
                    tsv tsvector generated always as (
                        to_tsvector('english', title || ' ' || coalesce(section, '') || ' ' || content)
                    ) stored,
                    updated_at      timestamptz not null default now(),
                    check (effective_to is null or effective_to >= effective_from)
                )""").format(t=t, dim=sql.SQL(str(int(self.dim)))),
            sql.SQL("create index if not exists {i} on {t} using gin (tsv)").format(
                i=sql.Identifier(f"{name}_tsv_idx"), t=t),
            sql.SQL("create index if not exists {i} on {t} using hnsw (embedding vector_cosine_ops)").format(
                i=sql.Identifier(f"{name}_embedding_idx"), t=t),
            sql.SQL("create index if not exists {i} on {t} (institution_id, effective_from)").format(
                i=sql.Identifier(f"{name}_scope_idx"), t=t),
        ]
        for stmt in statements:
            await self._conn.execute(stmt)

    async def drop(self) -> None:
        await self._conn.execute(sql.SQL("drop table if exists {t}").format(t=self._t))

    async def existing_hashes(self, institution_id: str) -> dict[str, str]:
        cur = await self._conn.execute(
            sql.SQL("select chunk_id, content_hash from {t} "
                    "where institution_id = %s or institution_id is null").format(t=self._t),
            (institution_id,))
        return dict(await cur.fetchall())

    async def upsert(self, rows: list[tuple[Chunk, str, str, list[float]]]) -> None:
        """rows: (chunk, embedding_model, content_hash, embedding)."""
        if not rows:
            return
        query = sql.SQL("""
            insert into {t} (chunk_id, institution_id, doc_id, doc_type, title, section, content,
                             effective_from, effective_to, embedding_model, content_hash, embedding)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (chunk_id) do update set
                institution_id = excluded.institution_id, doc_id = excluded.doc_id,
                doc_type = excluded.doc_type, title = excluded.title, section = excluded.section,
                content = excluded.content, effective_from = excluded.effective_from,
                effective_to = excluded.effective_to, embedding_model = excluded.embedding_model,
                content_hash = excluded.content_hash, embedding = excluded.embedding,
                updated_at = now()""").format(t=self._t)
        async with self._conn.cursor() as cur:
            await cur.executemany(query, [
                (c.chunk_id, c.institution_id, c.doc_id, c.doc_type, c.title, c.section, c.content,
                 c.effective_from, c.effective_to, model, h, Vector(vec))
                for c, model, h, vec in rows])

    async def delete(self, chunk_ids: list[str]) -> None:
        if chunk_ids:
            await self._conn.execute(
                sql.SQL("delete from {t} where chunk_id = any(%s)").format(t=self._t), (chunk_ids,))

    async def ranked_ids(self, query_text: str, query_vec: list[float], institution_id: str,
                         as_of: date, k: int) -> RankedIds:
        """Top-k chunk ids from vector search and from keyword search."""
        # Keyword query uses OR between terms: natural questions contain many
        # words, and requiring all of them (AND) would usually match nothing.
        query = sql.SQL(f"""
            with vec as (
                select chunk_id, row_number() over (order by embedding <=> %(qvec)s) as rnk
                from {{t}} where {_SCOPE}
                order by embedding <=> %(qvec)s
                limit %(k)s
            ),
            q as (
                select to_tsquery('simple',
                         coalesce(string_agg(quote_literal(lexeme), ' | '), '')) as query
                from unnest(tsvector_to_array(to_tsvector('english', %(qtext)s))) as lexeme
            ),
            kw as (
                select c.chunk_id, row_number() over (order by ts_rank_cd(c.tsv, q.query) desc) as rnk
                from {{t}} c, q
                where c.tsv @@ q.query and {_SCOPE}
                order by ts_rank_cd(c.tsv, q.query) desc
                limit %(k)s
            )
            select 'vector' as source, rnk, chunk_id from vec
            union all
            select 'keyword', rnk, chunk_id from kw
            """).format(t=self._t)
        cur = await self._conn.execute(query, {
            "qvec": Vector(query_vec), "qtext": query_text, "inst": institution_id,
            "as_of": as_of, "k": k})
        rows = await cur.fetchall()
        by_source: dict[str, list[tuple[int, str]]] = {"vector": [], "keyword": []}
        for source, rank, chunk_id in rows:
            by_source[source].append((rank, chunk_id))
        return RankedIds(vector=[cid for _, cid in sorted(by_source["vector"])],
                         keyword=[cid for _, cid in sorted(by_source["keyword"])])

    async def get_chunks(self, chunk_ids: list[str]) -> dict[str, Chunk]:
        if not chunk_ids:
            return {}
        cur = await self._conn.execute(
            sql.SQL(f"select {_COLUMNS} from {{t}} where chunk_id = any(%s)").format(t=self._t),
            (chunk_ids,))
        return {row[0]: Chunk(*row) for row in await cur.fetchall()}
