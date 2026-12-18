"""Builds and holds every service object (one per process)."""
from __future__ import annotations

from dataclasses import dataclass

from ragservice.auth import ApiKeyAuth
from ragservice.db import create_pool, migrate
from ragservice.ingestion import AccessPolicy, IngestionService, ServicePolicy
from ragservice.limits import RateLimiter
from ragservice.models import build_embeddings, build_llm, model_id
from ragservice.qa import QAService
from ragservice.retrieval import HybridRetriever
from ragservice.settings import ServiceSettings
from ragservice.store import PgStore


@dataclass
class Container:
    settings: ServiceSettings
    store: PgStore
    qa: QAService
    ingestion: IngestionService
    auth: ApiKeyAuth
    limiter: RateLimiter
    services: ServicePolicy

    @classmethod
    def build(cls, s: ServiceSettings) -> "Container":
        pool = create_pool(s.database_url, s.db_pool_max)
        migrate(pool, s.embedding_dim, s.fts_config)
        store = PgStore(pool, s.fts_config, s.keyword_search)
        services = ServicePolicy.load(s.services_file)
        llm, embeddings = build_llm(s), build_embeddings(s)
        retriever = HybridRetriever(store, embeddings, llm, s.top_k, s.candidates, s.reranker, s.min_vector_score)
        return cls(
            settings=s,
            store=store,
            qa=QAService(s, store, retriever, llm),
            ingestion=IngestionService(store, embeddings, AccessPolicy.load(s.access_file),
                                       chunk_size=s.chunk_size, chunk_overlap=s.chunk_overlap,
                                       batch_size=s.embedding_batch_size, model_id=model_id(s), services=services),
            auth=ApiKeyAuth(s.api_keys_file),
            limiter=RateLimiter(s.rate_limit_per_minute),
            services=services,
        )

    def close(self) -> None:
        self.store.pool.close()
