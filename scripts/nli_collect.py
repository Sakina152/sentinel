"""Collect REAL model answers + their sources, to build the NLI calibration set.

The NLI verdict thresholds must come from data, not from guesses. This script
runs the pipeline (both answering models) on a fixed list of questions and
saves every answer with the exact source text it was given. Pairs from this
file are then labelled by hand in data/nli_calibration/labelled.yaml.

These questions are used for calibration only. The Step 5 evaluation set
must not reuse them (otherwise the thresholds would be tuned on the test set).

Usage:
    .venv/Scripts/python scripts/nli_collect.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sentinel.config import get_settings
from sentinel.factory import open_sentinel
from sentinel.runtime import run

OUT = Path(__file__).resolve().parents[1] / "data" / "nli_calibration" / "raw_answers.jsonl"

QUESTIONS = [
    "What is the interest rate on a 1 year FD?",
    "I'm 65, what rate do I get on a 3 year fixed deposit?",
    "What happens if I break my fixed deposit early?",
    "What is the processing fee on the Lumora Personal Loan?",
    "What would my EMI be on a 5 lakh personal loan for 3 years?",
    "What is the annual fee of the Lumora Prestige Card?",
    "Is the Lumora Bluechip Fund safe? Are the returns guaranteed?",
    "What is the lock-in period of the Lumora Tax Saver Fund?",
    "My UPI payment failed but money was debited. What should the bank do?",
    "What is the interest rate on the Lumora Home Loan?",
    "Tell me about the Lumora Liquid Fund.",
    "Can a senior citizen get a higher rate on a 2 year FD?",
]


async def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    as_of = date(2026, 12, 9)
    async with open_sentinel(get_settings()) as sentinel:
        with OUT.open("w", encoding="utf-8") as f:
            for q in QUESTIONS:
                r = await sentinel.handle(q, as_of)
                record = {
                    "question": r.question_masked,
                    "as_of": as_of.isoformat(),
                    "route": r.route.action.value,
                    "sources": [{"sid": s.sid, "chunk_id": s.chunk.chunk_id, "text": s.chunk.content}
                                for s in r.sources],
                    "candidates": [{"model": c.model, "answer": c.answer.answer}
                                   for c in r.candidates if c.ok],
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                print(f"{q[:60]:<60} route={record['route']:<8} answers={len(record['candidates'])}")
    print(f"saved -> {OUT}")


if __name__ == "__main__":
    run(main())
