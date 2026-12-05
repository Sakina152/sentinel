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
