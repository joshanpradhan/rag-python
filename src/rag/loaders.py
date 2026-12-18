"""Module 2.1 + 2.4: load documents and attach metadata.

Supports PDF, TXT, Markdown, CSV, JSON and web pages.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.documents import Document

SUPPORTED = {".pdf", ".txt", ".md", ".csv", ".json"}


def load_file(path: str | Path) -> list[Document]:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from langchain_community.document_loaders import PyPDFLoader

        docs = PyPDFLoader(str(path)).load()  # one Document per page, metadata["page"]
    elif suffix in (".txt", ".md"):
        from langchain_community.document_loaders import TextLoader

        docs = TextLoader(str(path), encoding="utf-8").load()
    elif suffix == ".csv":
        from langchain_community.document_loaders import CSVLoader

        docs = CSVLoader(str(path), encoding="utf-8").load()  # one Document per row
    elif suffix == ".json":
        docs = _load_json(path)
    else:
        raise ValueError(f"Unsupported file type: {path}")
    return [_with_metadata(d, path.name, suffix.lstrip(".")) for d in docs]


def load_url(url: str) -> list[Document]:
    from langchain_community.document_loaders import WebBaseLoader

    docs = WebBaseLoader(url).load()
    return [_with_metadata(d, url, "web") for d in docs]


def load_path(path: str | Path) -> list[Document]:
    """Load one file, or every supported file in a folder (recursively)."""
    path = Path(path)
    if path.is_file():
        return load_file(path)
    docs: list[Document] = []
    for file in sorted(path.rglob("*")):
        if file.suffix.lower() in SUPPORTED:
            docs.extend(load_file(file))
    return docs


def _load_json(path: Path) -> list[Document]:
    """A JSON list becomes one Document per item; anything else one Document."""
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else [data]
    return [
        Document(page_content=json.dumps(item, ensure_ascii=False, indent=1), metadata={"source": str(path), "row": i})
        for i, item in enumerate(items)
    ]


def _with_metadata(doc: Document, file_name: str, doc_type: str) -> Document:
    doc.metadata.update(
        {
            "file_name": file_name,
            "doc_type": doc_type,
            # content hash = document version; changes when the text changes
            "version": hashlib.sha1(doc.page_content.encode()).hexdigest()[:8],
            "loaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )
    doc.metadata.setdefault("source", file_name)
    return doc
