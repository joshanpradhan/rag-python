"""Module 2.2 + 2.3: text splitting strategies."""
from __future__ import annotations

import hashlib
from statistics import mean

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

SPLITTERS = ["recursive", "character", "token", "markdown", "semantic"]


def get_splitter(kind: str, chunk_size: int = 800, chunk_overlap: int = 120, embeddings: Embeddings | None = None):
    if kind == "recursive":  # recommended default: tries \n\n, then \n, then " ", then ""
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        return RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    if kind == "character":  # splits on one separator only
        from langchain_text_splitters import CharacterTextSplitter

        return CharacterTextSplitter(separator="\n\n", chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    if kind == "token":  # sizes in tokens, not characters (what the LLM actually counts)
        from langchain_text_splitters import TokenTextSplitter

        return TokenTextSplitter(chunk_size=chunk_size // 4, chunk_overlap=chunk_overlap // 4)
    if kind == "markdown":  # respects headings, code blocks, lists
        from langchain_text_splitters import MarkdownTextSplitter

        return MarkdownTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    if kind == "semantic":  # splits where the meaning changes (needs embeddings)
        from langchain_experimental.text_splitter import SemanticChunker

        if embeddings is None:
            raise ValueError("semantic splitter needs embeddings")
        return SemanticChunker(embeddings, breakpoint_threshold_type="percentile")
    raise ValueError(f"Unknown splitter: {kind}. Choose from {SPLITTERS}")


def split_documents(docs: list[Document], kind: str = "recursive", chunk_size: int = 800,
                    chunk_overlap: int = 120, embeddings: Embeddings | None = None) -> list[Document]:
    splitter = get_splitter(kind, chunk_size, chunk_overlap, embeddings)
    chunks = splitter.split_documents(docs)
    counters: dict[str, int] = {}
    for chunk in chunks:
        source = chunk.metadata.get("source", "")
        i = counters.get(source, 0)
        counters[source] = i + 1
        chunk.metadata["chunk_index"] = i
        # stable id: same source + same version + same position = same id
        src_hash = hashlib.sha1(source.encode()).hexdigest()[:10]
        chunk.metadata["chunk_id"] = f"{src_hash}-{chunk.metadata.get('version', 'v')}-{i}"
    return chunks


def chunk_stats(chunks: list[Document]) -> dict:
    sizes = [len(c.page_content) for c in chunks] or [0]
    return {"chunks": len(chunks), "avg_chars": round(mean(sizes)), "min_chars": min(sizes), "max_chars": max(sizes)}


def compare_splitters(docs: list[Document], chunk_size: int = 800, chunk_overlap: int = 120,
                      embeddings: Embeddings | None = None) -> list[dict]:
    """Hands-on 2.2: run every splitter on the same documents."""
    rows = []
    for kind in SPLITTERS:
        if kind == "semantic" and embeddings is None:
            continue
        try:
            chunks = split_documents(docs, kind, chunk_size, chunk_overlap, embeddings)
            rows.append({"splitter": kind, **chunk_stats(chunks)})
        except Exception as e:  # e.g. token splitter can't download its tokenizer offline
            rows.append({"splitter": kind, "chunks": f"error: {type(e).__name__}"})
    return rows
