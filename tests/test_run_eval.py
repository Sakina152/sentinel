"""The eval runner's own logic: model names for pricing, and rate-limit detection (never score a throttled answer)."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("run_eval", Path(__file__).parents[1] / "scripts" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


def test_model_names_match_the_price_table():
    from sentinel.eval.costs import PRICES
    for name in ["groq:openai/gpt-oss-120b", "groq:qwen/qwen3.8-27b", "repair:groq:openai/gpt-oss-20b",
                 "gemini:gemini-3.5-flash-lite"]:
        assert run_eval._bare(name) in PRICES


@pytest.mark.parametrize("error,daily", [
    ("Error code: 429 - Rate limit reached for model on tokens per minute (TPM)", False),
    ("RateLimitError: Rate limit reached ... on tokens per day (TPD): Limit 500000", True),
    ("router fallback groq:openai/gpt-oss-20b failed: RateLimitError: 429 Too Many Requests", False),
])
def test_rate_limits_stop_the_question(error, daily):
    with pytest.raises(run_eval.RateLimited) as exc:
        run_eval._check_rate_limits([None, error])
    assert exc.value.daily is daily


def test_other_errors_are_scored_normally():
    run_eval._check_rate_limits([None, "TimeoutError: no answer within 30s", "invalid JSON"])


def test_replay_misses_are_counted_not_hidden():
    from sentinel.llm.cache import CacheMiss
    miss = f"CacheMiss: {CacheMiss('repair:groq:openai/gpt-oss-20b: no recorded answer for this request (mode=replay)')}"
    assert run_eval._replay_misses([None, miss, "TimeoutError: no answer within 30s", miss]) == 2
    assert run_eval._replay_misses([None, "invalid JSON"]) == 0
