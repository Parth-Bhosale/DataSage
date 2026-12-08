"""PostgreSQL connection helpers and idempotent startup maintenance."""

from __future__ import annotations

import logging
from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from . import config

logger = logging.getLogger("datasage.db")

# Tables whose identity columns the seed script fills with explicit IDs.
IDENTITY_COLUMNS = [
    ("user_account", "user_id"),
    ("collection", "collection_id"),
    ("document", "document_id"),
    ("document_version", "version_id"),
    ("document_chunk", "chunk_id"),
    ("evaluation_case", "case_id"),
    ("search_query", "query_id"),
    ("retrieval_run", "run_id"),
    ("generated_answer", "answer_id"),
]

INDEX_DDL = [
    "CREATE INDEX IF NOT EXISTS document_chunk_search_vector_gin "
    "ON datasage.document_chunk USING gin (search_vector)",
    "CREATE INDEX IF NOT EXISTS document_chunk_embedding_hnsw "
    "ON datasage.document_chunk USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX IF NOT EXISTS document_chunk_version_idx ON datasage.document_chunk (version_id)",
    "CREATE INDEX IF NOT EXISTS document_version_document_idx "
    "ON datasage.document_version (document_id, version_no DESC)",
    "CREATE INDEX IF NOT EXISTS document_collection_idx ON datasage.document (collection_id)",
]


@contextmanager
def connect():
    """One short-lived connection per request; commits on success, rolls back on error."""
    with psycopg.connect(**config.db_params(), connect_timeout=5, row_factory=dict_row) as conn:
        yield conn


def vector_literal(values) -> str:
    """pgvector's text input format, passed as a bound parameter and cast with ::vector."""
    return "[" + ",".join(f"{float(v):.7g}" for v in values) + "]"


def sync_identity_sequences(conn) -> None:
    """Move identity sequences past explicitly inserted IDs (seed data).

    Without this, the first INSERT that relies on the identity default
    collides with seeded row 1.
    """
    for table, column in IDENTITY_COLUMNS:
        seq = conn.execute(
            "SELECT pg_get_serial_sequence(%s, %s) AS seq", (f"datasage.{table}", column)
        ).fetchone()["seq"]
        if not seq:
            continue
        conn.execute(
            f"""
            SELECT setval(%s::regclass, m.max_id)
            FROM (SELECT MAX({column}) AS max_id FROM datasage.{table}) AS m
            WHERE m.max_id IS NOT NULL
              AND m.max_id >= (SELECT last_value FROM {seq})
            """,
            (seq,),
        )


def ensure_indexes(conn) -> None:
    for ddl in INDEX_DDL:
        conn.execute(ddl)


def startup_maintenance() -> None:
    try:
        with connect() as conn:
            sync_identity_sequences(conn)
            ensure_indexes(conn)
        logger.info("Database maintenance done: identity sequences synced, indexes present.")
    except psycopg.Error as exc:
        logger.warning("Startup maintenance skipped (database unavailable?): %s", exc)


# The model behind the stored embeddings is recorded as a comment on the
# embedding column, so mixed or stale vectors can be detected without adding
# a table to the 12-table schema.
EMBEDDING_TAG_PREFIX = "datasage-embedding-model="


def stored_embedding_tag(conn) -> str | None:
    row = conn.execute(
        "SELECT col_description('datasage.document_chunk'::regclass, a.attnum) AS comment "
        "FROM pg_attribute AS a "
        "WHERE a.attrelid = 'datasage.document_chunk'::regclass AND a.attname = 'embedding'"
    ).fetchone()
    comment = (row or {}).get("comment") or ""
    if comment.startswith(EMBEDDING_TAG_PREFIX):
        return comment[len(EMBEDDING_TAG_PREFIX):]
    return None


def set_stored_embedding_tag(conn, tag: str) -> None:
    # COMMENT does not accept bind parameters; quote the literal safely.
    literal = sql.Literal(EMBEDDING_TAG_PREFIX + tag)
    conn.execute(sql.SQL("COMMENT ON COLUMN datasage.document_chunk.embedding IS {}").format(literal))
