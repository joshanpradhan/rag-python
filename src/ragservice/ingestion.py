"""Incremental ingestion: only new or changed files are re-embedded; deleted files are removed.
Run it from a scheduler (cron / Kubernetes CronJob) or the admin API."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.embeddings import Embeddings

from langchain_core.documents import Document

from rag.loaders import SUPPORTED, load_file
from ragservice.store import ChunkRecord, PgStore
from ragservice.textproc import split_front_matter, splitter

log = logging.getLogger("ragservice.ingestion")


@dataclass
class AccessPolicy:
    """Which groups may read which files. First matching rule wins.
    config/access.json: {"default_groups": ["employees"], "rules": [{"pattern": "hr/*", "groups": ["hr"]}]}"""

    default_groups: list[str] = field(default_factory=lambda: ["employees"])
    rules: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: str) -> "AccessPolicy":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(default_groups=data.get("default_groups", ["employees"]), rules=data.get("rules", []))

    def groups_for(self, relative_path: str) -> list[str]:
        for rule in self.rules:
            if fnmatch.fnmatch(relative_path, rule["pattern"]):
                return sorted(rule["groups"])
        return sorted(self.default_groups)


@dataclass
class ServicePolicy:
    """Which product/service a file belongs to, for filtering ("VPS only"). First matching rule wins.
    config/services.json: {"default": "general", "labels": {"vps": "VPS"},
                           "rules": [{"pattern": "web/ablenet.jp/vps/*", "service": "vps"}]}
    A `service:` line in a Markdown file's front matter overrides the rules."""

    default: str = "general"
    labels: dict[str, str] = field(default_factory=dict)
    rules: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: str) -> "ServicePolicy":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(default=data.get("default", "general"), labels=data.get("labels", {}), rules=data.get("rules", []))

    def service_for(self, relative_path: str) -> str:
        for rule in self.rules:
            if fnmatch.fnmatch(relative_path, rule["pattern"]):
                return rule["service"]
        return self.default


class IngestionService:
    def __init__(self, store: PgStore, embeddings: Embeddings, policy: AccessPolicy, *,
                 chunk_size: int = 800, chunk_overlap: int = 120, batch_size: int = 64, model_id: str = "",
                 services: ServicePolicy | None = None):
        self.store, self.embeddings, self.policy = store, embeddings, policy
        self.services = services or ServicePolicy()
        self.chunk_size, self.chunk_overlap, self.batch_size = chunk_size, chunk_overlap, batch_size
        self.model_id = model_id  # part of the hash: a new embedding model re-indexes everything

    def sync(self, root: str, prune: bool = True) -> dict:
        root_path = Path(root).resolve()
        stats = {"added": 0, "updated": 0, "unchanged": 0, "failed": 0, "deleted": 0}
        seen: set[str] = set()
        for file in sorted(root_path.rglob("*")):
            if not file.is_file() or file.suffix.lower() not in SUPPORTED or file.name.startswith("."):
                continue
            seen.add(file.relative_to(root_path).as_posix())
            stats[self.ingest_file(file, root_path)] += 1
        if prune:
            stats["deleted"] = self.store.delete_missing(seen)
        log.info("sync finished", extra={"stats": stats})
        return stats

    def ingest_file(self, file: Path, root: Path) -> str:
        # stored relative to the data folder: portable across hosts/containers and no server paths in the API
        relative = source = file.relative_to(root).as_posix()
        groups = self.policy.groups_for(relative)
        sidecar = file.with_name(file.name + ".meta")  # url/title for crawled PDFs
        extra = sidecar.read_bytes() if sidecar.exists() else b""
        service = self.services.service_for(relative)
        content_hash = hashlib.sha256(
            file.read_bytes() + extra
            + json.dumps([groups, service, self.chunk_size, self.chunk_overlap, self.model_id, 2]).encode()
        ).hexdigest()
        existing = self.store.get_document(source)
        if existing and existing["content_hash"] == content_hash and existing["status"] == "indexed":
            return "unchanged"

        doc = {"id": hashlib.sha1(source.encode()).hexdigest()[:16], "source": source, "title": file.stem,
               "doc_type": file.suffix.lstrip(".").lower(), "content_hash": content_hash, "allowed_groups": groups,
               "service": service, "url": None, "source_updated": None}
        try:
            pages, meta = _load(file, sidecar)
            doc["title"] = meta.get("title") or _title(pages, file)
            doc["url"], doc["source_updated"] = meta.get("url"), meta.get("updated")
            doc["service"] = meta.get("service") or service
            chunks = splitter(self.chunk_size, self.chunk_overlap).split_documents(pages)
            chunks = [c for c in chunks if c.page_content.strip()]
            # Contextual header: embedding "title + chunk" helps chunks that never name their topic.
            vectors = self._embed([f"Document: {doc['title']}\n\n{c.page_content}" for c in chunks])
            base_meta = {"file_name": relative, "title": doc["title"], "service": doc["service"],
                         **({"url": doc["url"]} if doc["url"] else {}),
                         **({"updated": doc["source_updated"]} if doc["source_updated"] else {})}
            records = [
                ChunkRecord(id=f"{doc['id']}:{content_hash[:8]}:{i}", chunk_index=i, content=c.page_content,
                            metadata={**base_meta, **({"page": c.metadata["page"]} if "page" in c.metadata else {})},
                            embedding=v)
                for i, (c, v) in enumerate(zip(chunks, vectors))
            ]
            self.store.replace_document(doc, records)
            log.info("indexed", extra={"source": relative, "chunks": len(records), "groups": groups})
            return "updated" if existing else "added"
        except Exception as e:  # one bad file must not stop the whole sync
            log.exception("ingest failed", extra={"source": relative})
            self.store.mark_failed(doc, f"{type(e).__name__}: {e}")
            return "failed"

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            for attempt in range(3):
                try:
                    vectors.extend(self.embeddings.embed_documents(batch))
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)
        return vectors


def _load(file: Path, sidecar: Path) -> tuple[list[Document], dict]:
    """Load a file; Markdown front matter or a .meta sidecar supplies url/title/updated/service.
    Text is NFKC-normalized (full-width ASCII, half-width katakana) so keyword search matches reliably."""
    meta: dict = {}
    pages = load_file(file)
    if file.suffix.lower() == ".md" and pages:
        meta, body = split_front_matter(pages[0].page_content)
        pages[0].page_content = body
    if sidecar.exists():
        meta = {**json.loads(sidecar.read_text(encoding="utf-8")), **meta}
    for p in pages:
        p.page_content = unicodedata.normalize("NFKC", p.page_content)
    return pages, meta


def _title(pages, file: Path) -> str:
    for line in (pages[0].page_content if pages else "").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return file.stem.replace("-", " ").replace("_", " ").title()
