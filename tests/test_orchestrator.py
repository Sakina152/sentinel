import json
from datetime import date

from sentinel.generation import CandidateStatus
from sentinel.pipeline.orchestrator import Sentinel
from sentinel.retrieval import SearchHit
from sentinel.retrieval.chunks import Chunk
from sentinel.routing.types import Intent, Method, decide
from tests.fakes import FakeLLM

CHUNK = Chunk("c1", "bank", "FD-CARD", "product_data", "FD Rates", None,
              "730 to 1094 days: 7.00% p.a.", date(2026, 11, 15), None)
ANSWER = json.dumps({"answer": "7.00% p.a.", "claims": [{"text": "7.00% p.a.", "sources": ["S1"]}]})


class FakeRouter:
    def __init__(self, intent):
        self.intent = intent
        self.seen: list[str] = []

    async def route(self, question):
        self.seen.append(question)
        return decide(self.intent, question, Method.KNN, 1.0, "test")


class FakeRetriever:
    def __init__(self):
        self.calls = []

    async def search(self, query, institution_id, as_of, top_n=5):
        self.calls.append((query, institution_id, as_of))
        return [SearchHit(CHUNK, 0.03, 1, 1)]


def make(intent, *llms):
    router, retriever = FakeRouter(intent), FakeRetriever()
    s = Sentinel(institution_id="bank", bank_name="Test Bank", router=router, retriever=retriever,
                 answering_clients=list(llms), model_timeout_s=1)
    return s, router, retriever


async def test_full_answer_path():
    a, b = FakeLLM("a", reply=ANSWER), FakeLLM("b", reply=ANSWER)
    s, _, retriever = make(Intent.PRODUCT_INFO, a, b)
    r = await s.handle("2 year FD rate?", as_of=date(2026, 12, 7))
    assert [c.status for c in r.candidates] == [CandidateStatus.OK, CandidateStatus.OK]
    assert retriever.calls == [("2 year FD rate?", "bank", date(2026, 12, 7))]
    assert [x.sid for x in r.sources] == ["S1"]
    assert {"mask", "route", "retrieve", "generate"} <= set(r.timings_ms)


async def test_personal_data_never_reaches_router_search_or_models():
    a = FakeLLM("a", reply=ANSWER)
    s, router, retriever = make(Intent.PRODUCT_INFO, a)
    r = await s.handle("PAN ABCPE1234F, phone 9876543210. FD rate?")
    everything_sent = router.seen[0] + retriever.calls[0][0] + a.calls[0].prompt + a.calls[0].system
    assert "ABCPE1234F" not in everything_sent and "9876543210" not in everything_sent
    assert "[PAN_1]" in a.calls[0].prompt
    assert r.pii_found == {"PAN": 1, "PHONE": 1}


async def test_redirect_and_refuse_never_call_search_or_models():
    for intent in (Intent.ACCOUNT_SPECIFIC, Intent.OUT_OF_SCOPE, Intent.PROHIBITED):
        a = FakeLLM("a", reply=ANSWER)
        s, _, retriever = make(intent, a)
        r = await s.handle("anything")
        assert r.canned_reply and not r.candidates
        assert a.calls == [] and retriever.calls == []
