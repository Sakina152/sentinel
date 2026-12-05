import time

import pytest

from sentinel.llm.base import LLMRequest
from sentinel.pipeline.fanout import CallStatus, fan_out
from tests.fakes import FakeLLM

REQ = LLMRequest(prompt="What is the senior citizen FD rate?")


async def test_both_models_answer_and_run_concurrently():
    a = FakeLLM("a", reply="7.25%", delay_s=0.3)
    b = FakeLLM("b", reply="7.25 percent", delay_s=0.3)

    start = time.perf_counter()
    results = await fan_out([a, b], REQ, timeout_s=2)
    elapsed = time.perf_counter() - start

    assert [r.status for r in results] == [CallStatus.OK, CallStatus.OK]
    assert [r.text for r in results] == ["7.25%", "7.25 percent"]
    # Concurrent: ~0.3s total, not 0.6s
    assert elapsed < 0.5


async def test_slow_model_times_out_without_blocking_the_other():
    fast = FakeLLM("fast", delay_s=0.05)
    slow = FakeLLM("slow", delay_s=5)

    start = time.perf_counter()
    results = await fan_out([fast, slow], REQ, timeout_s=0.2)
    elapsed = time.perf_counter() - start

    assert results[0].ok
    assert results[1].status is CallStatus.TIMEOUT
    assert elapsed < 0.5


async def test_provider_error_is_returned_as_data():
    good = FakeLLM("good")
    bad = FakeLLM("bad", error=ConnectionError("rate limited"))

    results = await fan_out([good, bad], REQ, timeout_s=1)

    assert results[0].ok
    assert results[1].status is CallStatus.ERROR
    assert "ConnectionError" in results[1].error


@pytest.mark.parametrize("reply", ["", "   \n"])
async def test_empty_response_counts_as_error(reply):
    results = await fan_out([FakeLLM("m", reply=reply)], REQ, timeout_s=1)
    assert results[0].status is CallStatus.ERROR
    assert results[0].error == "empty response"


async def test_results_keep_client_order():
    clients = [FakeLLM("slow", delay_s=0.1), FakeLLM("fast", delay_s=0)]
    results = await fan_out(clients, REQ, timeout_s=1)
    assert [r.model for r in results] == ["slow", "fast"]


async def test_every_client_gets_the_same_request():
    a, b = FakeLLM("a"), FakeLLM("b")
    await fan_out([a, b], REQ, timeout_s=1)
    assert a.calls == [REQ] and b.calls == [REQ]


async def test_rejects_bad_client_lists():
    with pytest.raises(ValueError):
        await fan_out([], REQ, timeout_s=1)
    with pytest.raises(ValueError):
        await fan_out([FakeLLM("x"), FakeLLM("x")], REQ, timeout_s=1)
