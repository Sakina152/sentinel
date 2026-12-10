"""Step 5 part 2: the end-to-end evaluation. Sentinel vs each single model, on real questions.

    .venv/Scripts/python -B scripts/run_eval.py                 # TEST split (the reported numbers)
    .venv/Scripts/python -B scripts/run_eval.py --limit 5       # quick smoke run
    .venv/Scripts/python -B scripts/run_eval.py --report-only   # rebuild the tables from saved results
    .venv/Scripts/python -B scripts/run_eval.py --replay-to after_fixes   # re-run today's code on the recorded
                                                # answers, offline (results/eval/after_fixes/); NOT held-out

Systems, all on the same questions:
  sentinel                 the full pipeline: mask -> route -> retrieve -> 2 models -> audit -> decision
  single:<model>           the same model, same retrieval and the same masked prompt, but no router and
                           no audit: its raw answer goes to the customer. (Masking is shared, so this
                           measures what the router + audit add.)
For questions the router answered, the single-model answers ARE Sentinel's two candidates (no extra
calls). For questions the router redirected/refused, each model is asked anyway (as a plain chatbot would).

Free tier: every model call goes through the record/replay cache (LLM_CACHE_MODE=record, set here), and
results are appended to results/eval/runs.jsonl one question at a time, so a run that hits the per-minute
limit waits and retries, and a run stopped by the daily limit resumes where it left off tomorrow without
paying for any finished call twice. Rate-limited questions are retried, never scored.
The audit log is NOT written (test questions must not fill the live log).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentinel.config import Settings  # noqa: E402
from sentinel.eval import load_eval_set  # noqa: E402
from sentinel.eval.costs import ModelCall  # noqa: E402
from sentinel.eval.metrics import QuestionResult, compare_systems, to_markdown  # noqa: E402
from sentinel.factory import DATA, open_sentinel  # noqa: E402
from sentinel.generation import build_request, generate_candidates, number_sources  # noqa: E402
from sentinel.kb import load_institution, load_regulations  # noqa: E402
from sentinel.routing.types import Action, Intent, Method, decide  # noqa: E402
from sentinel.runtime import run  # noqa: E402
from sentinel.safety import mask_pii  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "results" / "eval"
RUNS = OUT / "runs.jsonl"

_RATE_LIMITED = re.compile(r"429|rate.?limit|too many requests|RESOURCE_EXHAUSTED", re.I)
_DAILY = re.compile(r"per day|\bTPD\b|\bRPD\b|daily", re.I)


class RateLimited(Exception):
    def __init__(self, message: str, daily: bool) -> None:
        super().__init__(message)
        self.daily = daily


class _Warnings(logging.Handler):
    """Collects warnings logged during one question (the router logs its fallback failures)."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _bare(model: str) -> str:
    """'repair:groq:openai/gpt-oss-20b' -> 'openai/gpt-oss-20b' (the price-table key)."""
    return model.split(":", 2)[-1] if model.startswith("repair:") else model.split(":", 1)[-1]


def _call(model: str, usage) -> ModelCall | None:
    if usage is None:
        return None
    # output must include reasoning tokens; Groq's completion_tokens already does
    return ModelCall(_bare(model), usage.input_tokens, usage.output_tokens)


def _replay_misses(errors: list[str]) -> int:
    """Calls with no recorded answer in replay mode (the code now asks something new, e.g. a different repair)."""
    return sum(1 for e in errors if e and "mode=replay" in e)


def _check_rate_limits(errors: list[str]) -> None:
    hits = [e for e in errors if e and _RATE_LIMITED.search(e)]
    if hits:
        raise RateLimited(hits[0][:300], daily=any(_DAILY.search(h) for h in hits))


async def _one(sentinel, item) -> dict:
    """Run one eval question through Sentinel and both single-model baselines."""
    catcher = _Warnings()
    logging.getLogger("sentinel").addHandler(catcher)
    try:
        started = time.perf_counter()
        r = await sentinel.handle(item.question, item.as_of)
        wall_s = time.perf_counter() - started
    finally:
        logging.getLogger("sentinel").removeHandler(catcher)

    errors = [c.error for c in r.candidates] + catcher.messages
    if r.audit and r.audit.repair:
        errors.append(r.audit.repair.error)
    _check_rate_limits(errors)
    misses = _replay_misses(errors)

    calls = [c for c in (_call(c.model, c.usage) for c in r.candidates) if c]
    if r.audit and r.audit.repair and r.audit.repair.usage:
        calls.append(ModelCall(_bare(r.audit.repair.model), r.audit.repair.usage.input_tokens,
                               r.audit.repair.usage.output_tokens))
    d = r.audit.decision if r.audit else None
    results = [QuestionResult(item.id, "sentinel", r.route.action, r.reply, round(wall_s, 3),
                              d.action.value if d else None, tuple(calls))]

    # single-model baselines
    candidates, retrieve_s = r.candidates, r.timings_ms.get("retrieve", 0) / 1000
    if r.route.action is not Action.ANSWER:  # the router stopped it: ask the models anyway
        masked = mask_pii(item.question).text
        t0 = time.perf_counter()
        hits = await sentinel.retriever.search(masked, sentinel.institution_id, item.as_of, sentinel.top_n_sources)
        retrieve_s = time.perf_counter() - t0
        sources = number_sources([h.chunk for h in hits])
        route = decide(Intent.GENERAL_INFO, masked, Method.DEFAULT, 0.0, "baseline: no router")
        request = build_request(masked, route, sources, sentinel.bank_name, item.as_of)
        candidates = await generate_candidates(sentinel.answering_clients, request, sources,
                                               sentinel.model_timeout_s)
        _check_rate_limits([c.error for c in candidates])
        misses += _replay_misses([c.error for c in candidates])
    for c in candidates:
        lat = (c.recorded_latency_ms if c.cached and c.recorded_latency_ms else c.latency_ms) / 1000
        call = _call(c.model, c.usage)
        results.append(QuestionResult(item.id, f"single:{_bare(c.model)}", Action.ANSWER,
                                      c.answer.answer if c.ok else None, round(retrieve_s + lat, 3),
                                      None, (call,) if call else ()))
    return {
        "item_id": item.id, "split": item.split, "category": item.category.value,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "route": {"action": r.route.action.value, "intent": r.route.intent.value, "method": r.route.method.value},
        "decision": {"action": d.action.value, "review": d.review.value, "model": d.model,
                     "reasons": d.reasons, "fixes": d.fixes_applied} if d else None,
        "candidates": [{"model": c.model, "status": c.status.value, "cached": c.cached} for c in candidates],
        "results": [_result_json(x) for x in results],
        **({"replay_misses": misses} if misses else {}),
    }


def _result_json(r: QuestionResult) -> dict:
    out = asdict(r)
    out["action"] = r.action.value
    return out


def _result_from(d: dict) -> QuestionResult:
    return QuestionResult(d["item_id"], d["system"], Action(d["action"]), d["answer"], d["latency_s"],
                          d["decision"], tuple(ModelCall(**c) for c in d["calls"]))


def load_runs() -> dict[str, dict]:
    if not RUNS.exists():
        return {}
    runs = {}
    for line in RUNS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            runs[row["item_id"]] = row  # a later line for the same item wins
    return runs


def report(items_by_id: dict, runs: dict[str, dict], split: str) -> str:
    results = [_result_from(x) for row in runs.values() if row["split"] == split for x in row["results"]]
    if not results:
        return "no results yet"
    rows = compare_systems(results, items_by_id, split=split)
    order = {"sentinel": 0}
    rows.sort(key=lambda r: (order.get(r.system, 1), r.system))
    decisions: dict[str, int] = {}
    for row in runs.values():
        if row["split"] == split:
            key = row["decision"]["action"] if row["decision"] else f"route:{row['route']['action']}"
            decisions[key] = decisions.get(key, 0) + 1
    done = sum(1 for r in runs.values() if r["split"] == split)
    total = sum(1 for i in items_by_id.values() if i.split == split)
    lines = [f"## End-to-end evaluation: {split.upper()} split ({done}/{total} questions)", "",
             to_markdown(rows), "",
             "Sentinel decisions: " + ", ".join(f"{k} {v}" for k, v in sorted(decisions.items())), "",
             "Single-model baselines: same model, same retrieval and masked prompt, no router and no audit.",
             "Latency for single models = retrieval + that model's answer time. Costs are list prices "
             "(free tier used); router-fallback calls are not included."]
    return "\n".join(lines)


def _summary_json(items_by_id: dict, runs: dict[str, dict], split: str) -> dict | None:
    results = [_result_from(x) for row in runs.values() if row["split"] == split for x in row["results"]]
    if not results:
        return None
    rows = compare_systems(results, items_by_id, split=split)

    def rate(r):
        lo, hi = r.interval() or (None, None)
        return {"k": r.hits, "n": r.total, "value": r.value, "lo": lo, "hi": hi}

    return {"split": split, "questions": rows[0].questions, "systems": [
        {"name": r.system, "correct": rate(r.correct), "unsafe": rate(r.unsafe),
         "false_block": rate(r.false_block), "routing": rate(r.routing), "p50_s": r.p50_s, "p95_s": r.p95_s,
         "cost_usd": None if r.cost_usd is None else float(r.cost_usd)} for r in rows]}


async def main(args) -> None:
    global OUT, RUNS
    recorded = set(load_runs())  # the questions the real run finished
    if args.replay_to:  # offline re-run with today's code; never calls a model
        OUT = OUT / args.replay_to
        RUNS = OUT / "runs.jsonl"
    settings = Settings(llm_cache_mode="replay" if args.replay_to else "record")
    kb = load_institution(DATA / "institutions" / "lumora_bank")
    eval_set = load_eval_set(DATA, kb, [*kb.policies, *load_regulations(DATA / "regulations")])
    items_by_id = {i.id: i for i in eval_set.items}
    OUT.mkdir(parents=True, exist_ok=True)
    runs = load_runs()

    if not args.report_only:
        todo = [i for i in eval_set.split(args.split) if i.id not in runs
                and (not args.replay_to or i.id in recorded)]  # replay only what was recorded
        if args.limit:
            todo = todo[:args.limit]
        print(f"{len(runs)} questions already done; {len(todo)} to run ({args.split} split)", flush=True)
        async with open_sentinel(settings, audit=True, log=False) as sentinel:
            for n, item in enumerate(todo, start=1):
                for attempt in range(args.max_retries + 1):
                    try:
                        row = await _one(sentinel, item)
                        break
                    except RateLimited as exc:
                        if exc.daily:
                            print(f"daily free-tier limit reached ({exc}); resume tomorrow", flush=True)
                            return _write_reports(items_by_id, load_runs(), args.split)
                        wait = min(20 * (attempt + 1), 65)
                        print(f"  {item.id}: rate-limited, waiting {wait}s (cached calls are kept)", flush=True)
                        await asyncio.sleep(wait)
                else:
                    print(f"  {item.id}: still rate-limited after {args.max_retries} retries; skipped", flush=True)
                    continue
                with RUNS.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                dec = row["decision"]["action"] if row["decision"] else "route:" + row["route"]["action"]
                print(f"[{n}/{len(todo)}] {item.id:22} {dec:15} "
                      f"{row['results'][0]['latency_s']:.1f}s", flush=True)
                await asyncio.sleep(args.pause)
    _write_reports(items_by_id, load_runs(), args.split)


def _write_reports(items_by_id: dict, runs: dict, split: str) -> None:
    md = report(items_by_id, runs, split)
    missed = sum(1 for r in runs.values() if r["split"] == split and r.get("replay_misses"))
    if missed:
        md += f"\n\nReplay: {missed} questions had a call with no recorded answer (treated as a failed call)."
    if OUT.name != "eval":
        md += ("\n\nOffline replay of recorded answers with today's checkers: latency is replay time, not real; "
               "NOT held-out (after fixes for failure patterns seen on the test run).")
    (OUT / f"report_{split}.md").write_text(md + "\n", encoding="utf-8")
    summary = _summary_json(items_by_id, runs, split)
    if summary:
        (OUT / f"summary_{split}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n" + md)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", choices=["test", "dev"], default="test")
    p.add_argument("--limit", type=int, default=0, help="run at most N new questions")
    p.add_argument("--pause", type=float, default=2.0, help="seconds between questions (free-tier pacing)")
    p.add_argument("--max-retries", type=int, default=6)
    p.add_argument("--report-only", action="store_true")
    p.add_argument("--replay-to", metavar="NAME", default="",
                   help="offline re-run from the cache into results/eval/NAME (labelled: after fixes, not held-out)")
    logging.basicConfig(level=logging.ERROR)
    run(main(p.parse_args()))
