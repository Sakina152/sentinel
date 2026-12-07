"""Nearest-neighbour intent classifier over labelled example questions.

Each example question is embedded once at startup. An incoming question is
embedded and compared (cosine similarity) with every example; the k most
similar examples vote for their intent, weighted by similarity.

Two confidence signals decide whether to trust the vote:
  - top_similarity: how close the single nearest example is. Low = the
    question looks like nothing we've seen.
  - vote_share: the winning intent's share of the total vote. Low = the
    neighbours disagree.
Below either threshold the result is "uncertain" and the router falls back.

Why kNN instead of training a classifier: adding a new behaviour means adding
example sentences to a YAML file, with no retraining. And every decision can be
explained by showing the neighbours that caused it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

from sentinel.retrieval.embedder import Embedder
from sentinel.routing.types import Intent


@dataclass(frozen=True)
class KnnResult:
    intent: Intent
    vote_share: float
    top_similarity: float
    neighbours: list[tuple[str, Intent, float]]  # (example, intent, similarity)
    uncertain: bool


def load_examples(path: Path) -> list[tuple[str, Intent]]:
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    unknown = set(raw) - {i.value for i in Intent}
    if unknown:
        raise ValueError(f"{path}: unknown intents {sorted(unknown)}")
    return [(q, Intent(intent)) for intent, qs in raw.items() for q in qs]


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


class KnnIntentClassifier:
    def __init__(self, embedder: Embedder, examples: list[tuple[str, Intent]], k: int = 5,
                 min_similarity: float = 0.6, min_vote_share: float = 0.6) -> None:
        if len(examples) < k:
            raise ValueError("need at least k examples")
        self._embedder = embedder
        self._texts = [t for t, _ in examples]
        self._intents = [i for _, i in examples]
        # Question-to-question similarity is symmetric, so examples and incoming
        # questions are embedded the same way (as passages, no query prefix).
        self._matrix = _normalise(np.asarray(embedder.embed_documents(self._texts), dtype=np.float32))
        self.k = k
        self.min_similarity = min_similarity
        self.min_vote_share = min_vote_share

    def classify(self, question: str) -> KnnResult:
        q = _normalise(np.asarray(self._embedder.embed_documents([question])[0], dtype=np.float32))
        sims = self._matrix @ q
        top = np.argsort(-sims)[: self.k]

        votes: dict[Intent, float] = {}
        for i in top:
            votes[self._intents[i]] = votes.get(self._intents[i], 0.0) + max(float(sims[i]), 0.0)
        total = sum(votes.values()) or 1.0
        best = max(votes, key=votes.get)
        share = votes[best] / total
        top_sim = float(sims[top[0]])

        return KnnResult(
            intent=best,
            vote_share=share,
            top_similarity=top_sim,
            neighbours=[(self._texts[i], self._intents[i], float(sims[i])) for i in top],
            uncertain=top_sim < self.min_similarity or share < self.min_vote_share,
        )
