"""Retry on temporary errors, record/replay cache, token usage, inline citations."""

import json

import pytest

from sentinel.generation.parsing import parse_answer, strip_inline_citations
from sentinel.llm.base import LLMRequest, LLMResult, Usage, complete
from sentinel.llm.cache import CacheMiss, CachingClient, cache_key
from sentinel.llm.retry import RetryingClient, is_transient
from sentinel.pipeline.fanout import fan_out
from tests.fakes import FakeLLM

REQ = LLMRequest(prompt="What is the FD rate?", system="rules", json_output=True)

# Error texts copied from real responses on 2026-12-09.
GEMINI_503 = ("503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing "
              "high demand. Spikes in demand are usually temporary. Please try again later.'}}")
GEMINI_DAILY = ("429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, "
                "limit: 20, model: gemini-3.6-flash, description: Generate content requests per day limit "
                "exceeded on Free Tier. Please retry in 16h1m53s.")
GROQ_MINUTE = "Error code: 429 - Rate limit reached for model openai/gpt-oss-120b on tokens per minute (TPM)"


class ServerError(Exception):
    pass


class Flaky:
    """Fails with the given errors first, then answers (with usage)."""

    def __init__(self, errors, name="flaky:model"):
        self.name = name
        self.errors = list(errors)
        self.calls = 0

    async def complete(self, request):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return LLMResult('{"answer": "ok"}', Usage(100, 50, 20), "model-v2")

    async def generate(self, request):
        return (await self.complete(request)).text


class Sleeps:
    def __init__(self):
        self.delays = []

    async def __call__(self, delay):
        self.delays.append(delay)


# ---------- retry ----------

@pytest.mark.parametrize("message, transient", [
    (GEMINI_503, True),
    (GROQ_MINUTE, True),       # per-minute limit: worth a short wait
    (GEMINI_DAILY, False),     # daily quota: resets in hours, retrying only wastes time
    ("400 INVALID_ARGUMENT: bad request", False),
    ("401 Unauthorized: invalid API key", False),
])
def test_transient_classification(message, transient):
    assert is_transient(ServerError(message)) is transient


async def test_retry_recovers_from_temporary_errors_with_backoff():
    inner, sleeps = Flaky([ServerError(GEMINI_503), ServerError(GEMINI_503)]), Sleeps()
    result = await RetryingClient(inner, retries=2, base_delay_s=1.0, sleep=sleeps).complete(REQ)
    assert result.text == '{"answer": "ok"}' and inner.calls == 3
    assert sleeps.delays == [1.0, 2.0]  # exponential backoff


async def test_daily_quota_is_not_retried():
    inner, sleeps = Flaky([ServerError(GEMINI_DAILY)]), Sleeps()
    with pytest.raises(ServerError):
        await RetryingClient(inner, retries=2, sleep=sleeps).complete(REQ)
    assert inner.calls == 1 and sleeps.delays == []


async def test_retries_are_limited():
    inner = Flaky([ServerError(GEMINI_503)] * 5)
    with pytest.raises(ServerError):
        await RetryingClient(inner, retries=2, sleep=Sleeps()).complete(REQ)
    assert inner.calls == 3


# ---------- cache ----------

async def test_record_then_replay_without_calling_the_model(tmp_path):
    inner = Flaky([])
    cache = CachingClient(inner, tmp_path, "record")
    first = await cache.complete(REQ)
    second = await cache.complete(REQ)
    assert inner.calls == 1
    assert not first.cached and second.cached
    assert second.text == first.text and second.usage == Usage(100, 50, 20)
    assert second.model_version == "model-v2" and second.recorded_latency_ms is not None


async def test_any_change_to_the_request_is_a_miss(tmp_path):
    inner = Flaky([])
    cache = CachingClient(inner, tmp_path, "record")
    await cache.complete(REQ)
    await cache.complete(LLMRequest(prompt=REQ.prompt, system="other rules", json_output=True))
    await cache.complete(LLMRequest(prompt=REQ.prompt, system="rules", json_output=True, temperature=0.9))
    assert inner.calls == 3


def test_key_depends_on_the_model_name():
    assert cache_key("gemini:a", REQ) != cache_key("groq:b", REQ)


async def test_replay_mode_never_calls_the_model(tmp_path):
    inner = Flaky([])
    with pytest.raises(CacheMiss):
        await CachingClient(inner, tmp_path, "replay").complete(REQ)
    assert inner.calls == 0


async def test_off_mode_always_calls(tmp_path):
    inner = Flaky([])
    cache = CachingClient(inner, tmp_path, "off")
    await cache.complete(REQ)
    await cache.complete(REQ)
    assert inner.calls == 2 and not any(tmp_path.iterdir())


async def test_empty_answers_are_not_stored(tmp_path):
    cache = CachingClient(FakeLLM("m", reply="   "), tmp_path, "record")
    await cache.complete(REQ)
    assert not list(tmp_path.rglob("*.json"))


async def test_errors_are_not_stored(tmp_path):
    cache = CachingClient(Flaky([ServerError(GEMINI_503)]), tmp_path, "record")
    with pytest.raises(ServerError):
        await cache.complete(REQ)
    assert not list(tmp_path.rglob("*.json"))


async def test_stored_entry_is_readable_json(tmp_path):
    await CachingClient(Flaky([]), tmp_path, "record").complete(REQ)
    [entry] = list(tmp_path.rglob("*.json"))
    data = json.loads(entry.read_text(encoding="utf-8"))
    assert data["model"] == "flaky:model" and data["usage"]["reasoning_tokens"] == 20


def test_bad_mode_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        CachingClient(Flaky([]), tmp_path, "sometimes")


# ---------- usage through the pipeline ----------

async def test_complete_falls_back_to_generate_for_simple_clients():
    result = await complete(FakeLLM("m", reply="hi"), REQ)
    assert result.text == "hi" and result.usage is None


async def test_fan_out_keeps_usage_version_and_cache_flag(tmp_path):
    cached = CachingClient(Flaky([], name="a:model"), tmp_path, "record")
    await cached.complete(REQ)  # record once
    answers = await fan_out([cached, FakeLLM("b:model", reply="x")], REQ, timeout_s=5)
    a, b = answers
    assert a.cached and a.usage == Usage(100, 50, 20) and a.model_version == "model-v2"
    assert not b.cached and b.usage is None


# ---------- inline citations ----------

@pytest.mark.parametrize("text, expected", [
    ("Rate is 11.25% per annum (fixed)【S1】, so the EMI is Rs 16,430.",
     "Rate is 11.25% per annum (fixed), so the EMI is Rs 16,430."),
    ("The fee is Rs 2,999 [S2].", "The fee is Rs 2,999."),
    ("See [S1, S3] for details.", "See for details."),
    ("Plain text stays [as is].", "Plain text stays [as is]."),
])
def test_inline_citations_are_removed(text, expected):
    assert strip_inline_citations(text) == expected


def test_parsed_answer_has_no_inline_citations():
    raw = json.dumps({"answer": "The rate is 11.25% p.a.【S1】.",
                      "claims": [{"text": "rate 11.25%", "sources": ["S1"]}]})
    answer, issues = parse_answer(raw, {"S1"})
    assert answer.answer == "The rate is 11.25% p.a." and issues == []


def test_ellipsis_is_kept():
    assert strip_inline_citations("Rates vary... see the card [S1].") == "Rates vary... see the card."
