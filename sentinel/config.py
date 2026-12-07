"""Application settings, read from environment variables or the .env file.

pydantic-settings validates types at startup, so a bad value
(e.g. MODEL_TIMEOUT_S=abc) fails fast with a clear error instead of
breaking later in the middle of a request.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    model_timeout_s: float = Field(default=20.0, gt=0)

    # Router fallback: only used when the example-based classifier is unsure.
    # A small, fast model on Groq, because its latency adds to the customer's wait.
    router_fallback_model: str = "openai/gpt-oss-20b"

    supabase_db_url: str = ""
    hf_token: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
