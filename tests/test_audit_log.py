"""Audit log: what gets stored (pure), how the pipeline writes it, and that the
database itself refuses to rewrite history (real Postgres, temp table)."""

import json
import uuid
from datetime import date

import psycopg
import pytest

from sentinel.audit.log import AuditLogStore, ReviewStore, _percentile, to_record
from sentinel.config import Settings
from sentinel.db import connect
from sentinel.pipeline.orchestrator import PipelineResult, Sentinel
from sentinel.routing.types import Intent, Method, decide
from tests.fakes import FakeLLM
from tests.test_orchestrator import ANSWER, FakeRetriever, FakeRouter
from tests.test_workflow import AS_OF, GOOD, Q, ROUTE, WRONG, cand, failed, judge_reply, sources, workflow  # noqa: F401

DB_URL = Settings().supabase_db_url
PHONE, PAN = "9876543210", "ABCPE1234F"


async def audited_result(lumora, sources, answers):  # noqa: F811
    judge = FakeLLM("groq:qwen", reply=judge_reply(GOOD))
    outcome = await workflow(lumora, judge).run(Q, AS_OF, ROUTE, sources, answers)
    return PipelineResult(Q, {}, ROUTE, AS_OF, sources=list(sources), candidates=list(answers),
                          timings_ms={"route": 1.0}, audit=outcome)


# ---------- to_record: pure, no DB ----------

async def test_record_keeps_everything_needed_to_reconstruct_a_repair(lumora, sources):  # noqa: F811
    r = await audited_result(lumora, sources, [cand("a", WRONG), failed("b")])
    rec = to_record(r, "lumora_bank")
    json.dumps(rec)  # must be storable as jsonb
    assert rec["action"] == r.audit.decision.action.value and rec["final_text"] == r.reply
    d = rec["detail"]
    assert [c["status"] for c in d["candidates"]] == ["ok", "timeout"]
    assert d["candidates"][1]["text"] is None and "30s" in d["candidates"][1]["error"]
    assert all(s["effective_from"] for s in d["sources"])  # which document VERSION was used
    assert all(g["entailment"] is None for a in d["audits"] for g in a["grounding"] if g["verdict"] == "skipped")
    assert all(s["text"] and s["title"] for s in d["sources"])  # the exact source text the answer was checked against
    a0 = d["audits"][0]
    assert a0["sentences"] and len(a0["grounding"]) <= len(a0["sentences"])  # verdicts point at these sentences
    issues = [i["code"] for a in d["audits"] for i in a["issues"]]
    assert issues, "the wrong 12.25% must be recorded as an issue"
    assert d["repair"]["model"] == "groq:qwen" and d["repaired"] is not None
    assert [t["step"] for t in d["trace"]][:2] == ["audit", "compare"]


async def test_personal_data_echoed_by_a_model_is_masked_before_storage(lumora, sources):  # noqa: F811
    leaky = GOOD + f" Call us on {PHONE}."
    r = await audited_result(lumora, sources, [cand("a", leaky), cand("b", GOOD)])
    stored = json.dumps(to_record(r, "lumora_bank"))
    assert PHONE not in stored and "[PHONE_1]" in stored


def test_canned_replies_are_logged_too():
    route = decide(Intent.ACCOUNT_SPECIFIC, "my balance?", Method.KNN, 1.0, "test")
    rec = to_record(PipelineResult("my balance?", {}, route, date(2026, 12, 9)), "bank")
    assert rec["action"] == f"route:{route.action.value}" and rec["final_text"] == route.canned_reply
    assert rec["detail"]["candidates"] == [] and rec["review"] == "none"


# ---------- the pipeline writes one row per question ----------

class MemoryLog:
    def __init__(self, fail=False):
        self.rows, self.fail = [], fail

    async def append(self, record):
        if self.fail:
            raise ConnectionError("db down")
        self.rows.append(record)
        return len(self.rows)


def pipeline(intent, audit_log):
    return Sentinel(institution_id="bank", bank_name="Test Bank", router=FakeRouter(intent),
                    retriever=FakeRetriever(), answering_clients=[FakeLLM("a", reply=ANSWER)],
                    model_timeout_s=1, audit_log=audit_log)


async def test_every_question_is_logged_without_raw_pii():
    store = MemoryLog()
    r1 = await pipeline(Intent.PRODUCT_INFO, store).handle(f"PAN {PAN}. 2 year FD rate?")
    r2 = await pipeline(Intent.ACCOUNT_SPECIFIC, store).handle(f"balance for {PHONE}?")
    assert (r1.log_id, r2.log_id) == (1, 2) and r1.log_error is None
    stored = json.dumps(store.rows)
    assert PAN not in stored and PHONE not in stored


async def test_log_failure_does_not_hide_the_answer():
    r = await pipeline(Intent.PRODUCT_INFO, MemoryLog(fail=True)).handle("2 year FD rate?")
    assert r.candidates and r.log_id is None and "db down" in r.log_error


# ---------- real Postgres: append-only is enforced by the database ----------

pg = pytest.mark.skipif(not DB_URL, reason="SUPABASE_DB_URL not set")


@pytest.fixture
async def store():
    conn = await connect(DB_URL)
    s = AuditLogStore(conn, table=f"audit_log_test_{uuid.uuid4().hex[:8]}")
    await s.migrate()
    await s.migrate()  # re-running the migration must be safe
    reviews = ReviewStore(conn, table=f"{s._table}_reviews", log_table=s._table)
    await reviews.migrate()
    s.review_store = reviews
    try:
        yield s, conn
    finally:
        await reviews.drop()
        await s.drop()
        await conn.close()


@pg
async def test_append_and_read_back(store, lumora, sources):  # noqa: F811
    s, _ = store
    r = await audited_result(lumora, sources, [cand("a", WRONG), cand("b", GOOD)])
    row_id = await s.append(to_record(r, "lumora_bank"))
    [row] = await s.recent(5)
    assert row["id"] == row_id and row["action"] == r.audit.decision.action.value
    assert row["detail"]["candidates"][0]["model"] == "a"


@pg
@pytest.mark.parametrize("statement", ["update {t} set action = 'allow'", "delete from {t}", "truncate {t} cascade"])
async def test_history_cannot_be_rewritten(store, statement):
    s, conn = store
    route = decide(Intent.ACCOUNT_SPECIFIC, "x", Method.KNN, 1.0, "test")
    await s.append(to_record(PipelineResult("x", {}, route, date(2026, 12, 9)), "bank"))
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        await conn.execute(statement.format(t=s._table))
    assert len(await s.recent(5)) == 1


@pg
async def test_reviews_are_append_only_and_drive_the_queue(store, lumora, sources):  # noqa: F811
    s, conn = store
    flagged = await audited_result(lumora, sources, [cand("a", WRONG), cand("b", GOOD)])  # models disagree -> review
    route = decide(Intent.ACCOUNT_SPECIFIC, "x", Method.KNN, 1.0, "test")
    first = await s.append(to_record(flagged, "lumora_bank"))
    await s.append(to_record(PipelineResult("x", {}, route, date(2026, 12, 9)), "bank"))
    assert flagged.audit.decision.review.value != "none"
    queue = await s.summaries(needs_review=True, unreviewed_only=True)
    assert [q["log_id"] for q in queue] == [first] and queue[0]["reviewed"] is False
    assert [q["action"] for q in await s.summaries(action="route:redirect")] == ["route:redirect"]

    v = await s.review_store.add(first, "approve", "reviewer 1", f"customer phone {PHONE} checked")
    assert PHONE not in v["note"]  # reviewer notes are masked too
    assert await s.summaries(needs_review=True, unreviewed_only=True) == []
    assert [r["verdict"] for r in await s.review_store.for_log(first)] == ["approve"]
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        await conn.execute(f"update {s.review_store._table} set verdict = 'reject'")
    with pytest.raises(psycopg.errors.CheckViolation):
        await s.review_store.add(first, "maybe", "reviewer 1")

    stats = await s.stats()
    assert stats["total"] == 2 and stats["pending_review"] == 0 and stats["latency_ms"]["p50"] is not None
    assert (await s.get(first))["id"] == first and await s.get(999_999) is None


def test_percentile_is_an_observed_value():
    assert _percentile([], 0.5) is None
    assert _percentile([10.0, 20.0, 30.0, 40.0], 0.5) == 20.0
    assert _percentile([10.0, 20.0, 30.0, 40.0], 0.95) == 40.0
