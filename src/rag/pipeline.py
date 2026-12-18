"""RagApp: ties all modules together. Used by the CLI, the API and the tests."""
from __future__ import annotations

import time

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from rag import retrievers as R
from rag.agent import build_crag_graph, build_tool_agent
from rag.chunking import chunk_stats, split_documents
from rag.config import Settings
from rag.generation import condense_question, generate, sources
from rag.loaders import load_path, load_url
from rag.patterns import hyde, rag_fusion
from rag.providers import get_embeddings, get_llm, to_text
from rag.vectorstore import all_chunks, get_vectorstore, index_chunks

MODES = ["simple", "fusion", "hyde", "crag", "agent"]


class RagApp:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or Settings()
        self.llm = get_llm(self.s)
        self.embeddings = get_embeddings(self.s)
        self.vs = get_vectorstore(self.embeddings, self.s.collection, self.s.chroma_dir)
        self._retrievers: dict[str, BaseRetriever] = {}
        self._docs: list[Document] | None = None

    # ------------------------------------------------------------ indexing (Modules 2-4)
    def ingest(self, path: str | None = None, url: str | None = None, splitter: str | None = None) -> dict:
        docs = load_url(url) if url else load_path(path or self.s.data_dir)
        chunks = split_documents(docs, splitter or self.s.splitter, self.s.chunk_size, self.s.chunk_overlap,
                                 self.embeddings)
        index_chunks(self.vs, chunks)
        self._docs = None
        self._retrievers.clear()  # BM25 etc. must be rebuilt with the new chunks
        return {"documents": len(docs), **chunk_stats(chunks)}

    def documents(self) -> list[Document]:
        if self._docs is None:
            self._docs = load_path(self.s.data_dir)
        return self._docs

    # ------------------------------------------------------------ retrieval (Modules 5-6)
    def retriever(self, kind: str | None = None) -> BaseRetriever:
        kind = kind or self.s.retriever
        if kind not in self._retrievers:
            self._retrievers[kind] = self._build_retriever(kind)
        return self._retrievers[kind]

    def _build_retriever(self, kind: str) -> BaseRetriever:
        k, vs = self.s.top_k, self.vs
        if kind == "similarity":
            return R.similarity(vs, k)
        if kind == "threshold":
            return R.threshold(vs, k, self.s.score_threshold)
        if kind == "mmr":
            return R.mmr(vs, k)
        chunks = all_chunks(vs)
        if not chunks:
            raise RuntimeError("The vector store is empty. Run ingest first.")
        if kind == "bm25":
            return R.bm25(chunks, k)
        if kind == "hybrid":
            return R.hybrid(vs, chunks, k)
        if kind == "multi_query":
            return R.multi_query(R.similarity(vs, k), self.llm)
        if kind == "compression":
            return R.compression(R.hybrid(vs, chunks, k * 2), self.embeddings, self.s.score_threshold)
        if kind == "rerank":
            return R.rerank(R.hybrid(vs, chunks, k * 3), self.llm, top_n=k)
        if kind == "parent":
            return R.parent_document(self.documents(), self.embeddings, k)
        raise ValueError(f"Unknown retriever: {kind}. Choose from {R.RETRIEVERS}")

    def search(self, query: str, kind: str | None = None) -> list[Document]:
        return self.retriever(kind).invoke(query)

    # ------------------------------------------------------------ answering (Modules 7-8)
    def ask(self, question: str, kind: str | None = None, mode: str = "simple",
            history: list[dict] | None = None) -> dict:
        start = time.perf_counter()
        query = condense_question(question, history or [], self.llm)
        retriever = self.retriever(kind)

        if mode == "simple":
            result = generate(query, retriever.invoke(query), self.llm)
        elif mode == "fusion":
            result = generate(query, rag_fusion(query, retriever, self.llm, self.s.top_k), self.llm)
        elif mode == "hyde":
            result = generate(query, hyde(query, self.vs, self.llm, self.s.top_k), self.llm)
        elif mode == "crag":
            state = build_crag_graph(retriever, self.llm).invoke({"question": query})
            result = {"answer": state["answer"], "sources": state["sources"], "search_query": state.get("query")}
        elif mode == "agent":
            out = build_tool_agent(retriever, self.llm).invoke({"messages": [("user", query)]})
            result = {"answer": to_text(out["messages"][-1]), "sources": []}
        else:
            raise ValueError(f"Unknown mode: {mode}. Choose from {MODES}")

        result.update({"question": query, "retriever": kind or self.s.retriever, "mode": mode,
                       "seconds": round(time.perf_counter() - start, 2)})
        return result

    @staticmethod
    def sources(docs: list[Document]) -> list[dict]:
        return sources(docs)
