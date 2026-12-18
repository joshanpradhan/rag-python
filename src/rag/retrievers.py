"""Module 5 (basic) + Module 6 (advanced) retrieval techniques.

Every function returns a LangChain retriever, so they are interchangeable:
    docs = retriever.invoke("my question")
"""
from __future__ import annotations

import re
import uuid
from typing import Sequence

from langchain_chroma import Chroma
from langchain_core.callbacks import Callbacks
from langchain_core.documents import BaseDocumentCompressor, Document
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.retrievers import BaseRetriever

from rag.providers import to_text

RETRIEVERS = ["similarity", "threshold", "mmr", "bm25", "hybrid", "multi_query", "compression", "rerank", "parent"]


# ---------------------------------------------------------------- Module 5: basic

def similarity(vs: Chroma, k: int = 4) -> BaseRetriever:
    """5.1 Plain vector similarity: top-k nearest chunks."""
    return vs.as_retriever(search_kwargs={"k": k})


def threshold(vs: Chroma, k: int = 4, score_threshold: float = 0.3) -> BaseRetriever:
    """5.2 Only chunks above a relevance score. Fewer but cleaner results."""
    return vs.as_retriever(search_type="similarity_score_threshold",
                           search_kwargs={"k": k, "score_threshold": score_threshold})


def mmr(vs: Chroma, k: int = 4, fetch_k: int = 20, lambda_mult: float = 0.5) -> BaseRetriever:
    """5.3 Maximal Marginal Relevance: relevant AND diverse.
    lambda_mult 1.0 = pure relevance, 0.0 = pure diversity."""
    return vs.as_retriever(search_type="mmr", search_kwargs={"k": k, "fetch_k": fetch_k, "lambda_mult": lambda_mult})


def bm25(chunks: list[Document], k: int = 4) -> BaseRetriever:
    """Keyword search (sparse). Great for names, codes, exact terms."""
    from langchain_community.retrievers import BM25Retriever

    retriever = BM25Retriever.from_documents(chunks)
    retriever.k = k
    return retriever


def hybrid(vs: Chroma, chunks: list[Document], k: int = 4, keyword_weight: float = 0.4) -> BaseRetriever:
    """5.4 Hybrid = BM25 (keywords) + vectors (meaning), merged with Reciprocal Rank Fusion."""
    from langchain_classic.retrievers import EnsembleRetriever

    return EnsembleRetriever(retrievers=[bm25(chunks, k), similarity(vs, k)],
                             weights=[keyword_weight, 1 - keyword_weight])


# ---------------------------------------------------------------- Module 6: advanced

def multi_query(base: BaseRetriever, llm: BaseChatModel) -> BaseRetriever:
    """6.4 The LLM writes several versions of the question; results are combined (better recall)."""
    from langchain_classic.retrievers import MultiQueryRetriever

    return MultiQueryRetriever.from_llm(retriever=base, llm=llm)


def compression(base: BaseRetriever, embeddings: Embeddings, similarity_threshold: float = 0.3) -> BaseRetriever:
    """6.1 Contextual compression: drop retrieved chunks that are not similar enough to the query.
    Swap EmbeddingsFilter for LLMChainExtractor.from_llm(llm) to extract only relevant sentences."""
    from langchain_classic.retrievers import ContextualCompressionRetriever
    from langchain_classic.retrievers.document_compressors import EmbeddingsFilter

    return ContextualCompressionRetriever(
        base_compressor=EmbeddingsFilter(embeddings=embeddings, similarity_threshold=similarity_threshold),
        base_retriever=base,
    )


class LLMReranker(BaseDocumentCompressor):
    """6.5 Second stage: the LLM orders the candidates by relevance and keeps the best top_n.
    In production you can swap this for a cross-encoder or Cohere Rerank."""

    llm: BaseChatModel
    top_n: int = 4

    def compress_documents(self, documents: Sequence[Document], query: str,
                           callbacks: Callbacks | None = None) -> Sequence[Document]:
        if not documents:
            return []
        passages = "\n\n".join(f"[{i + 1}] {d.page_content[:700]}" for i, d in enumerate(documents))
        prompt = (
            "Rank the passages by how well they help answer the question.\n"
            "Reply with passage numbers only, most relevant first, comma-separated.\n\n"
            f"Question: {query}\n\nPassages:\n{passages}"
        )
        reply = to_text(self.llm.invoke(prompt))
        order = [int(n) - 1 for n in re.findall(r"\d+", reply) if 0 < int(n) <= len(documents)]
        seen: list[int] = []
        for i in order + list(range(len(documents))):  # keep anything the LLM forgot, at the end
            if i not in seen:
                seen.append(i)
        return [documents[i] for i in seen[: self.top_n]]


def rerank(base: BaseRetriever, llm: BaseChatModel, top_n: int = 4) -> BaseRetriever:
    """6.5 Retrieve many (base should return ~3x top_n), then re-rank and keep top_n."""
    from langchain_classic.retrievers import ContextualCompressionRetriever

    return ContextualCompressionRetriever(base_compressor=LLMReranker(llm=llm, top_n=top_n), base_retriever=base)


def parent_document(docs: list[Document], embeddings: Embeddings, k: int = 4,
                    child_size: int = 300, parent_size: int = 1500) -> BaseRetriever:
    """6.2 Small child chunks for precise matching, but return the larger parent chunk for context."""
    from langchain_classic.retrievers import ParentDocumentRetriever
    from langchain_core.stores import InMemoryStore
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    child_store = Chroma(collection_name=f"children-{uuid.uuid4().hex[:8]}", embedding_function=embeddings,
                         collection_metadata={"hnsw:space": "cosine"})
    retriever = ParentDocumentRetriever(
        vectorstore=child_store,
        docstore=InMemoryStore(),
        child_splitter=RecursiveCharacterTextSplitter(chunk_size=child_size, chunk_overlap=40),
        parent_splitter=RecursiveCharacterTextSplitter(chunk_size=parent_size, chunk_overlap=150),
        search_kwargs={"k": k},
    )
    retriever.add_documents(docs)
    return retriever
