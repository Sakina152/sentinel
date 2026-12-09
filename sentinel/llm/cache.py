"""Record/replay cache for model calls (free-tier protection + repeatable evals).

Free tiers are small (gemini-3.6-flash: 20 requests/day; Groq: 8,000 tokens/minute),
and re-running the evaluation after every audit fix must not call the models again.

Key = sha256 of (client name, system prompt, prompt, temperature, max tokens, JSON flag),
so ANY change to the prompt or settings is a cache miss: a stale answer can never be
replayed for a different request.

Modes:
  off     always call the model (default for the live app)
  record  replay if cached, else call the model and store the answer
  replay  only replay; a miss is an error (fully offline, deterministic eval re-scoring)

Only successful, non-empty answers are stored. The original live latency is kept,
so latency numbers stay honest when an eval is re-scored from the cache.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from sentinel.llm.base import LLMClient, LLMRequest, LLMResult, Usage, complete

MODES = ("off", "record", "replay")


class CacheMiss(LookupError):
    pass


def cache_key(name: str, request: LLMRequest) -> str:
    payload = json.dumps([name, request.system, request.prompt, request.temperature,
                          request.max_output_tokens, request.json_output], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CachingClient:
    def __init__(self, inner: LLMClient, folder: Path, mode: str = "record") -> None:
        if mode not in MODES:
            raise ValueError(f"cache mode must be one of {MODES}, got {mode!r}")
        self.inner = inner
        self.name = inner.name
        self.folder = folder
        self.mode = mode

    def _path(self, request: LLMRequest) -> Path:
        key = cache_key(self.name, request)
        return self.folder / key[:2] / f"{key}.json"

    async def complete(self, request: LLMRequest) -> LLMResult:
        if self.mode == "off":
            return await complete(self.inner, request)
        path = self._path(request)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            usage = Usage(**data["usage"]) if data.get("usage") else None
            return LLMResult(data["text"], usage, data.get("model_version"), cached=True,
                             recorded_latency_ms=data.get("latency_ms"))
        if self.mode == "replay":
            raise CacheMiss(f"{self.name}: no recorded answer for this request (mode=replay)")

        start = time.perf_counter()
        result = await complete(self.inner, request)
        latency_ms = (time.perf_counter() - start) * 1000
        if result.text.strip():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({
                "model": self.name, "text": result.text,
                "usage": asdict(result.usage) if result.usage else None,
                "model_version": result.model_version, "latency_ms": round(latency_ms, 1),
                "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)  # atomic: a crash never leaves a half-written entry
        return result

    async def generate(self, request: LLMRequest) -> str:
        return (await self.complete(request)).text
