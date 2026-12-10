"""Append-only audit log: one row per customer question, in Postgres.

What a regulator or reviewer needs to reconstruct a decision later:
the masked question, the route, which source documents (and which VERSION)
were used, both models' answers with status, latency, token usage and the
model version actually served, every finding of every check, the repair
attempt, the step-by-step workflow trace, the decision and the final text.

Two safety properties:
1. Append-only, enforced by the DATABASE, not just by our code: triggers
   reject UPDATE, DELETE and TRUNCATE. Even a bug (or a compromised app
   account without owner rights) can't rewrite history.
2. No raw personal data: the pipeline only ever sees masked text, and every
   free-text field is passed through the PII masker AGAIN before it is
   stored (defence in depth: a model could echo something that looks like PII).
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

import psycopg
from psycopg import sql

from sentinel.safety import mask_pii


def _plain(value: Any) -> Any:
    """Dataclasses / enums / dates / Decimals -> JSON-safe values."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _plain(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    return value


def _mask(text: str | None) -> str | None:
    return mask_pii(text).text if text else text


def _audit_json(audit) -> dict:
    return {
        "model": audit.model, "text": _mask(audit.text), "insufficient": audit.insufficient,
        "sentences": [_mask(x) for x in audit.sentences],
        "numeric": _plain(audit.numeric), "compliance": _plain(audit.compliance),
        "grounding": [{"index": g.index, "verdict": g.verdict.value, "entailment": g.entailment,
                       "contradiction": g.contradiction, "source_id": g.source_id} for g in audit.grounding],
        "issues": _plain(audit.issues),
    }


def to_record(result, institution_id: str) -> dict:
    """Flatten a PipelineResult into the row we store. Pure: easy to test, no DB needed."""
    a = result.audit
    d = a.decision if a else None
    record = {
        "institution_id": institution_id,
        "as_of": result.as_of.isoformat(),
        "question_masked": _mask(result.question_masked),
        "pii_found": result.pii_found,
        "route": {"action": result.route.action.value, "intent": result.route.intent.value,
                  "risk": result.route.risk.value, "method": result.route.method.value,
                  "requires_referral": result.route.requires_referral},
        "action": d.action.value if d else f"route:{result.route.action.value}",
        "review": d.review.value if d else "none",
        "final_text": _mask(result.reply),
        "chosen_model": d.model if d else None,
        "detail": {
            "sources": [{"sid": s.sid, "chunk_id": s.chunk.chunk_id, "doc_id": s.chunk.doc_id,
                         "title": s.chunk.title, "section": s.chunk.section, "text": s.chunk.content,
                         "effective_from": s.chunk.effective_from.isoformat()} for s in result.sources],
            "candidates": [{"model": c.model, "status": c.status.value, "latency_ms": c.latency_ms,
                            "text": _mask(c.answer.answer) if c.ok else None, "error": _mask(c.error),
                            "issues": list(c.issues),
                            "usage": _plain(c.usage), "model_version": c.model_version, "cached": c.cached}
                           for c in result.candidates],
            "audits": [_audit_json(x) for x in a.audits] if a else [],
            "consistency": _plain(a.consistency) if a else None,
            "repair": ({"model": a.repair.model, "error": a.repair.error, "latency_ms": a.repair.latency_ms,
                        "usage": _plain(a.repair.usage)} if a and a.repair else None),
            "repaired": _audit_json(a.repaired) if a and a.repaired else None,
            "decision": {"reasons": d.reasons, "fixes_applied": d.fixes_applied} if d else None,
            "trace": a.trace if a else [],
        },
        "timings_ms": result.timings_ms,
    }
    return record


class AuditLogStore:
    def __init__(self, conn: psycopg.AsyncConnection, table: str = "audit_log") -> None:
        self._conn = conn
        self._table = table
        self._t = sql.Identifier(table)

    async def migrate(self) -> None:
        """Create the table and its append-only guard (safe to re-run)."""
        t, guard = self._t, sql.Identifier(f"{self._table}_append_only")
        fn = sql.Identifier(f"{self._table}_reject_change")
        statements = [
            sql.SQL("""
                create table if not exists {t} (
                    id               bigserial primary key,
                    created_at       timestamptz not null default now(),
                    institution_id   text not null,
                    as_of            date not null,
                    question_masked  text not null,
                    action           text not null,
                    review           text not null,
                    chosen_model     text,
                    final_text       text,
                    record           jsonb not null
                )""").format(t=t),
            sql.SQL("create index if not exists {i} on {t} (created_at desc)").format(
                i=sql.Identifier(f"{self._table}_created_idx"), t=t),
            sql.SQL("create index if not exists {i} on {t} (review) where review <> 'none'").format(
                i=sql.Identifier(f"{self._table}_review_idx"), t=t),
            sql.SQL("""
                create or replace function {fn}() returns trigger language plpgsql as $$
                begin
                    raise exception 'audit log is append-only: % is not allowed', tg_op;
                end $$""").format(fn=fn),
            sql.SQL("drop trigger if exists {g} on {t}").format(g=guard, t=t),
            sql.SQL("create trigger {g} before update or delete on {t} "
                    "for each row execute function {fn}()").format(g=guard, t=t, fn=fn),
            sql.SQL("drop trigger if exists {g} on {t}").format(g=sql.Identifier(f"{self._table}_no_truncate"), t=t),
            sql.SQL("create trigger {g} before truncate on {t} "
                    "for each statement execute function {fn}()").format(
                g=sql.Identifier(f"{self._table}_no_truncate"), t=t, fn=fn),
        ]
        for statement in statements:
            await self._conn.execute(statement)

    async def append(self, record: dict) -> int:
        cur = await self._conn.execute(
            sql.SQL("""insert into {t} (institution_id, as_of, question_masked, action, review,
                                        chosen_model, final_text, record)
                       values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""").format(t=self._t),
            (record["institution_id"], record["as_of"], record["question_masked"], record["action"],
             record["review"], record["chosen_model"], record["final_text"],
             json.dumps(record, ensure_ascii=False)))
        return (await cur.fetchone())[0]

    async def recent(self, limit: int = 20, needs_review: bool = False) -> list[dict]:
        where = sql.SQL("where review <> 'none'") if needs_review else sql.SQL("")
        cur = await self._conn.execute(
            sql.SQL("select id, created_at, record from {t} {w} order by id desc limit %s").format(
                t=self._t, w=where), (limit,))
        return [{"id": r[0], "created_at": r[1], **r[2]} for r in await cur.fetchall()]

    async def drop(self) -> None:
        """Tests only (DROP isn't blocked by the row/statement triggers)."""
        await self._conn.execute(sql.SQL("drop table if exists {t}").format(t=self._t))
        await self._conn.execute(sql.SQL("drop function if exists {fn}() cascade").format(
            fn=sql.Identifier(f"{self._table}_reject_change")))
