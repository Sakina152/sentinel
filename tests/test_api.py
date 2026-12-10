"""HTTP API: real routes and the real pipeline, with fake models/router/retriever and in-memory stores."""

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from sentinel.api.app import RateLimiter, Services, create_app, kb_documents
from sentinel.config import Settings
from sentinel.routing.types import Intent
from tests.test_audit_log import PHONE, MemoryLog, pipeline


class MemoryStores(MemoryLog):
    """AuditLogStore + ReviewStore, in memory."""

    def __init__(self):
        super().__init__()
        self.reviews = []

    async def get(self, log_id):
        if 1 <= log_id <= len(self.rows):
            return {"id": log_id, "created_at": datetime(2026, 12, 10, tzinfo=timezone.utc), **self.rows[log_id - 1]}
        return None

    async def summaries(self, limit=20, needs_review=False, unreviewed_only=False, action=None):
        out = []
        for i, r in reversed(list(enumerate(self.rows, start=1))):
            reviewed = any(v["log_id"] == i for v in self.reviews)
            if needs_review and r["review"] == "none" or unreviewed_only and reviewed or action and r["action"] != action:
                continue
            out.append({"log_id": i, "question_masked": r["question_masked"], "action": r["action"],
                        "review": r["review"], "chosen_model": r["chosen_model"], "reviewed": reviewed})
        return out[:limit]

    async def stats(self):
        return {"total": len(self.rows), "by_action": {}, "pending_review": 0, "latency_ms": {"p50": None, "p95": None}}

    async def add(self, log_id, verdict, reviewer, note=None):
        self.reviews.append({"review_id": len(self.reviews) + 1, "log_id": log_id, "verdict": verdict,
                             "reviewer": reviewer, "note": note})
        return self.reviews[-1]

    async def for_log(self, log_id):
        return [v for v in self.reviews if v["log_id"] == log_id]


def make_client(intent=Intent.PRODUCT_INFO, **settings):
    stores = MemoryStores()

    @asynccontextmanager
    async def services(_settings):
        async def health():
            return {"status": "ok", "nli": False, "db": True, "models": {}, "institution": "bank"}
        yield Services(sentinel=pipeline(intent, stores), log=stores, reviews=stores,
                       institution={"id": "bank", "name": "Test Bank", "fictional": True, "regulators": []},
                       documents=[{"doc_id": "D1"}], health=health, eval_summary={"systems": []})

    app = create_app(services, Settings(_env_file=None, **settings))
    return TestClient(app), stores


def test_ask_returns_the_audit_record_and_logs_it_masked():
    client, stores = make_client()
    with client:
        r = client.post("/api/ask", json={"question": f"2 year FD rate? call me on {PHONE}"})
    assert r.status_code == 200
    body = r.json()
    assert body["log_id"] == 1 and body["log_error"] is None
    assert PHONE not in r.text and "[PHONE_1]" in body["question_masked"]
    assert body["detail"]["candidates"] and body["timings_ms"]["generate"] >= 0
    assert len(stores.rows) == 1


def test_stream_sends_stages_in_order_then_the_result():
    client, _ = make_client()
    with client:
        r = client.post("/api/ask/stream", json={"question": "2 year FD rate?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in r.text.strip().split("\n\n")]
    stages = [(d["stage"], d["status"]) for e, d in events if e == "stage"]
    assert stages == [("mask", "start"), ("mask", "done"), ("route", "start"), ("route", "done"),
                      ("retrieve", "start"), ("retrieve", "done"), ("generate", "start"), ("generate", "done"),
                      ("log", "start"), ("log", "done")]  # this fake pipeline has no auditor
    assert events[-1][0] == "result" and events[-1][1]["log_id"] == 1


def test_canned_reply_skips_retrieval_in_the_stream():
    client, _ = make_client(Intent.ACCOUNT_SPECIFIC)
    with client:
        r = client.post("/api/ask/stream", json={"question": "what is my balance?"})
    assert '"retrieve"' not in r.text and "event: result" in r.text and '"route:' in r.text


@pytest.mark.parametrize("body", [{"question": ""}, {"question": "x" * 1001}, {"question": "ok", "as_of": "bad"}])
def test_bad_input_is_a_400_with_a_message(body):
    client, _ = make_client()
    with client:
        r = client.post("/api/ask", json=body)
    assert r.status_code == 400 and r.json()["detail"]


def test_rate_limit_protects_the_free_quota():
    client, _ = make_client(ask_per_minute=2)
    with client:
        codes = [client.post("/api/ask", json={"question": "FD rate?"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_rate_limiter_window_and_daily_cap():
    now = [1_000_000.0]
    rl = RateLimiter(per_minute=1, per_day=2, clock=lambda: now[0])
    assert rl.check("a") is None and rl.check("a") and rl.check("b") is None
    now[0] += 61
    assert "daily" in rl.check("a")  # 2 asked today: the shared daily budget is used up
    now[0] += 86_400
    assert rl.check("a") is None  # new day


def test_review_flow_never_changes_the_log_row():
    client, stores = make_client()
    with client:
        client.post("/api/ask", json={"question": "2 year FD rate?"})
        before = json.dumps(stores.rows)
        r = client.post("/api/reviews/1", json={"verdict": "approve", "reviewer": "me", "note": "fine"})
        assert r.status_code == 200 and r.json()["verdict"] == "approve"
        detail = client.get("/api/log/1").json()
        assert detail["log_id"] == 1 and detail["reviews"][0]["verdict"] == "approve"
        assert client.post("/api/reviews/99", json={"verdict": "approve", "reviewer": "me"}).status_code == 404
        assert client.post("/api/reviews/1", json={"verdict": "maybe", "reviewer": "me"}).status_code == 400
        assert client.get("/api/log/99").status_code == 404
    assert json.dumps(stores.rows) == before


def test_read_endpoints():
    client, _ = make_client()
    with client:
        client.post("/api/ask", json={"question": "2 year FD rate?"})
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/log").json()["items"][0]["log_id"] == 1
        assert client.get("/api/reviews").status_code == 200
        m = client.get("/api/metrics").json()
        assert m["live"]["total"] == 1 and "systems" in m["eval"]
        assert client.get("/api/kb").json()["institution"]["fictional"] is True


def test_cors_allows_only_configured_origins():
    client, _ = make_client(allowed_origins="https://sentinel.example")
    with client:
        ok = client.options("/api/ask", headers={"Origin": "https://sentinel.example",
                                                  "Access-Control-Request-Method": "POST"})
        bad = client.options("/api/ask", headers={"Origin": "https://evil.example",
                                                   "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "https://sentinel.example"
    assert "access-control-allow-origin" not in bad.headers


def test_importing_the_module_needs_no_keys_or_database():
    import sentinel.api.app as m
    assert callable(m.create_app)  # `app` is only built when uvicorn asks for it


def test_log_can_be_filtered_by_action():
    client, _ = make_client()
    with client:
        client.post("/api/ask", json={"question": "2 year FD rate?"})
        action = client.get("/api/log").json()["items"][0]["action"]
        assert len(client.get(f"/api/log?action={action}").json()["items"]) == 1
        assert client.get("/api/log?action=block").json()["items"] == []


def test_kb_lists_rate_cards_by_product_and_newest_version_first(lumora, regulations):
    docs = kb_documents(lumora, regulations)
    fd = [d for d in docs if d["family"] == "fd_rates"]
    assert [d["version"] for d in fd] == ["FD-2026-11", "FD-2026-04"]  # newest first
    loans = next(d for d in docs if d["family"] == "loans")
    assert loans["title"] == "Loan Rates and Charges"
    assert {"Lumora Home Loan", "Lumora Personal Loan", "Lumora Car Loan"} <= set(loans["sections"])
    assert docs[0]["doc_type"] == "product_data" and any(d["doc_type"] == "regulation" for d in docs)
