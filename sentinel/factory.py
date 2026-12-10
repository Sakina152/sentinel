"""Wire up a real Sentinel instance from settings (used by scripts and, later, the API)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import psycopg

from sentinel.audit.grounding import GroundingChecker
from sentinel.audit.log import AuditLogStore
from sentinel.audit.nli import OnnxNLIModel
from sentinel.audit.numeric import NumericChecker
from sentinel.audit.workflow import AuditWorkflow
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


def build_auditor(settings: Settings, data, bank_name: str) -> AuditWorkflow:
    """The audit agent: exact number checks, compliance rules, local NLI, qwen as the repair model."""
    judge = wrap_client(GroqClient(settings.groq_api_key, settings.judge_model), settings)
    return AuditWorkflow(numeric=NumericChecker(data), grounding=GroundingChecker(OnnxNLIModel(
        threads=settings.onnx_threads or None, low_memory=settings.onnx_low_memory)),
                         judge=judge, bank_name=bank_name, judge_timeout_s=settings.model_timeout_s)


@asynccontextmanager
async def open_sentinel(settings: Settings, institution_id: str = "lumora_bank",
                        audit: bool = True, conn: psycopg.AsyncConnection | None = None,
                        log: bool = True) -> AsyncIterator[Sentinel]:
    """A ready Sentinel. Pass `conn` to share a DB connection (the caller then closes it).
    log=False skips the audit log (the evaluation must not fill the live log with test questions)."""
    data = load_institution(DATA / "institutions" / institution_id)
    institution = data.institution
    clients = [wrap_client(c, settings) for c in build_answering_clients(settings)]  # fails fast if a key is missing

    # One embedding model in memory, shared by search and the router.
    embedder = FastEmbedEmbedder(threads=settings.onnx_threads or None, low_memory=settings.onnx_low_memory)
    knn = KnnIntentClassifier(embedder, load_examples(DATA / "routing" / "examples.yaml"))
    fallback = LLMIntentClassifier(wrap_client(GroqClient(settings.groq_api_key, settings.router_fallback_model),
                                               settings))

    own_conn = conn is None
    conn = conn or await connect(settings.supabase_db_url)
    try:
        yield Sentinel(
            institution_id=institution.id,
            bank_name=institution.name,
            router=Router(knn, fallback),
            retriever=Retriever(PgChunkStore(conn), embedder),
            answering_clients=clients,
            model_timeout_s=settings.model_timeout_s,
            auditor=build_auditor(settings, data, institution.name) if audit else None,
            audit_log=AuditLogStore(conn) if audit and log else None,
        )
    finally:
        if own_conn:
            await conn.close()
