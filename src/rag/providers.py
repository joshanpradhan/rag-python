"""LLM and embedding model factories (Module 1 + Module 3).

Swap providers in .env without touching the rest of the code.
`fake` / `hashing` run fully offline so you can test the pipeline without API keys.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from rag.config import Settings

# ---------------------------------------------------------------- LLM


def get_llm(s: Settings) -> BaseChatModel:
    provider = s.llm_provider.lower()
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=s.llm_model or "claude-opus-5-5",
            max_tokens=16000,
            # If the model declines a request, the API retries it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            model_kwargs={"fallbacks": "default"},
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=_require(s.llm_model, "LLM_MODEL"))
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=_require(s.llm_model, "LLM_MODEL"))
    if provider == "fake":
        return FakeRAGChatModel()
    raise ValueError(f"Unknown LLM_PROVIDER: {s.llm_provider}")


def get_embeddings(s: Settings) -> Embeddings:
    provider = s.embedding_provider.lower()
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model=s.embedding_model or "text-embedding-3-small")
    if provider == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(model=s.embedding_model or "embeddinggemma")
    if provider == "hashing":
        return HashingEmbeddings()
    raise ValueError(f"Unknown EMBEDDING_PROVIDER: {s.embedding_provider}")


def to_text(message: Any) -> str:
    """Plain text of a model reply (skips thinking blocks)."""
    return str(getattr(message, "text", message)).strip()


def _require(value: str, name: str) -> str:
    if not value:
        raise ValueError(f"Set {name} in .env for this provider")
    return value


# ---------------------------------------------------------------- offline stand-ins

_STOP = set("a an the of to in on for and or is are be can i my me you your do does what how many much per with at by it this that".split())


class HashingEmbeddings(Embeddings):
    """Bag-of-words hashed into a fixed vector. Offline and free, but only
    matches shared words, not meaning. Use it for tests, not real projects."""

    def __init__(self, dim: int = 768):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in re.findall(r"\w+", text.lower()):
            if token in _STOP:
                continue
            h = int(hashlib.md5(token.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if (h >> 8) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class FakeRAGChatModel(BaseChatModel):
    """Rule-based stand-in for an LLM so the whole pipeline runs without a key."""

    @property
    def _llm_type(self) -> str:
        return "fake-rag"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        prompt = "\n".join(m.content for m in messages if isinstance(m.content, str))
        low = prompt.lower()
        last = messages[-1].content if isinstance(messages[-1].content, str) else ""
        if "answer yes or no" in low:
            out = "yes"
        elif "different versions" in low or "search queries" in low:
            question = last.splitlines()[-1]
            out = "\n".join([question, f"details about {question}", f"policy for {question}"])
        elif "hypothetical" in low or "rewrite" in low or "standalone" in low:
            out = last.splitlines()[-1]
        elif "rank the passages" in low:
            out = "1, 2, 3, 4, 5, 6, 7, 8"
        else:
            m = re.search(r"\[1\] \(source:[^\n]*\n(.{0,200})", prompt, re.S) or re.search(
                r"<document index=\"1\"[^>]*>\s*(.{0,200})", prompt, re.S)
            snippet = m.group(1).strip().replace("\n", " ") if m else "no context"
            out = f"(fake LLM) Based on the documents: {snippet} [1]"
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=out))])
