"""Concrete LLM providers.

The two answering models come from different model families (Google's
Gemini and OpenAI's open-weight gpt-oss, served by Groq). Models trained
differently are less likely to make the same mistake, so disagreement
between them is a useful warning signal for the audit agent.

Each provider implements `complete()` (text + token usage + the model version
actually served) and `generate()` (text only, for simple callers).

SDKs are imported inside __init__ so tests can run without network access.
"""

from __future__ import annotations

from sentinel.config import Settings
from sentinel.llm.base import LLMClient, LLMRequest, LLMResult, Usage


def _int(value) -> int:
    return int(value or 0)


class GeminiClient:
    def __init__(self, api_key: str, model: str) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self.name = f"gemini:{model}"

    async def complete(self, request: LLMRequest) -> LLMResult:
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
        u = response.usage_metadata
        usage = None
        if u is not None:
            thoughts = _int(u.thoughts_token_count)
            usage = Usage(_int(u.prompt_token_count), _int(u.candidates_token_count) + thoughts, thoughts)
        return LLMResult(response.text or "", usage, getattr(response, "model_version", None))

    async def generate(self, request: LLMRequest) -> str:
        return (await self.complete(request)).text


class GroqClient:
    def __init__(self, api_key: str, model: str) -> None:
        from groq import AsyncGroq

        self._client = AsyncGroq(api_key=api_key)
        self._model = model
        self.name = f"groq:{model}"

    async def complete(self, request: LLMRequest) -> LLMResult:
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
        u = response.usage
        usage = None
        if u is not None:
            details = getattr(u, "completion_tokens_details", None)
            reasoning = _int(getattr(details, "reasoning_tokens", 0)) if details else 0
            usage = Usage(_int(u.prompt_tokens), _int(u.completion_tokens), reasoning)
        return LLMResult(response.choices[0].message.content or "", usage, getattr(response, "model", None))

    async def generate(self, request: LLMRequest) -> str:
        return (await self.complete(request)).text


class MissingAPIKeyError(RuntimeError):
    pass


def build_answering_clients(settings: Settings) -> list[LLMClient]:
    """Create the two answering models. Fails clearly if a needed key is missing."""
    needed = [("GROQ_API_KEY", settings.groq_api_key)]
    if settings.second_provider == "gemini":
        needed.append(("GEMINI_API_KEY", settings.gemini_api_key))
    missing = [name for name, value in needed if not value]
    if missing:
        raise MissingAPIKeyError(f"Fill these in .env: {', '.join(missing)}")

    first = GroqClient(settings.groq_api_key, settings.groq_model)
    if settings.second_provider == "gemini":
        return [first, GeminiClient(settings.gemini_api_key, settings.gemini_model)]
    return [first, GroqClient(settings.groq_api_key, settings.second_groq_model)]


