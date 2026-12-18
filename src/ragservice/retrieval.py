"""Hybrid retrieval: vector + keyword search, fused with Reciprocal Rank Fusion, optional re-ranking."""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel

from rag.providers import to_text
from ragservice.store import Hit, PgStore


class EmbeddingCache:
    """LRU cache for query embeddings: repeated questions skip the embedding API call."""

    def __init__(self, embeddings: Embeddings, size: int = 2048):
        self.embeddings, self.size = embeddings, size
        self._data: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = Lock()

    def embed_query(self, text: str) -> list[float]:
        key = text.strip().lower()
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        vec = self.embeddings.embed_query(text)
        with self._lock:
            self._data[key] = vec
            if len(self._data) > self.size:
                self._data.popitem(last=False)
        return vec


@dataclass
class RetrievalResult:
    hits: list[Hit]
    has_evidence: bool  # False = nothing relevant enough; answer "I don't know" without calling the LLM


class HybridRetriever:
    def __init__(self, store: PgStore, embeddings: Embeddings, llm: BaseChatModel | None = None,
                 top_k: int = 5, candidates: int = 20, reranker: str = "none", min_vector_score: float = 0.2):
        self.store = store
        self.embed = EmbeddingCache(embeddings)
        self.llm = llm
        self.top_k, self.candidates = top_k, candidates
        self.reranker, self.min_vector_score = reranker, min_vector_score

    def retrieve(self, query: str, groups: list[str], services: list[str] | None = None) -> RetrievalResult:
        vector_hits = self.store.vector_search(self.embed.embed_query(query), groups, self.candidates, services)
        keyword_hits = self.store.keyword_search(query, groups, self.candidates, services)
        fused = rrf([vector_hits, keyword_hits])
        has_evidence = bool(keyword_hits) or any(h.vector_score >= self.min_vector_score for h in vector_hits)
        if self.reranker == "llm" and self.llm is not None and len(fused) > 1:
            fused = llm_rerank(query, fused[: self.candidates], self.llm)
        return RetrievalResult(hits=fused[: self.top_k], has_evidence=has_evidence)


def rrf(result_lists: list[list[Hit]], k: int = 60) -> list[Hit]:
    merged: dict[str, Hit] = {}
    for results in result_lists:
        for rank, hit in enumerate(results):
            if hit.id in merged:
                m = merged[hit.id]
                m.vector_score = max(m.vector_score, hit.vector_score)
                m.keyword_score = max(m.keyword_score, hit.keyword_score)
            else:
                merged[hit.id] = hit
            merged[hit.id].score += 1.0 / (k + rank + 1)
    return sorted(merged.values(), key=lambda h: h.score, reverse=True)


def llm_rerank(query: str, hits: list[Hit], llm: BaseChatModel) -> list[Hit]:
    passages = "\n\n".join(f"[{i + 1}] {h.title or ''}\n{h.content[:700]}" for i, h in enumerate(hits))
    reply = to_text(llm.invoke(
        "Rank the passages by how well they help answer the question.\n"
        "Reply with passage numbers only, most relevant first, comma-separated.\n\n"
        f"Question: {query}\n\nPassages:\n{passages}"))
    order = [int(n) - 1 for n in re.findall(r"\d+", reply) if 0 < int(n) <= len(hits)]
    seen: list[int] = []
    for i in order + list(range(len(hits))):
        if i not in seen:
            seen.append(i)
    return [hits[i] for i in seen]
