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
            if c.usage:
                print(f"  Tokens: in {c.usage.input_tokens}, out {c.usage.output_tokens} "
                      f"(reasoning {c.usage.reasoning_tokens})" + ("  [cached]" if c.cached else ""))
    if r.audit:
        _print_audit(r.audit)
    print(f"\nTimings (ms): {r.timings_ms}")
    print(f"Audit log row : {r.log_id}" if r.log_id else f"Audit log     : NOT WRITTEN ({r.log_error})")


def _print_audit(a) -> None:
    print("\n=== AUDIT")
    for audit in a.audits + ([a.repaired] if a.repaired else []):
        print(f"  {audit.model}")
        for k, sent in enumerate(audit.sentences):
            g = next((x for x in audit.grounding if x.index == k), None)
            nums = [f"{n.text}:{n.verdict.value}" for n in audit.numeric if n.sentence_index == k]
            print(f"    [{g.verdict.value if g else '-':<13}] {sent[:90]}" + (f"  nums {nums}" if nums else ""))
        for i in audit.issues:
            print(f"    ! {i.severity.value:<8} {i.layer.value:<10} {i.code}: {i.message}")
    c = a.consistency
    if c.compared:
        print(f"  Consistency: agree {c.agree}, conflict {c.conflict}, only one {c.only_one}")
    print("  Steps: " + " -> ".join(f"{t['step']} ({t['ms']:.0f} ms)" for t in a.trace))
    d = a.decision
    print(f"\nDECISION: {d.action.value.upper()}  (based on {d.model}, review: {d.review.value})")
    for reason in d.reasons:
        print(f"  - {reason}")
    if d.fixes_applied:
        print(f"  fixed by code: {d.fixes_applied}")
    print(textwrap.fill(d.text, 100, initial_indent="  > ", subsequent_indent="    "))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    a = p.parse_args()
    run(main(a.question, a.as_of))
