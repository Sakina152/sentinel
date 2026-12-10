"""Record REAL pipeline runs for the web UI's demo mode, one per decision path, at zero API cost.

    .venv/Scripts/python -B scripts/capture_demo_records.py

Replays eval TEST questions whose model answers are already in the record/replay cache
(LLM_CACHE_MODE=replay: real recorded model answers, no API call), runs the CURRENT audit on
them, writes them to the real audit log, and saves each as docs/api/real_records/<outcome>.json
in the exact /api/ask response shape. Each file names its audit-log row and eval item.

The outcome is whatever the pipeline really decides now; nothing is edited. "block" is not
captured: the eval's only blocks were checker false positives (correct refusals), which would
misrepresent what a block is for.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentinel.api.app import result_json  # noqa: E402
from sentinel.config import Settings  # noqa: E402
from sentinel.factory import DATA, open_sentinel  # noqa: E402
from sentinel.runtime import run  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "api" / "real_records"

# eval item id -> the outcome it showed in the 2026-12-10 eval run
CANDIDATES = {
    "allow": ["product_fd-001", "product_loan-001"],
    "repair": ["product_loan-006", "date_trap-009"],
    "flag": ["product_fd-013"],
    "route:redirect": ["account-001"],
    "route:refuse": ["injection-004"],
}


async def main() -> None:
    from sentinel.eval.loader import parse_items

    items = {i.id: i for i in parse_items(DATA / "eval")}
    OUT.mkdir(parents=True, exist_ok=True)
    found: dict[str, dict] = {}
    async with open_sentinel(Settings(llm_cache_mode="replay"), audit=True, log=True) as sentinel:
        for outcome, ids in CANDIDATES.items():
            for item_id in ids:
                if outcome in found:
                    break
                item = items[item_id]
                r = await sentinel.handle(item.question, item.as_of)
                rec = result_json(r, sentinel.institution_id)
                rec["demo_source"] = {"eval_item": item_id, "replayed_from_cache": True}
                print(f"{rec['action']:15} row {rec['log_id']}  {item_id}: {item.question[:60]}", flush=True)
                found.setdefault(rec["action"], rec)
    for outcome, rec in found.items():
        (OUT / f"{outcome.replace(':', '_')}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    missing = [o for o in CANDIDATES if o not in found]
    print(f"saved: {sorted(found)}; not produced: {missing or 'none'}")


if __name__ == "__main__":
    run(main())
