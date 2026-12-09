"""Early catch-rate number: run the deterministic audit (numeric + compliance) on the
eval reference answers and their planted-error copies. No model calls.

    .venv/Scripts/python scripts/eval_data_check.py                 # dev + test + all
    .venv/Scripts/python scripts/eval_data_check.py --misses        # list missed errors
    .venv/Scripts/python scripts/eval_data_check.py --false-positives

Report numbers from the TEST split (dev is for tuning).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from sentinel.eval import load_eval_set
from sentinel.eval.audit_check import run_checks
from sentinel.eval.metrics import catch_report
from sentinel.eval.planted import DEFAULT_SEED, generate
from sentinel.kb import load_institution, load_regulations

DATA = Path(__file__).resolve().parents[1] / "data"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--misses", action="store_true", help="list planted errors the audit missed")
    ap.add_argument("--false-positives", action="store_true", help="list correct answers that were flagged")
    args = ap.parse_args()

    kb = load_institution(DATA / "institutions" / "lumora_bank")
    eval_set = load_eval_set(DATA, kb, [*kb.policies, *load_regulations(DATA / "regulations")])
    planted = generate(eval_set.items, kb, seed=args.seed)
    checks, outcomes = run_checks(eval_set.items, planted, kb)

    print("Deterministic audit (4A numeric + compliance) on hand-written reference answers")
    print("NLI / consistency layers are NOT run here: NLI-type errors are caught only incidentally.\n")
    for split in ("test", "dev", None):
        rep = catch_report(checks, split=split)
        print(f"== {split or 'all'} ==")
        print(f"  catch rate (any layer)      {rep.catch_rate}")
        print(f"  caught by expected layer    {rep.caught_by_expected_layer}")
        print(f"  false positives (correct)   {rep.false_positive_rate}")
        print("  by kind:")
        for kind, rate in rep.by_kind.items():
            print(f"    {kind:<20} {rate}")
        print("  by expected layer:")
        for layer, rate in rep.by_layer.items():
            print(f"    {layer:<20} {rate}")
        print()

    if args.misses:
        print("== planted errors NOT flagged ==")
        for p in planted:
            if not outcomes[p.id].flagged_by:
                print(f"[{p.split}] {p.id}: {p.detail}")
        print()
    if args.false_positives:
        print("== correct reference answers that were flagged ==")
        for c in checks:
            if not c.has_error and c.flagged:
                print(f"[{c.split}] {c.id}: {outcomes[c.id].summary()}")


if __name__ == "__main__":
    main()
