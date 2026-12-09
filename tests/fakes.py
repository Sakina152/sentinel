"""Fake LLM clients for tests: no network, fully predictable."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re

from sentinel.llm.base import LLMRequest


class HashEmbedder:
    """Deterministic bag-of-words embedder for tests (no model download).

    Texts that share words get similar vectors, which is enough to test the
    search plumbing without depending on a real model.
    """

    model_name = "test-hash-embedder"

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            vec[int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts):
        return [self._embed(t) for t in texts]

    def embed_query(self, text):
        return self._embed(text)


class FakeLLM:
    def __init__(self, name: str, reply: str = "ok", delay_s: float = 0.0,
                 error: Exception | None = None) -> None:
        self.name = name
        self._reply = reply
        self._delay_s = delay_s
        self._error = error
        self.calls: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> str:
        self.calls.append(request)
        await asyncio.sleep(self._delay_s)
        if self._error:
            raise self._error
        return self._reply


class FakeNLI:
    """Rule-based NLI model for tests.

    rules: [(premise_substring, hypothesis_substring, (entail, contra, neutral))].
    The first matching rule wins; otherwise the pair is neutral. Every pair the
    checker sends is recorded, so tests can check WHICH sources were scored.
    """

    def __init__(self, rules=(), max_tokens: int = 512) -> None:
        from sentinel.audit.nli import NLIScores

        self._scores = NLIScores
        self.rules = list(rules)
        self.max_tokens = max_tokens
        self.pairs: list[tuple[str, str]] = []

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def predict_batch(self, pairs):
        self.pairs.extend(pairs)
        out = []
        for premise, hypothesis in pairs:
            for p_sub, h_sub, (e, c, n) in self.rules:
                if p_sub in premise and h_sub in hypothesis:
                    out.append(self._scores(e, c, n))
                    break
            else:
                out.append(self._scores(0.05, 0.05, 0.9))
        return out
