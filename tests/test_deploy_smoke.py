"""deploy/smoke_test.py against a fake local server (no network, no real backend)."""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("smoke_test", ROOT / "deploy" / "smoke_test.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

GOOD_HEALTH = {"status": "ok", "nli": True, "db": True, "models": {"answer": ["groq:a", "groq:b"]}}
GOOD_ANSWER = {"action": "allow", "chosen_model": "groq:b", "final_text": "A 2 year FD earns 7.00%.",
               "timings_ms": {"generate": 900.0}, "log_id": 7}


def serve(health=GOOD_HEALTH, answer=GOOD_ANSWER, fail_health_times=0, answer_status=200):
    state = {"health_calls": 0, "asked": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/api/health":
                return self._send(404, {"detail": "not found"})
            state["health_calls"] += 1
            if state["health_calls"] <= fail_health_times:
                return self._send(503, {"detail": "waking up"})
            self._send(200, health)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            state["asked"] = json.loads(self.rfile.read(length))
            self._send(answer_status, answer)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}", state


@pytest.fixture
def run():
    servers = []

    def _run(argv_extra=(), **kw):
        server, url, state = serve(**kw)
        servers.append(server)
        code = smoke.main([url + "/", "--wait", "5", "--poll", "0.05", *argv_extra])
        return code, state

    yield _run
    for s in servers:
        s.shutdown()


def test_healthy_backend_that_answers_passes(run, capsys):
    code, state = run()
    assert code == 0
    assert state["asked"]["question"] == smoke.DEFAULT_QUESTION
    out = capsys.readouterr().out
    assert "PASS" in out and "allow" in out


def test_waits_for_a_sleeping_backend_to_wake_up(run):
    code, state = run(fail_health_times=3)
    assert code == 0 and state["health_calls"] == 4


def test_unhealthy_parts_fail(run, capsys):
    code, _ = run(health={**GOOD_HEALTH, "db": False})
    assert code == 1 and "db" in capsys.readouterr().out


def test_health_only_skips_the_question(run):
    code, state = run(["--health-only"])
    assert code == 0 and state["asked"] is None


def test_an_error_from_ask_fails(run):
    code, _ = run(answer_status=500, answer={"detail": "boom"})
    assert code == 1


def test_an_answer_without_text_fails(run):
    code, _ = run(answer={**GOOD_ANSWER, "final_text": ""})
    assert code == 1


def test_backend_that_never_wakes_up_fails(capsys):
    assert smoke.main(["http://127.0.0.1:9", "--wait", "0.3", "--poll", "0.05"]) == 1
    assert "not healthy" in capsys.readouterr().out
