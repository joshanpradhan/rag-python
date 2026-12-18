"""PostgreSQL + pgvector storage. Access control is applied inside every SQL query,
so a user can never retrieve a chunk from a document their groups cannot see."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ragservice.db import bump_index_version
from ragservice.textproc import keyword_terms

ALL_GROUPS = "*"  # admins: no filter


@dataclass
class ChunkRecord:
    id: str
    chunk_index: int
    content: str
    metadata: dict
    embedding: list[float]


@dataclass
class Hit:
    id: str
    document_id: str
    source: str
    title: str | None
    content: str
    metadata: dict
    vector_score: float = 0.0
    keyword_score: float = 0.0
    score: float = 0.0  # fused score
    extra: dict = field(default_factory=dict)


def _acl(groups: list[str], services: list[str] | None = None) -> tuple[str, list[Any]]:
    """WHERE clause for access control (always) and the optional service filter."""
    clauses, params = [], []
    if ALL_GROUPS not in groups:
        clauses.append("c.allowed_groups && %s::text[]")
        params.append(groups)
    if services:
        clauses.append("c.service = ANY(%s::text[])")
        params.append(services)
    return (" AND ".join(clauses) or "TRUE"), params


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + escaped.replace("?", "_") + "%"  # '?' in a term = any one character (okurigana)


def _term_condition(column: str, term: str) -> tuple[str, list]:
    """SQL that is true when `column` contains the term. Short latin terms must be whole words
    ('os' must not match 'postgresql'); the LIKE keeps the pg_bigm index usable, the regex filters."""
    sql, params = f"lower({column}) LIKE %s", [_like(term)]
    if term.isascii() and term.replace("?", "").isalnum() and len(term) <= 4:
        sql += f" AND lower({column}) ~ %s"
        params.append(f"(^|[^a-z0-9]){re.escape(term)}([^a-z0-9]|$)")
    return f"({sql})", params


class PgStore:
    def __init__(self, pool: ConnectionPool, fts_config: str = "english", keyword_mode: str = "ngram"):
        if keyword_mode not in ("ngram", "fts"):
            raise ValueError("KEYWORD_SEARCH must be 'ngram' or 'fts'")
        self.pool = pool
        self.fts = fts_config
        self.keyword_mode = keyword_mode

    # ------------------------------------------------------------------ documents
    def get_document(self, source: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT id, content_hash, allowed_groups, status FROM documents WHERE source = %s", (source,)
            ).fetchone()
        return dict(zip(("id", "content_hash", "allowed_groups", "status"), row)) if row else None

    def replace_document(self, doc: dict, chunks: list[ChunkRecord]) -> None:
        """Swap a document's chunks atomically: readers see the old or the new version, never half."""
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("""
                INSERT INTO documents (id, source, title, doc_type, content_hash, allowed_groups, status, chunk_count,
                                       error, url, service, source_updated)
                VALUES (%(id)s, %(source)s, %(title)s, %(doc_type)s, %(content_hash)s, %(allowed_groups)s, 'indexed', %(n)s,
                        NULL, %(url)s, %(service)s, %(source_updated)s)
                ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, doc_type = EXCLUDED.doc_type,
                    content_hash = EXCLUDED.content_hash, allowed_groups = EXCLUDED.allowed_groups,
                    status = 'indexed', chunk_count = EXCLUDED.chunk_count, error = NULL, url = EXCLUDED.url,
                    service = EXCLUDED.service, source_updated = EXCLUDED.source_updated, updated_at = now()
            """, {"url": None, "service": "general", "source_updated": None, **doc, "n": len(chunks)})
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc["id"],))
            with conn.cursor() as cur:
                cur.executemany("""
                    INSERT INTO chunks (id, document_id, chunk_index, content, metadata, allowed_groups, embedding, service)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, [(c.id, doc["id"], c.chunk_index, c.content, Jsonb(c.metadata), doc["allowed_groups"], c.embedding,
                       doc.get("service", "general")) for c in chunks])
            bump_index_version(conn)

    def mark_failed(self, doc: dict, error: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("""
                INSERT INTO documents (id, source, title, doc_type, content_hash, allowed_groups, status, error)
                VALUES (%(id)s, %(source)s, %(title)s, %(doc_type)s, '', %(allowed_groups)s, 'failed', %(error)s)
                ON CONFLICT (id) DO UPDATE SET status = 'failed', error = EXCLUDED.error, updated_at = now()
            """, {**doc, "error": error[:2000]})

    def delete_document(self, document_id: str) -> bool:
        with self.pool.connection() as conn, conn.transaction():
            deleted = conn.execute("DELETE FROM documents WHERE id = %s", (document_id,)).rowcount
            if deleted:
                bump_index_version(conn)
        return bool(deleted)

    def delete_missing(self, keep_sources: set[str]) -> int:
        """Remove documents that were deleted from the data folder (sources are paths relative to it)."""
        with self.pool.connection() as conn, conn.transaction():
            rows = conn.execute("SELECT id, source FROM documents").fetchall()
            gone = [r[0] for r in rows if r[1] not in keep_sources]
            if gone:
                conn.execute("DELETE FROM documents WHERE id = ANY(%s)", (gone,))
                bump_index_version(conn)
        return len(gone)

    def list_documents(self) -> list[dict]:
        cols = ("id", "source", "title", "doc_type", "allowed_groups", "status", "chunk_count", "error", "updated_at",
                "url", "service", "source_updated")
        with self.pool.connection() as conn:
            rows = conn.execute(f"SELECT {', '.join(cols)} FROM documents ORDER BY source").fetchall()
        return [dict(zip(cols, r)) for r in rows]

    # ------------------------------------------------------------------ search
    def vector_search(self, embedding: list[float], groups: list[str], limit: int,
                      services: list[str] | None = None) -> list[Hit]:
        acl, params = _acl(groups, services)
        with self.pool.connection() as conn, conn.transaction():
            # HNSW filters after the index scan; a larger ef_search keeps enough rows after the ACL filter
            conn.execute("SET LOCAL hnsw.ef_search = 200")
            rows = conn.execute(f"""
                SELECT c.id, c.document_id, d.source, d.title, c.content, c.metadata,
                       1 - (c.embedding <=> %s::vector) AS score
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE {acl}
                ORDER BY c.embedding <=> %s::vector
                LIMIT %s
            """, [embedding, *params, embedding, limit]).fetchall()
        return [Hit(*r[:6], vector_score=float(r[6])) for r in rows]

    def keyword_search(self, query: str, groups: list[str], limit: int,
                       services: list[str] | None = None) -> list[Hit]:
        if self.keyword_mode == "fts":
            return self._fts_search(query, groups, limit, services)
        return self._ngram_search(query, groups, limit, services)

    def _ngram_search(self, query: str, groups: list[str], limit: int, services: list[str] | None) -> list[Hit]:
        """Substring (n-gram) search that works for Japanese, which has no spaces between words.
        Each query term scores idf * length when the chunk contains it; pg_bigm indexes the LIKE."""
        terms = keyword_terms(query)
        if not terms:
            return []
        acl, params = _acl(groups, services)
        content = [_term_condition("c.content", t) for t in terms]
        titles = [_term_condition("d.title", t) for t in terms]
        with self.pool.connection() as conn:
            counts = conn.execute(
                "SELECT count(*), " + ", ".join(f"count(*) FILTER (WHERE {sql.replace('c.content', 'content')})"
                                                for sql, _ in content)
                + " FROM chunks", [p for _, ps in content for p in ps]).fetchone()
            total, dfs = counts[0] or 1, counts[1:]
            # idf * length: rare, long terms (解約届, win4) count more than common ones (vps)
            weighted = [(c, ti, math.log(1 + total / (df + 1)) * min(len(t.replace("?", "")), 6))
                        for c, ti, t, df in zip(content, titles, terms, dfs) if df]
            if not weighted:
                return []
            # a term in the page title counts half as much again: titles like 「FAQ・契約関連」 are strong signals
            score_sql = " + ".join(f"CASE WHEN {c[0]} THEN %s ELSE 0 END + CASE WHEN {ti[0]} THEN %s ELSE 0 END"
                                   for c, ti, _ in weighted)
            score_params = [x for c, ti, w in weighted for x in (*c[1], w, *ti[1], w * 0.5)]
            any_sql = " OR ".join(c[0] for c, _, _ in weighted)
            any_params = [p for c, _, _ in weighted for p in c[1]]
            rows = conn.execute(f"""
                SELECT c.id, c.document_id, d.source, d.title, c.content, c.metadata, ({score_sql}) AS score
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE ({any_sql}) AND {acl}
                ORDER BY score DESC, c.chunk_index
                LIMIT %s
            """, [*score_params, *any_params, *params, limit]).fetchall()
        best = sum(w * 1.5 for _, _, w in weighted) or 1.0
        return [Hit(*r[:6], keyword_score=float(r[6]) / best) for r in rows]

    def _fts_search(self, query: str, groups: list[str], limit: int, services: list[str] | None) -> list[Hit]:
        """Postgres full-text search (English etc.). Terms are OR-ed so long questions still match."""
        acl, params = _acl(groups, services)
        tsq = "to_tsquery(%s::regconfig, replace(plainto_tsquery(%s::regconfig, %s)::text, '&', '|'))"
        with self.pool.connection() as conn:
            rows = conn.execute(f"""
                SELECT c.id, c.document_id, d.source, d.title, c.content, c.metadata,
                       ts_rank_cd(c.tsv, q) AS score
                FROM chunks c JOIN documents d ON d.id = c.document_id, {tsq} AS q
                WHERE c.tsv @@ q AND {acl}
                ORDER BY score DESC
                LIMIT %s
            """, [self.fts, self.fts, query, *params, limit]).fetchall()
        return [Hit(*r[:6], keyword_score=float(r[6])) for r in rows]

    def services(self) -> dict[str, int]:
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT service, count(*) FROM documents WHERE status = 'indexed' GROUP BY service").fetchall()
        return {r[0]: r[1] for r in rows}

    def stats(self) -> dict:
        with self.pool.connection() as conn:
            docs, chunks = conn.execute(
                "SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM chunks)").fetchone()
        return {"documents": docs, "chunks": chunks}

    def ping(self) -> bool:
        with self.pool.connection() as conn:
            return conn.execute("SELECT 1").fetchone()[0] == 1
