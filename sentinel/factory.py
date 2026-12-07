"""Wire up a real Sentinel instance from settings (used by scripts and, later, the API)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from sentinel.config import Settings
from sentinel.db import connect
from sentinel.kb import load_institution
from sentinel.llm.providers import GroqClient, build_answering_clients
from sentinel.pipeline.orchestrator import Sentinel
from sentinel.retrieval import Retriever
from sentinel.retrieval.embedder import FastEmbedEmbedder
from sentinel.retrieval.store import PgChunkStore
from sentinel.routing import KnnIntentClassifier, LLMIntentClassifier, Router, load_examples

DATA = Path(__file__).resolve().parents[1] / "data"


@asynccontextmanager
async def open_sentinel(settings: Settings, institution_id: str = "lumora_bank") -> AsyncIterator[Sentinel]:
    institution = load_institution(DATA / "institutions" / institution_id).institution
    clients = build_answering_clients(settings)  # fails fast if a key is missing

    # One embedding model in memory, shared by search and the router.
    embedder = FastEmbedEmbedder()
    knn = KnnIntentClassifier(embedder, load_examples(DATA / "routing" / "examples.yaml"))
    fallback = LLMIntentClassifier(GroqClient(settings.groq_api_key, settings.router_fallback_model))

    conn = await connect(settings.supabase_db_url)
    try:
        yield Sentinel(
            institution_id=institution.id,
            bank_name=institution.name,
            router=Router(knn, fallback),
            retriever=Retriever(PgChunkStore(conn), embedder),
            answering_clients=clients,
            model_timeout_s=settings.model_timeout_s,
        )
    finally:
        await conn.close()
