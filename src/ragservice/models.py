"""Model clients configured for production: timeouts, retries, refusal fallback."""
from __future__ import annotations

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel

from rag.config import Settings as CourseSettings
from rag.providers import get_embeddings as course_embeddings, get_llm as course_llm
from ragservice.settings import ServiceSettings


def build_llm(s: ServiceSettings) -> BaseChatModel:
    if s.llm_provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=s.llm_model or "claude-opus-5-5",
            max_tokens=16000,
            default_request_timeout=120,
            max_retries=2,  # the SDK retries 429 / 5xx with backoff
            betas=["server-side-fallback-2026-07-01"],
            model_kwargs={"fallbacks": "default"},
        )
    return course_llm(CourseSettings(llm_provider=s.llm_provider, llm_model=s.llm_model))


def build_embeddings(s: ServiceSettings) -> Embeddings:
    return course_embeddings(CourseSettings(embedding_provider=s.embedding_provider, embedding_model=s.embedding_model))


def model_id(s: ServiceSettings) -> str:
    return f"{s.embedding_provider}:{s.embedding_model or 'default'}:{s.embedding_dim}"
