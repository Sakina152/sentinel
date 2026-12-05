"""Send one question to both real models in parallel and print the answers.

Usage (after filling GEMINI_API_KEY and GROQ_API_KEY in .env):
    .venv/Scripts/python scripts/try_fanout.py "What is a fixed deposit?"
"""

from __future__ import annotations

import asyncio
import sys

from sentinel.config import get_settings
from sentinel.llm.base import LLMRequest
from sentinel.llm.providers import MissingAPIKeyError, build_answering_clients
from sentinel.pipeline.fanout import fan_out


async def main(question: str) -> None:
    settings = get_settings()
    try:
        clients = build_answering_clients(settings)
    except MissingAPIKeyError as exc:
        sys.exit(str(exc))

    answers = await fan_out(clients, LLMRequest(prompt=question), settings.model_timeout_s)
    for a in answers:
        print(f"\n=== {a.model}  [{a.status.value}, {a.latency_ms:.0f} ms]")
        print(a.text if a.ok else f"ERROR: {a.error}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    asyncio.run(main(" ".join(sys.argv[1:])))
