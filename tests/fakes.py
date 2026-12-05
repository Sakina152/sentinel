"""Fake LLM clients for tests: no network, fully predictable."""

from __future__ import annotations

import asyncio

from sentinel.llm.base import LLMRequest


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
