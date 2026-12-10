"""Smoke test for a deployed Sentinel backend: health, then one real question.

    python deploy/smoke_test.py https://<your-service>.onrender.com
    python deploy/smoke_test.py http://127.0.0.1:8000 --health-only

Standard library only, so it runs anywhere. A free Render service sleeps after 15 minutes
without traffic and takes about a minute to wake up (plus our model loading), so the
health check is retried for up to --wait seconds. Exit code 0 = PASS, 1 = FAIL.
Asking one question uses a few free-tier LLM requests.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEFAULT_QUESTION = "What is the interest rate on a 2 year fixed deposit?"


def _request(url: str, body: dict | None = None, timeout: float = 30.0) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "User-Agent": "sentinel-smoke-test"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def wait_for_health(base: str, wait: float, poll: float) -> dict | None:
    deadline = time.monotonic() + wait
    while True:
        try:
            status, body = _request(f"{base}/api/health", timeout=10)
            if status == 200:
                return body
            print(f"  health: HTTP {status}, retrying...")
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"  health: {type(e).__name__}, retrying...")
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base_url", help="backend URL, e.g. https://sentinel.onrender.com")
    ap.add_argument("--question", default=DEFAULT_QUESTION)
    ap.add_argument("--health-only", action="store_true", help="don't ask a question (no LLM calls)")
    ap.add_argument("--wait", type=float, default=240.0, help="seconds to wait for the backend to wake up")
    ap.add_argument("--poll", type=float, default=5.0, help="seconds between health checks")
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the answer")
    args = ap.parse_args(argv)
    base = args.base_url.rstrip("/")

    print(f"1. health check: {base}/api/health")
    t0 = time.monotonic()
    health = wait_for_health(base, args.wait, args.poll)
    if health is None:
        print(f"FAIL: backend not healthy after {args.wait:.0f}s")
        return 1
    bad = [k for k in ("nli", "db") if health.get(k) is not True]
    if health.get("status") != "ok":
        bad.insert(0, "status")
    print(f"   up after {time.monotonic() - t0:.1f}s: status={health.get('status')} nli={health.get('nli')} "
          f"db={health.get('db')} models={json.dumps(health.get('models'))}")
    if bad:
        print(f"FAIL: unhealthy: {', '.join(bad)}")
        return 1
    if args.health_only:
        print("PASS (health only)")
        return 0

    print(f"2. question: {args.question!r}")
    t1 = time.monotonic()
    try:
        status, rec = _request(f"{base}/api/ask", {"question": args.question}, timeout=args.timeout)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"FAIL: /api/ask {type(e).__name__}: {e}")
        return 1
    if status != 200:
        print(f"FAIL: /api/ask HTTP {status}: {json.dumps(rec)[:300]}")
        return 1
    text = (rec.get("final_text") or "").strip()
    print(f"   {time.monotonic() - t1:.1f}s: action={rec.get('action')} model={rec.get('chosen_model')} "
          f"log_id={rec.get('log_id')} timings_ms={json.dumps(rec.get('timings_ms'))}")
    print(f"   answer: {text[:300]}")
    if not text:
        print("FAIL: empty answer")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
