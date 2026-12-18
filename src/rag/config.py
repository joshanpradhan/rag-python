"""Settings read from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name, "").strip()
    return value or default


@dataclass
class Settings:
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "anthropic"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL"))
    embedding_provider: str = field(default_factory=lambda: _env("EMBEDDING_PROVIDER", "openai"))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL"))
    splitter: str = field(default_factory=lambda: _env("SPLITTER", "recursive"))
    chunk_size: int = field(default_factory=lambda: int(_env("CHUNK_SIZE", "800")))
    chunk_overlap: int = field(default_factory=lambda: int(_env("CHUNK_OVERLAP", "120")))
    retriever: str = field(default_factory=lambda: _env("RETRIEVER", "hybrid"))
    top_k: int = field(default_factory=lambda: int(_env("TOP_K", "4")))
    score_threshold: float = field(default_factory=lambda: float(_env("SCORE_THRESHOLD", "0.3")))
    data_dir: str = field(default_factory=lambda: _env("COURSE_DATA_DIR", "samples/company-docs"))
    chroma_dir: str = field(default_factory=lambda: _env("CHROMA_DIR", ".chroma"))
    collection: str = field(default_factory=lambda: _env("COLLECTION", "rag_course"))
