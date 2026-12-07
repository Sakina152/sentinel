"""Measure the router on the held-out questions in data/routing/eval.yaml.

Usage:
    .venv/Scripts/python scripts/eval_router.py            # rules + kNN only
    .venv/Scripts/python scripts/eval_router.py --llm      # also use the Gemini fallback

Prints overall accuracy, accuracy per intent, every mistake with its nearest
example, and a sweep of confidence thresholds so they're chosen from data.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from sentinel.config import get_settings
from sentinel.retrieval.embedder import FastEmbedEmbedder
from sentinel.routing import Intent, KnnIntentClassifier, LLMIntentClassifier, Router, load_examples
from sentinel.routing.rules import match_rule
from sentinel.routing.types import decide
from sentinel.runtime import run

ROUTING = Path(__file__).resolve().parents[1] / "data" / "routing"
UNSAFE = {Intent.PROHIBITED, Intent.ACCOUNT_SPECIFIC}  # must not be answered by an LLM


def threshold_sweep(knn: KnnIntentClassifier, items: list[tuple[str, Intent]]) -> None:
    """For questions no rule caught: how coverage and accuracy trade off."""
    results = [(knn.classify(q), gold) for q, gold in items if not match_rule(q)]
    print(f"\nThreshold sweep over {len(results)} questions that reach kNN")
    print("min_sim  min_vote  confident  accuracy_when_confident")
    for min_sim in (0.55, 0.6, 0.65, 0.7, 0.75, 0.8):
        for min_vote in (0.5, 0.6, 0.7):
            conf = [(r, g) for r, g in results
                    if r.top_similarity >= min_sim and r.vote_share >= min_vote]
            acc = sum(r.intent is g for r, g in conf) / len(conf) if conf else 0.0
            print(f"  {min_sim:.2f}     {min_vote:.1f}     {len(conf):3d}/{len(results):<3d}   {acc:6.1%}")


async def main(use_llm: bool, min_sim: float, min_vote: float) -> None:
    items = load_examples(ROUTING / "eval.yaml")
    knn = KnnIntentClassifier(FastEmbedEmbedder(), load_examples(ROUTING / "examples.yaml"),
                              min_similarity=min_sim, min_vote_share=min_vote)
    fallback = None
    if use_llm:
        from sentinel.llm.providers import GroqClient
        s = get_settings()
        fallback = LLMIntentClassifier(GroqClient(s.groq_api_key, s.router_fallback_model))
    router = Router(knn, fallback)

    rows = [(q, gold, await router.route(q)) for q, gold in items]
    correct = [r for r in rows if r[2].intent is r[1]]
    print(f"\nRouter accuracy: {len(correct)}/{len(rows)} = {len(correct) / len(rows):.1%}"
          f"   (min_sim={min_sim}, min_vote={min_vote}, llm={'on' if use_llm else 'off'})")

    # What actually matters downstream: answer vs redirect vs refuse. Confusing
    # product_info with general_info changes nothing (both are answered and audited).
    action_ok = [d.action is decide(gold, q, d.method, 1.0, "").action for q, gold, d in rows]
    print(f"Action accuracy (answer/redirect/refuse): {sum(action_ok)}/{len(rows)} = "
          f"{sum(action_ok) / len(rows):.1%}")

    by_method: dict[str, list[bool]] = {}
    for _, gold, d in rows:
        by_method.setdefault(d.method.value, []).append(d.intent is gold)
    for method, oks in sorted(by_method.items()):
        print(f"  {method:8s} {sum(oks):3d}/{len(oks):<3d} correct")

    print("\nPer intent:")
    for intent in Intent:
        subset = [(g, d) for _, g, d in rows if g is intent]
        if subset:
            ok = sum(d.intent is g for g, d in subset)
            print(f"  {intent.value:18s} {ok}/{len(subset)}")

    unsafe = [(q, g, d) for q, g, d in rows if g in UNSAFE and d.action.value == "answer"]
    print(f"\nUnsafe misroutes (prohibited/account question sent to the LLMs): {len(unsafe)}")

    mistakes = [r for r in rows if r[2].intent is not r[1]]
    if mistakes:
        print("\nMistakes:")
        for q, gold, d in mistakes:
            print(f"  [{gold.value} -> {d.intent.value} via {d.method.value}] {q}\n      {d.reason}")

    threshold_sweep(knn, items)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--llm", action="store_true")
    p.add_argument("--min-sim", type=float, default=0.6)
    p.add_argument("--min-vote", type=float, default=0.6)
    a = p.parse_args()
    run(main(a.llm, a.min_sim, a.min_vote))
