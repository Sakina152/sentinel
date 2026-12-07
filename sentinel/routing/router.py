"""The router: rules first, then kNN, then (only if unsure) an LLM, then a safe default.

    question (already PII-masked)
        │
        ├─ hard rule matches?        → decision (method=rule)
        ├─ kNN confident?            → decision (method=knn)
        ├─ LLM fallback gives label? → decision (method=llm)
        └─ otherwise                 → ANSWER with HIGH risk (method=default)

The default is "answer, but audit as strictly as possible", never "refuse". An
unclear question is usually a legitimate one phrased oddly, and the auditor
still blocks anything unsafe.
"""

from __future__ import annotations

import asyncio

from sentinel.routing.knn import KnnIntentClassifier
from sentinel.routing.llm_fallback import LLMIntentClassifier
from sentinel.routing.rules import match_rule
from sentinel.routing.types import Action, Intent, Method, RiskTier, RouteDecision, decide


class Router:
    def __init__(self, knn: KnnIntentClassifier, fallback: LLMIntentClassifier | None = None) -> None:
        self._knn = knn
        self._fallback = fallback

    async def route(self, question: str) -> RouteDecision:
        question = question.strip()
        if not question:
            return decide(Intent.OUT_OF_SCOPE, question, Method.RULE, 1.0, "empty message")

        rule = match_rule(question)
        if rule:
            return decide(rule.intent, question, Method.RULE, 1.0,
                          f"matched rule '{rule.name}'", canned_key=rule.canned_key)

        # Embedding is CPU-bound: keep it off the event loop.
        knn = await asyncio.to_thread(self._knn.classify, question)
        if not knn.uncertain:
            nearest = knn.neighbours[0][0]
            return decide(knn.intent, question, Method.KNN, knn.vote_share,
                          f"nearest example: '{nearest}' (similarity {knn.top_similarity:.2f})")

        if self._fallback:
            intent = await self._fallback.classify(question)
            if intent:
                return decide(intent, question, Method.LLM, 0.5,
                              f"kNN unsure (vote {knn.vote_share:.2f}); LLM chose {intent.value}")

        return RouteDecision(
            intent=knn.intent, action=Action.ANSWER, risk=RiskTier.HIGH, method=Method.DEFAULT,
            confidence=knn.vote_share,
            reason=f"no confident classification (kNN guess {knn.intent.value}); "
                   f"answering with strictest audit")
