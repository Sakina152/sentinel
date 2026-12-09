"""Generate the planted-error set from the eval reference answers and summarise it.

    .venv/Scripts/python scripts/eval_data_plant.py                 # summary + a few examples
    .venv/Scripts/python scripts/eval_data_plant.py --show 20       # more examples
    .venv/Scripts/python scripts/eval_data_plant.py --out planted.jsonl [--seed N]

The output is deterministic for a given seed, so it isn't stored in the repo:
regenerate it whenever needed.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from sentinel.eval import load_eval_set
from sentinel.eval.planted import DEFAULT_SEED, generate
from sentinel.kb import load_institution, load_regulations

DATA = Path(__file__).resolve().parents[1] / "data"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--out", type=Path, help="write all planted errors as JSON lines")
    ap.add_argument("--show", type=int, default=6, help="number of examples to print")
    args = ap.parse_args()

    kb = load_institution(DATA / "institutions" / "lumora_bank")
    eval_set = load_eval_set(DATA, kb, [*kb.policies, *load_regulations(DATA / "regulations")])
    planted = generate(eval_set.items, kb, seed=args.seed)

    refs = sum(1 for i in eval_set.items if i.reference_answer)
    print(f"{len(planted)} planted errors from {refs} reference answers (seed {args.seed})")
    print(f"split: {dict(Counter(p.split for p in planted))}")
    print(f"{'kind':<20} {'layer':<11} count")
    for kind, n in sorted(Counter(p.kind.value for p in planted).items()):
        layer = next(p.expected_layer for p in planted if p.kind.value == kind)
        print(f"{kind:<20} {layer:<11} {n}")

    for p in planted[: args.show]:
        print(f"\n[{p.id}] {p.detail}\n  Q: {p.question}\n  mutated: {p.mutated}")

    if args.out:
        with args.out.open("w", encoding="utf-8") as f:
            for p in planted:
                f.write(json.dumps({**asdict(p), "kind": p.kind.value}, ensure_ascii=False) + "\n")
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
