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

    # Answering models (user's choice, 2026-12-10): both on Groq's free tier, from two different
    # companies (OpenAI's open-weight gpt-oss and Alibaba's Qwen). Groq limits each model separately,
    # so the two don't share a quota. Gemini stays available: set SECOND_PROVIDER=gemini.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    second_provider: str = Field(default="groq", pattern="^(groq|gemini)$")
    second_groq_model: str = "qwen/qwen3.8-27b"
    gemini_api_key: str = ""
    # gemini-3.5-flash is deprecated (auto-routed to 3.6, whose free tier allows 20 requests/day).
    gemini_model: str = "gemini-3.5-flash-lite"
    model_timeout_s: float = Field(default=30.0, gt=0)

    # Router fallback: only used when the example-based classifier is unsure.
    # A small, fast model on Groq, because its latency adds to the customer's wait.
    router_fallback_model: str = "openai/gpt-oss-20b"

    # Repair model (user's choice, 2026-12-10). Qwen now answers, so repairs use the small gpt-oss.
    # A repair is never trusted: its text goes through the full audit again.
    judge_model: str = "openai/gpt-oss-20b"

    # Free-tier protection. Cache: off (live app) | record | replay (offline eval re-scoring).
    llm_cache_mode: str = Field(default="off", pattern="^(off|record|replay)$")
    llm_cache_dir: str = ".cache/llm"
    llm_retries: int = Field(default=2, ge=0, le=5)  # temporary errors only (503, per-minute 429)

    supabase_db_url: str = ""
    hf_token: str = ""

    # Memory for small free hosts (Render free: 512 MB). 0 = onnxruntime's default thread count.
    # ONNX_LOW_MEMORY turns off onnxruntime's memory arena (Session B measured ~60 MB less, a bit slower).
    onnx_threads: int = Field(default=0, ge=0)
    onnx_low_memory: bool = False

    # HTTP API. The public demo shares one free Groq quota, so questions are rate-limited.
    allowed_origins: str = "http://localhost:3000"  # comma-separated (add the Vercel URL when deployed)
    ask_per_minute: int = Field(default=6, ge=1)     # per client IP
    # all clients together, resets at midnight UTC. Groq's free tier allows 200,000 tokens/day for
    # gpt-oss-120b (hit during the eval, 2026-12-10) and a question uses ~3,000 of them: ~60 a day.
    ask_daily_limit: int = Field(default=60, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
