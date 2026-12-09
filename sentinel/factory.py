"""Wire up a real Sentinel instance from settings (used by scripts and, later, the API)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from sentinel.config import Settings
from sentinel.db import connect
from sentinel.kb import load_institution
from sentinel.llm.base import LLMClient
from sentinel.llm.cache import CachingClient
from sentinel.llm.providers import GroqClient, build_answering_clients
from sentinel.llm.retry import RetryingClient
from sentinel.pipeline.orchestrator import Sentinel
from sentinel.retrieval import Retriever
from sentinel.retrieval.embedder import FastEmbedEmbedder
from sentinel.retrieval.store import PgChunkStore
from sentinel.routing import KnnIntentClassifier, LLMIntentClassifier, Router, load_examples

DATA = Path(__file__).resolve().parents[1] / "data"
ROOT = Path(__file__).resolve().parents[1]


def wrap_client(client: LLMClient, settings: Settings) -> LLMClient:
    """Cache (outermost, so a hit skips everything) -> retry on temporary errors -> provider."""
    wrapped: LLMClient = RetryingClient(client, retries=settings.llm_retries)
    if settings.llm_cache_mode != "off":
        wrapped = CachingClient(wrapped, ROOT / settings.llm_cache_dir, settings.llm_cache_mode)
    return wrapped


@asynccontextmanager
async def open_sentinel(settings: Settings, institution_id: str = "lumora_bank") -> AsyncIterator[Sentinel]:
    institution = load_institution(DATA / "institutions" / institution_id).institution
    clients = [wrap_client(c, settings) for c in build_answering_clients(settings)]  # fails fast if a key is missing

    # One embedding model in memory, shared by search and the router.
    embedder = FastEmbedEmbedder()
    knn = KnnIntentClassifier(embedder, load_examples(DATA / "routing" / "examples.yaml"))
    fallback = LLMIntentClassifier(wrap_client(GroqClient(settings.groq_api_key, settings.router_fallback_model),
                                               settings))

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
