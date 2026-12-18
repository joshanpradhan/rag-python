"""Module 4: vector store (Chroma) with create / read / update / delete."""
from __future__ import annotations

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings


def get_vectorstore(embeddings: Embeddings, collection: str, persist_dir: str | None) -> Chroma:
    return Chroma(
        collection_name=collection,
        embedding_function=embeddings,
        persist_directory=persist_dir,
        collection_metadata={"hnsw:space": "cosine"},  # relevance score = 1 - cosine distance
    )


# ---- Create / Update: re-index a source so old versions disappear
def index_chunks(vs: Chroma, chunks: list[Document]) -> int:
    for source in {c.metadata["source"] for c in chunks}:
        delete_by_source(vs, source)
    if chunks:
        vs.add_documents(chunks, ids=[c.metadata["chunk_id"] for c in chunks])
    return len(chunks)


def update_chunk(vs: Chroma, chunk_id: str, new_doc: Document) -> None:
    vs.update_document(chunk_id, new_doc)


# ---- Delete
def delete_by_source(vs: Chroma, source: str) -> None:
    vs.delete(where={"source": source})


def delete_by_ids(vs: Chroma, ids: list[str]) -> None:
    vs.delete(ids=ids)


# ---- Read
def all_chunks(vs: Chroma) -> list[Document]:
    data = vs.get(include=["documents", "metadatas"])
    return [Document(page_content=t, metadata=m or {}) for t, m in zip(data["documents"], data["metadatas"])]


def search_with_scores(vs: Chroma, query: str, k: int = 4) -> list[tuple[Document, float]]:
    return vs.similarity_search_with_relevance_scores(query, k=k)
