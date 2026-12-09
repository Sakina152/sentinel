"""Catch-rate numbers: run the audit (numeric + compliance, optionally the local NLI
grounding model) on the eval reference answers and their planted-error copies. No API calls.

    .venv/Scripts/python scripts/eval_data_check.py                 # dev + test + all
    .venv/Scripts/python scripts/eval_data_check.py --misses        # list missed errors
    .venv/Scripts/python scripts/eval_data_check.py --false-positives
    .venv/Scripts/python scripts/eval_data_check.py --nli           # + NLI grounding (models/nli)

Report numbers from the TEST split (dev is for tuning).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from sentinel.eval import load_eval_set
from sentinel.eval.audit_check import DETERMINISTIC_LAYERS, keep_layers, run_checks
from sentinel.eval.metrics import catch_report
from sentinel.eval.planted import DEFAULT_SEED, generate
from sentinel.kb import load_institution, load_regulations
from sentinel.retrieval.chunks import build_corpus

DATA = Path(__file__).resolve().parents[1] / "data"
NLI_KINDS = ("swapped_product", "wrong_policy")


def _nli_table(checks) -> None:
    """One row per layer combination; NLI 'contradicted' and 'not mentioned' kept apart."""
    det = set(DETERMINISTIC_LAYERS)
    rows = [
        ("numeric + compliance", keep_layers(checks, det)),
        ("NLI contradicted only", keep_layers(checks, {"nli"})),
        ("NLI contradicted or not-mentioned", keep_layers(checks, {"nli", "nli_unsupported"})),
        ("NLI contradicted, sentences without amounts", keep_layers(checks, {"nli_no_numbers"})),
        ("numeric + compliance + NLI contradicted", keep_layers(checks, det | {"nli"})),
        ("numeric + compliance + NLI any", keep_layers(checks, det | {"nli", "nli_unsupported"})),
        ("numeric + compliance + NLI contradicted without amounts", keep_layers(checks, det | {"nli_no_numbers"})),
    ]
    for split in ("test", "dev"):
        print(f"== {split}: layers compared (NLI sources = the documents the item's facts cite) ==")
        for name, cs in rows:
            rep = catch_report(cs, split=split)
            kinds = "  ".join(f"{k} {rep.by_kind[k]}" for k in NLI_KINDS if k in rep.by_kind)
            print(f"  {name}")
            print(f"    catch {rep.catch_rate} | false positives {rep.false_positive_rate}")
            print(f"    NLI-type kinds: {kinds}")
        print()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--misses", action="store_true", help="list planted errors the audit missed")
    ap.add_argument("--false-positives", action="store_true", help="list correct answers that were flagged")
    ap.add_argument("--nli", action="store_true",
                    help="also run the NLI grounding checker (sources = the documents each item's facts cite)")
    args = ap.parse_args()

    kb = load_institution(DATA / "institutions" / "lumora_bank")
    regulations = load_regulations(DATA / "regulations")
    eval_set = load_eval_set(DATA, kb, [*kb.policies, *regulations])
    planted = generate(eval_set.items, kb, seed=args.seed)
    grounding, corpus = None, []
    if args.nli:
        from sentinel.audit.grounding import GroundingChecker
        from sentinel.audit.nli import OnnxNLIModel
        grounding, corpus = GroundingChecker(OnnxNLIModel()), build_corpus(kb, regulations)
    checks, outcomes = run_checks(eval_set.items, planted, kb, grounding, corpus)

    if args.nli:
        _nli_table(checks)
    print("Deterministic audit (numeric + compliance) on hand-written reference answers")
    if not args.nli:
        print("NLI / consistency layers are NOT run here: NLI-type errors are caught only incidentally.")
    print()
    det_checks = keep_layers(checks, set(DETERMINISTIC_LAYERS))
    for split in ("test", "dev", None):
        rep = catch_report(det_checks, split=split)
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
        print("== planted errors NOT flagged (any layer that ran) ==")
        for p in planted:
            if not outcomes[p.id].flagged_by:
                print(f"[{p.split}] {p.id}: {p.detail}")
        print()
    if args.false_positives:
        print("== correct reference answers that were flagged (any layer that ran) ==")
        for c in checks:
            if not c.has_error and c.flagged:
                print(f"[{c.split}] {c.id}: {outcomes[c.id].summary()}")


if __name__ == "__main__":
    main()
