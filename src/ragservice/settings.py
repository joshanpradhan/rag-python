"""All configuration comes from environment variables (12-factor)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- models
    llm_provider: str = "anthropic"
    llm_model: str = ""
    embedding_provider: str = "openai"
    embedding_model: str = ""
    embedding_dim: int = 1536            # 1536 = text-embedding-3-small, 768 = embeddinggemma
    embedding_batch_size: int = 64
    price_input_per_mtok: float = 4.0    # USD, for cost tracking (claude-opus-5-5 defaults)
    price_output_per_mtok: float = 20.0

    # --- database
    database_url: str = "postgresql://rag:rag@localhost:5432/rag"
    db_pool_max: int = 10
    fts_config: str = "english"          # Postgres text-search config, used when keyword_search=fts
    keyword_search: str = "ngram"        # ngram (Japanese + English, pg_bigm index) | fts (Postgres full-text)

    # --- ingestion
    data_dir: str = "data"
    access_file: str = "config/access.json"
    services_file: str = "config/services.json"
    crawl_config: str = "config/crawl.json"
    assistant_file: str = "config/assistant.json"   # persona, language, escalation text
    chunk_size: int = 600                # characters; Japanese packs more meaning per character
    chunk_overlap: int = 100
    max_upload_mb: int = 25

    # --- retrieval
    top_k: int = 5
    candidates: int = 20                 # per search method, before fusion / re-ranking
    reranker: str = "none"               # none | llm
    min_vector_score: float = 0.2        # below this (and no keyword hit) we answer "I don't know"

    # --- API
    api_keys_file: str = "config/api_keys.json"
    rate_limit_per_minute: int = 30
    max_question_chars: int = 2000
    answer_cache_ttl_seconds: int = 600
    cors_origins: str = ""               # comma-separated
    log_level: str = "INFO"


@lru_cache
def get_settings() -> ServiceSettings:
    return ServiceSettings()
