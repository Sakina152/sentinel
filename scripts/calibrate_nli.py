"""Choose the grounding thresholds FROM DATA and report how well they work.

Data: data/nli_calibration/labelled.yaml (sentences with hand labels) +
raw_answers.jsonl (the exact sources each answer was written from).

1. NLI scores are computed once per premise setting (windows on/off).
2. Every combination of (relevance ratio, support threshold, contradict threshold)
   is applied to the cached scores.
3. Honest number: 2-fold cross-validation. Pick the best setting on one half,
   measure it on the OTHER half, and swap. The final setting is then picked on all data.
   Objective: macro-F1 over supported / contradicted / not_mentioned; ties go to
   the setting that lets fewer contradicted sentences through as "supported"
   (the most dangerous mistake).

Usage:
    .venv/Scripts/python scripts/calibrate_nli.py [--model model_int8.onnx]
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sentinel.audit.grounding import GroundingChecker, GroundingConfig, GroundVerdict, decide  # noqa: E402
from sentinel.audit.nli import DEFAULT_MODEL_DIR, OnnxNLIModel  # noqa: E402
from sentinel.generation.prompt import Source  # noqa: E402
from sentinel.kb import load_institution, load_regulations  # noqa: E402
from sentinel.retrieval import build_corpus  # noqa: E402

CAL = ROOT / "data" / "nli_calibration"
CLASSES = ["supported", "contradicted", "not_mentioned"]
GRID_SUPPORT = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
GRID_CONTRA = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
GRID_RELEVANCE = [0.0, 0.5, 0.7, 0.8, 0.9]
GRID_MAX_SOURCES = [1, 2, 3, 6]


def load_cases():
    data = load_institution(ROOT / "data" / "institutions" / "lumora_bank")
    corpus = {c.chunk_id: c for c in build_corpus(data, load_regulations(ROOT / "data" / "regulations"))}
    raw = [json.loads(line) for line in (CAL / "raw_answers.jsonl").read_text(encoding="utf-8").splitlines()]
    items = yaml.safe_load((CAL / "labelled.yaml").read_text(encoding="utf-8"))["items"]
    sources_by_q = {}
    for qi, r in enumerate(raw):
        srcs = []
        for s in r["sources"]:
            chunk = corpus[s["chunk_id"]]
            if chunk.content != s["text"]:
                raise SystemExit(f"KB text changed for {s['chunk_id']}: re-collect raw_answers.jsonl")
            srcs.append(Source(s["sid"], chunk))
        sources_by_q[qi] = srcs
    return items, sources_by_q


def macro_f1(gold: list[str], pred: list[str]) -> float:
    f1s = []
    for c in CLASSES:
        tp = sum(g == c and p == c for g, p in zip(gold, pred))
        fp = sum(g != c and p == c for g, p in zip(gold, pred))
        fn = sum(g == c and p != c for g, p in zip(gold, pred))
        f1s.append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    return sum(f1s) / len(f1s)


def predict(cached, idx, cfg):
    return [decide(0, "", cached[i], cfg).verdict.value for i in idx]


def objective(cached, gold, idx, cfg):
    pred = predict(cached, idx, cfg)
    g = [gold[i] for i in idx]
    dangerous = sum(gi == "contradicted" and p == "supported" for gi, p in zip(g, pred))
    return macro_f1(g, pred), -dangerous


def best_config(cached, gold, idx, windows):
    configs = [GroundingConfig(s, c, r, m, windows) for s, c, r, m in
               itertools.product(GRID_SUPPORT, GRID_CONTRA, GRID_RELEVANCE, GRID_MAX_SOURCES)]
    return max(configs, key=lambda cfg: objective(cached, gold, idx, cfg))


def confusion(gold, pred):
    counts = Counter(zip(gold, pred))
    print(f"    {'gold \\ predicted':<16}" + "".join(f"{c:>15}" for c in CLASSES))
    for g in CLASSES:
        print(f"    {g:<16}" + "".join(f"{counts[(g, p)]:>15}" for p in CLASSES))


def main(model_file: str) -> None:
    items, sources_by_q = load_cases()
    model = OnnxNLIModel(DEFAULT_MODEL_DIR, model_file)

    skip_items = [it for it in items if it["label"] == "skip"]
    checker = GroundingChecker(model)
    skip_ok = sum(checker.score([it["sentence"]], sources_by_q[it["q"]])[0] is None for it in skip_items)
    graded = [it for it in items if it["label"] != "skip"]
    wrongly_skipped = [it["sentence"] for it in graded
                       if checker.score([it["sentence"]], sources_by_q[it["q"]])[0] is None]
    print(f"{len(items)} labelled sentences: {dict(Counter(it['label'] for it in items))}")
    print(f"boilerplate skip: {skip_ok}/{len(skip_items)} skip sentences skipped; "
          f"{len(wrongly_skipped)} real sentences wrongly skipped {wrongly_skipped}")
    gold = [it["label"] for it in graded]
    all_idx = list(range(len(graded)))
    folds = [all_idx[0::2], all_idx[1::2]]

    for windows in (False, True):
        checker = GroundingChecker(model, GroundingConfig(use_windows=windows))
        # Score EVERY source once; decide() then applies each relevance setting.
        cached = [checker.score([it["sentence"]], sources_by_q[it["q"]], all_sources=True)[0]
                  for it in graded]
        held_out = []
        for a, b in ((0, 1), (1, 0)):
            cfg = best_config(cached, gold, folds[a], windows)
            held_out.append(objective(cached, gold, folds[b], cfg)[0])
        final = best_config(cached, gold, all_idx, windows)
        pred = predict(cached, all_idx, final)
        acc = sum(g == p for g, p in zip(gold, pred)) / len(gold)
        # Latency in the REAL mode: only the relevant sources are scored.
        real = GroundingChecker(model, final)
        t0 = time.perf_counter()
        n_pairs = sum(len(real.score([it["sentence"]], sources_by_q[it["q"]])[0].premises) for it in graded)
        secs = time.perf_counter() - t0
        print(f"\n=== windows={windows}: real mode {n_pairs} NLI pairs for {len(graded)} sentences, "
              f"{secs:.1f}s ({1000 * secs / len(graded):.0f} ms per sentence, "
              f"{n_pairs / len(graded):.1f} pairs per sentence)")
        print(f"  held-out macro-F1 (2-fold CV): {held_out[0]:.3f} / {held_out[1]:.3f} "
              f"-> mean {sum(held_out) / 2:.3f}")
        print(f"  final config (all data): support>={final.support_threshold} "
              f"contradict>={final.contradict_threshold} relevance_ratio={final.relevance_ratio} max_sources={final.max_sources}")
        print(f"  on all data: macro-F1 {macro_f1(gold, pred):.3f}, accuracy {acc:.1%}")
        confusion(gold, pred)
        wrong = [(gold[i], pred[i], graded[i]["sentence"]) for i in all_idx if gold[i] != pred[i]]
        for g, p, s in wrong:
            print(f"    x gold={g:<13} pred={p:<13} {s[:110]}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="model_int8.onnx")
    main(p.parse_args().model)
