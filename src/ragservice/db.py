"""Connection pool + idempotent schema migration."""
from __future__ import annotations

import logging
import re

import psycopg
from pgvector.psycopg import register_vector
from psycopg import Connection
from psycopg_pool import ConnectionPool

SCHEMA_VERSION = "2"
log = logging.getLogger("ragservice.db")


def _configure(conn: Connection) -> None:
    register_vector(conn)


def create_pool(database_url: str, max_size: int = 10) -> ConnectionPool:
    # make sure the extension exists before the pool registers the vector type
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    return ConnectionPool(database_url, min_size=1, max_size=max_size, configure=_configure, open=True)


def migrate(pool: ConnectionPool, embedding_dim: int, fts_config: str) -> None:
    if not re.fullmatch(r"[a-z_]+", fts_config):
        raise ValueError("invalid fts_config")
    with pool.connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_meta (key text PRIMARY KEY, value text NOT NULL)""")
        row = conn.execute("SELECT value FROM schema_meta WHERE key = 'embedding_dim'").fetchone()
        if row and int(row[0]) != embedding_dim:
            raise RuntimeError(
                f"Database was built with embedding_dim={row[0]} but EMBEDDING_DIM={embedding_dim}. "
                "Changing the embedding model needs a re-index into a new database.")
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS documents (
                id             text PRIMARY KEY,
                source         text UNIQUE NOT NULL,
                title          text,
                doc_type       text,
                content_hash   text NOT NULL,
                allowed_groups text[] NOT NULL,
                status         text NOT NULL DEFAULT 'indexed',
                chunk_count    int  NOT NULL DEFAULT 0,
                error          text,
                created_at     timestamptz NOT NULL DEFAULT now(),
                updated_at     timestamptz NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id             text PRIMARY KEY,
                document_id    text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_index    int  NOT NULL,
                content        text NOT NULL,
                metadata       jsonb NOT NULL DEFAULT '{{}}',
                allowed_groups text[] NOT NULL,
                embedding      vector({embedding_dim}) NOT NULL,
                tsv            tsvector GENERATED ALWAYS AS (to_tsvector('{fts_config}', content)) STORED
            );
            CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
            CREATE INDEX IF NOT EXISTS chunks_tsv_gin       ON chunks USING gin (tsv);
            CREATE INDEX IF NOT EXISTS chunks_groups_gin    ON chunks USING gin (allowed_groups);
            CREATE INDEX IF NOT EXISTS chunks_document      ON chunks (document_id);

            CREATE TABLE IF NOT EXISTS query_log (
                id               uuid PRIMARY KEY,
                created_at       timestamptz NOT NULL DEFAULT now(),
                user_name        text NOT NULL,
                question         text NOT NULL,
                answer           text,
                sources          jsonb,
                latency_ms       int,
                input_tokens     int,
                output_tokens    int,
                cost_usd         numeric(12, 6),
                status           text NOT NULL,
                cached           boolean NOT NULL DEFAULT false,
                feedback         smallint,
                feedback_comment text
            );
            CREATE INDEX IF NOT EXISTS query_log_created ON query_log (created_at DESC);

            CREATE TABLE IF NOT EXISTS ingest_jobs (
                id          uuid PRIMARY KEY,
                created_at  timestamptz NOT NULL DEFAULT now(),
                finished_at timestamptz,
                status      text NOT NULL,
                requested_by text,
                stats       jsonb,
                error       text
            );
        """)
        # v2: source URL, service tag and source date (for web pages); service filter
        conn.execute("""
            ALTER TABLE documents ADD COLUMN IF NOT EXISTS url text;
            ALTER TABLE documents ADD COLUMN IF NOT EXISTS service text NOT NULL DEFAULT 'general';
            ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_updated text;
            ALTER TABLE chunks    ADD COLUMN IF NOT EXISTS service text NOT NULL DEFAULT 'general';
            CREATE INDEX IF NOT EXISTS chunks_service ON chunks (service);
        """)
        # Japanese keyword search: pg_bigm makes `lower(content) LIKE '%term%'` use an index.
        # Without the extension the same query still works (sequential scan), which is fine for small indexes.
        try:
            with conn.transaction():
                conn.execute("CREATE EXTENSION IF NOT EXISTS pg_bigm")
                conn.execute("CREATE INDEX IF NOT EXISTS chunks_content_bigm ON chunks USING gin (lower(content) gin_bigm_ops)")
        except psycopg.Error as e:
            log.warning("pg_bigm not available, n-gram keyword search runs without an index: %s", e.diag.message_primary)
        conn.execute("""
            UPDATE schema_meta SET value = %s WHERE key = 'schema_version'""", (SCHEMA_VERSION,))
        conn.execute("""
            INSERT INTO schema_meta (key, value) VALUES
                ('schema_version', %s), ('embedding_dim', %s), ('index_version', '0')
            ON CONFLICT (key) DO NOTHING""", (SCHEMA_VERSION, str(embedding_dim)))


def index_version(pool: ConnectionPool) -> int:
    with pool.connection() as conn:
        return int(conn.execute("SELECT value FROM schema_meta WHERE key = 'index_version'").fetchone()[0])


def bump_index_version(conn: Connection) -> None:
    conn.execute("UPDATE schema_meta SET value = (value::int + 1)::text WHERE key = 'index_version'")
