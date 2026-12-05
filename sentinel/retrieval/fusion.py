"""Reciprocal Rank Fusion (RRF): merge ranked lists from different searches.

Vector search scores (cosine distance) and keyword scores (ts_rank) are on
completely different scales, so they can't simply be added. RRF ignores the
raw scores and uses only each item's rank position:

    score(item) = sum over lists of  1 / (k + rank)

An item ranked well by BOTH searches wins. k=60 is the value from the
original RRF paper (Cormack et al., 2009). It stops a single #1 position
from dominating.
"""

from __future__ import annotations

from typing import Hashable, Sequence, TypeVar

K = TypeVar("K", bound=Hashable)


def rrf_fuse(ranked_lists: Sequence[Sequence[K]], k: int = 60) -> list[tuple[K, float]]:
    """Return (item, score) pairs sorted best-first. Ranks start at 1."""
    if k <= 0:
        raise ValueError("k must be positive")
    scores: dict[K, float] = {}
    for ranked in ranked_lists:
        for rank, item in enumerate(ranked, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    # Ties broken by item id so results are deterministic.
    return sorted(scores.items(), key=lambda kv: (-kv[1], str(kv[0])))
