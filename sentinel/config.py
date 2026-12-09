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
    # gemini-3.5-flash is deprecated: Google auto-routes it to 3.6 (found 2026-12-09), whose
    # free tier allows only 20 requests/day. Flash-Lite keeps a usable free quota.
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    model_timeout_s: float = Field(default=30.0, gt=0)

    # Router fallback: only used when the example-based classifier is unsure.
    # A small, fast model on Groq, because its latency adds to the customer's wait.
    router_fallback_model: str = "openai/gpt-oss-20b"

    # Judge / repair model: a third family (Alibaba), independent of both answering models.
    judge_model: str = "qwen/qwen3.8-27b"

    # Free-tier protection. Cache: off (live app) | record | replay (offline eval re-scoring).
    llm_cache_mode: str = Field(default="off", pattern="^(off|record|replay)$")
    llm_cache_dir: str = ".cache/llm"
    llm_retries: int = Field(default=2, ge=0, le=5)  # temporary errors only (503, per-minute 429)

    supabase_db_url: str = ""
    hf_token: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
