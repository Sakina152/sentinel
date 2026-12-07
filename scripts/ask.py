"""Run one question through the pipeline so far and show every stage.

Usage:
    .venv/Scripts/python scripts/ask.py "I'm 62, what rate do I get on a 2 year FD?"
    .venv/Scripts/python scripts/ask.py "2 year FD rate" --as-of 2026-06-01
"""

from __future__ import annotations

import argparse
import textwrap
from datetime import date

from sentinel.config import get_settings
from sentinel.factory import open_sentinel
from sentinel.runtime import run


async def main(question: str, as_of: date) -> None:
    async with open_sentinel(get_settings()) as sentinel:
        r = await sentinel.handle(question, as_of)

    print(f"\nMasked question : {r.question_masked}")
    print(f"PII found       : {r.pii_found or 'none'}")
    d = r.route
    print(f"Route           : {d.action.value} | intent {d.intent.value} | risk {d.risk.value} "
          f"| via {d.method.value}" + (" | needs adviser referral" if d.requires_referral else ""))
    print(f"                  {d.reason}")
    if r.canned_reply:
        print(f"\nReply (no LLM)  : {r.canned_reply}")
    else:
        print(f"\nSources (as of {r.as_of}):")
        for s in r.sources:
            print(f"  [{s.sid}] {s.chunk.doc_id} :: {s.chunk.section or s.chunk.title}")
        for c in r.candidates:
            print(f"\n=== {c.model}  [{c.status.value}, {c.latency_ms / 1000:.1f}s]")
            if not c.ok:
                print(f"  {c.error}")
                continue
            print(textwrap.fill(c.answer.answer, 100, initial_indent="  ", subsequent_indent="  "))
            print("  Claims:")
            for i, cl in enumerate(c.answer.claims, start=1):
                print(f"   {i}. {cl.text}  {cl.sources}")
            if c.issues:
                print(f"  Issues for the auditor: {c.issues}")
    print(f"\nTimings (ms): {r.timings_ms}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    a = p.parse_args()
    run(main(a.question, a.as_of))
