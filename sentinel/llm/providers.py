"""Concrete LLM providers.

The two answering models come from different model families (Google's
Gemini and Meta's Llama, served by Groq). Models trained differently are
less likely to make the same mistake, so disagreement between them is a
useful warning signal for the audit agent.

SDKs are imported inside __init__ so tests can run without network access.
"""

from __future__ import annotations

from sentinel.config import Settings
from sentinel.llm.base import LLMClient, LLMRequest


class GeminiClient:
    def __init__(self, api_key: str, model: str) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self.name = f"gemini:{model}"

    async def generate(self, request: LLMRequest) -> str:
        from google.genai import types

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=request.prompt,
            config=types.GenerateContentConfig(
                system_instruction=request.system,
                temperature=request.temperature,
                max_output_tokens=request.max_output_tokens,
                response_mime_type="application/json" if request.json_output else None,
            ),
        )
        return response.text or ""


class GroqClient:
    def __init__(self, api_key: str, model: str) -> None:
        from groq import AsyncGroq

        self._client = AsyncGroq(api_key=api_key)
        self._model = model
        self.name = f"groq:{model}"

    async def generate(self, request: LLMRequest) -> str:
        messages = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.append({"role": "user", "content": request.prompt})

        extra = {"response_format": {"type": "json_object"}} if request.json_output else {}
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=request.temperature,
            max_tokens=request.max_output_tokens,
            **extra,
        )
        return response.choices[0].message.content or ""


class MissingAPIKeyError(RuntimeError):
    pass


def build_answering_clients(settings: Settings) -> list[LLMClient]:
    """Create the two answering models. Fails clearly if a key is missing."""
    missing = [name for name, value in (("GEMINI_API_KEY", settings.gemini_api_key),
                                        ("GROQ_API_KEY", settings.groq_api_key)) if not value]
    if missing:
        raise MissingAPIKeyError(f"Fill these in .env: {', '.join(missing)}")

    return [
        GeminiClient(settings.gemini_api_key, settings.gemini_model),
        GroqClient(settings.groq_api_key, settings.groq_model),
    ]
