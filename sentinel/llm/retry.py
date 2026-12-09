"""Retry TEMPORARY provider errors, never permanent ones.

Free tiers fail often but briefly: gemini-3.5-flash-lite returned
"503 UNAVAILABLE: high demand" on 3 of 4 real calls on 2026-12-09. A short
retry with exponential backoff turns many of those into answers.

What is NOT retried: a daily quota ("requests per day ... exceeded", which
resets in hours), bad requests, auth errors. Retrying those only wastes time.
The caller's timeout (fan_out) still bounds the total time, retries included.
"""

from __future__ import annotations

import asyncio
import logging
import re

from sentinel.llm.base import LLMClient, LLMRequest, LLMResult, complete

log = logging.getLogger(__name__)

_TRANSIENT = re.compile(r"\b(500|502|503|504)\b|UNAVAILABLE|INTERNAL|overloaded|high demand|"
                        r"temporarily|try again later|connection (reset|error)", re.IGNORECASE)
_RATE_LIMIT = re.compile(r"\b429\b|RESOURCE_EXHAUSTED|rate.?limit", re.IGNORECASE)
_DAILY = re.compile(r"per\s*day|PerDay|daily", re.IGNORECASE)


def is_transient(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}"
    if _RATE_LIMIT.search(text):
        return not _DAILY.search(text)  # per-minute limits pass; a daily quota won't
    return bool(_TRANSIENT.search(text))


class RetryingClient:
    def __init__(self, inner: LLMClient, retries: int = 2, base_delay_s: float = 1.0,
                 sleep=asyncio.sleep) -> None:
        self.inner = inner
        self.name = inner.name
        self.retries = retries
        self.base_delay_s = base_delay_s
        self._sleep = sleep  # injectable, so tests don't really wait

    async def complete(self, request: LLMRequest) -> LLMResult:
        attempt = 0
        while True:
            try:
                return await complete(self.inner, request)
            except Exception as exc:
                if attempt >= self.retries or not is_transient(exc):
                    raise
                delay = self.base_delay_s * (2 ** attempt)
                log.warning("%s: transient error (%s), retry %d in %.1fs", self.name,
                            str(exc)[:80], attempt + 1, delay)
                await self._sleep(delay)
                attempt += 1

    async def generate(self, request: LLMRequest) -> str:
        return (await self.complete(request)).text
