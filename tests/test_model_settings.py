"""Which models answer is a setting; the key checks follow the chosen providers."""

import pytest

from sentinel.config import Settings
from sentinel.llm.providers import MissingAPIKeyError, build_answering_clients


def settings(**kw) -> Settings:
    base = dict(groq_api_key="", gemini_api_key="", second_provider="groq")
    return Settings(_env_file=None, **{**base, **kw})


def test_default_is_two_groq_models_from_different_companies():
    names = [c.name for c in build_answering_clients(settings(groq_api_key="k"))]
    assert names == ["groq:openai/gpt-oss-120b", "groq:qwen/qwen3.8-27b"]


def test_groq_only_does_not_need_a_gemini_key():
    build_answering_clients(settings(groq_api_key="k"))  # no error


def test_gemini_fallback_needs_its_key():
    with pytest.raises(MissingAPIKeyError, match="GEMINI_API_KEY"):
        build_answering_clients(settings(groq_api_key="k", second_provider="gemini"))
    names = [c.name for c in build_answering_clients(
        settings(groq_api_key="k", gemini_api_key="g", second_provider="gemini"))]
    assert names == ["groq:openai/gpt-oss-120b", "gemini:gemini-3.5-flash-lite"]


def test_missing_groq_key_fails_clearly():
    with pytest.raises(MissingAPIKeyError, match="GROQ_API_KEY"):
        build_answering_clients(settings())


def test_unknown_provider_is_rejected_at_startup():
    with pytest.raises(ValueError):
        settings(second_provider="openai")
