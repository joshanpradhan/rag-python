"""Module 7.1 + 7.2: RAG Fusion and HyDE."""
from __future__ import annotations

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.retrievers import BaseRetriever

from rag.providers import to_text


def generate_queries(question: str, llm: BaseChatModel, n: int = 4) -> list[str]:
    prompt = (f"Write {n - 1} different search queries that would help answer the question below. "
              f"One query per line, no numbering.\n\n{question}")
    lines = [q.strip(" -•\t") for q in to_text(llm.invoke(prompt)).splitlines()]
    return [question] + [q for q in lines if q][: n - 1]


def reciprocal_rank_fusion(result_lists: list[list[Document]], k: int = 60) -> list[Document]:
    """RRF: a chunk ranked high in many lists wins. score = sum(1 / (k + rank))."""
    scores: dict[str, float] = {}
    docs: dict[str, Document] = {}
    for results in result_lists:
        for rank, doc in enumerate(results):
            key = doc.metadata.get("chunk_id") or doc.page_content
            docs[key] = doc
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
    return [docs[key] for key in sorted(scores, key=scores.get, reverse=True)]


def rag_fusion(question: str, retriever: BaseRetriever, llm: BaseChatModel, top_k: int = 4) -> list[Document]:
    """7.1 Several queries -> retrieve for each -> fuse with RRF."""
    queries = generate_queries(question, llm)
    return reciprocal_rank_fusion([retriever.invoke(q) for q in queries])[:top_k]


def hyde(question: str, vs: Chroma, llm: BaseChatModel, top_k: int = 4) -> list[Document]:
    """7.2 HyDE: the LLM writes a hypothetical answer passage; we search with that passage.
    A fake answer often looks more like the real document than the short question does."""
    prompt = ("Write a short hypothetical passage, like one from a company document, "
              f"that would answer this question. Facts may be invented.\n\n{question}")
    passage = to_text(llm.invoke(prompt))
    return vs.similarity_search(passage, k=top_k)
