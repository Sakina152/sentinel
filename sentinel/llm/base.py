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


class LLMClient(Protocol):
    name: str

    async def generate(self, request: LLMRequest) -> str:
        """Return the model's text. May raise on provider errors."""
        ...
