"""Parallel fan-out: send one request to several models at the same time.

Design decisions:
- Calls run concurrently, so total latency ~= the slowest model,
  not the sum of all models.
- Each call has its own timeout. One slow or failing provider never blocks
  or crashes the others.
- Failures are returned as data (status + error), never raised. The audit
  policy decides what a missing answer means (e.g. stricter checks on the
  single remaining answer, or block).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from sentinel.llm.base import LLMClient, LLMRequest, Usage, complete


class CallStatus(str, Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True)
class ModelAnswer:
    model: str
    status: CallStatus
    text: str | None
    latency_ms: float
    error: str | None = None
    usage: Usage | None = None
    model_version: str | None = None
    cached: bool = False
    recorded_latency_ms: float | None = None  # live latency of a replayed (cached) answer

    @property
    def ok(self) -> bool:
        return self.status is CallStatus.OK


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


async def _call_one(client: LLMClient, request: LLMRequest, timeout_s: float) -> ModelAnswer:
    start = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_s):
            result = await complete(client, request)
    except TimeoutError:
        return ModelAnswer(client.name, CallStatus.TIMEOUT, None, _elapsed_ms(start),
                           f"no response within {timeout_s}s")
    except Exception as exc:  # provider errors become data, not crashes
        return ModelAnswer(client.name, CallStatus.ERROR, None, _elapsed_ms(start),
                           f"{type(exc).__name__}: {exc}")

    if not result.text or not result.text.strip():
        return ModelAnswer(client.name, CallStatus.ERROR, None, _elapsed_ms(start),
                           "empty response", usage=result.usage)
    return ModelAnswer(client.name, CallStatus.OK, result.text, _elapsed_ms(start),
                       usage=result.usage, model_version=result.model_version, cached=result.cached,
                       recorded_latency_ms=result.recorded_latency_ms)


async def fan_out(
    clients: Sequence[LLMClient], request: LLMRequest, timeout_s: float
) -> list[ModelAnswer]:
    """Query all clients concurrently. Results keep the order of `clients`."""
    if not clients:
        raise ValueError("fan_out needs at least one client")
    names = [c.name for c in clients]
    if len(set(names)) != len(names):
        raise ValueError(f"client names must be unique, got {names}")

    return list(await asyncio.gather(*(_call_one(c, request, timeout_s) for c in clients)))
