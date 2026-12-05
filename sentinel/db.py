"""Database connection helpers (Supabase Postgres + pgvector)."""

from __future__ import annotations

from urllib.parse import quote, unquote

import psycopg
from pgvector.psycopg import register_vector_async


class DatabaseNotConfiguredError(RuntimeError):
    pass


def safe_db_url(url: str) -> str:
    """Percent-encode the password in a postgres URL.

    Passwords often contain '@', ':' or '/', which break URL parsing
    (e.g. 'p@ss' makes the driver read 'ss@host' as the host name).
    The host never contains '@', so we split on the LAST '@'. unquote-then-
    quote makes this safe to apply to an already-encoded password too.
    """
    scheme, sep, rest = url.partition("://")
    if not sep or "@" not in rest:
        return url
    creds, _, hostpart = rest.rpartition("@")
    user, colon, password = creds.partition(":")
    if not colon:
        return url
    return f"{scheme}://{user}:{quote(unquote(password), safe='')}@{hostpart}"


async def connect(url: str) -> psycopg.AsyncConnection:
    if not url:
        raise DatabaseNotConfiguredError("Fill SUPABASE_DB_URL in .env")
    # prepare_threshold=None: Supabase's connection pooler (PgBouncer in
    # transaction mode) doesn't support server-side prepared statements.
    conn = await psycopg.AsyncConnection.connect(
        safe_db_url(url), connect_timeout=15, prepare_threshold=None, autocommit=True)
    await conn.execute("create extension if not exists vector")
    await register_vector_async(conn)
    return conn
