"""Provider-agnostic LLM interface.

Every provider (Gemini, Groq/Llama, test fakes) implements this one small
protocol, so the rest of the pipeline never imports a vendor SDK directly.
Swapping a model = adding one class, nothing else changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class LLMRequest:
    prompt: str
    system: str | None = None
    temperature: float = 0.2
    max_output_tokens: int = 1024
    json_output: bool = False  # ask the provider for a JSON-only reply


@dataclass(frozen=True)
class Usage:
    """Token counts for one call (for cost per question).

    output_tokens INCLUDES hidden reasoning ("thinking") tokens, because providers
    bill them as output: a real Gemini answer used 1,234 thinking tokens for 186 visible ones.
    """
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0  # part of output_tokens, kept separately for analysis


@dataclass(frozen=True)
class LLMResult:
    text: str
    usage: Usage | None = None
    model_version: str | None = None   # what the provider says it actually served
    cached: bool = False               # True = replayed from the record/replay cache
    recorded_latency_ms: float | None = None  # latency of the original live call (cache only)


class LLMClient(Protocol):
    name: str

    async def generate(self, request: LLMRequest) -> str:
        """Return the model's text. May raise on provider errors."""
        ...


async def complete(client: LLMClient, request: LLMRequest) -> LLMResult:
    """Call a client and get text + usage when it can report usage.

    Clients may implement `complete(request) -> LLMResult`; simple ones (test
    fakes, the router's classifier) only implement `generate()`.
    """
    method = getattr(client, "complete", None)
    if method is not None:
        return await method(request)
    return LLMResult(text=await client.generate(request))
