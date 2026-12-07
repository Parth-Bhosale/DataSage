"""DataSage FastAPI backend — first live PostgreSQL integration.

Current scope:
- Read collections, latest document versions and chunk previews
- Read previous search runs and evaluation data
- Execute and log real PostgreSQL full-text keyword searches

Vector/hybrid retrieval and LLM answers are intentionally not implemented yet.
This service expects the pre-existing `datasage` schema from the provided SQL.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from time import perf_counter
from typing import Literal

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from psycopg.rows import dict_row

load_dotenv()
logger = logging.getLogger("datasage.api")
logging.basicConfig(level=logging.INFO)

app = FastAPI(
    title="DataSage API",
    version="0.1.0",
    description="First live PostgreSQL backend for the DataSage 12-table project.",
)

# Explicit origins are important because React and FastAPI use different ports.
origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@contextmanager
def db_connection():
    """Open one short-lived connection per request; commit or roll back on exit."""
    with psycopg.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "datasage"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        connect_timeout=5,
        row_factory=dict_row,
    ) as conn:
        yield conn


@app.exception_handler(psycopg.Error)
async def database_exception_handler(_request, exc: psycopg.Error):
    # Do not expose DB credentials or raw SQL errors to the browser.
    logger.exception("PostgreSQL operation failed: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database operation failed. Check that PostgreSQL is running and the datasage schema exists."},
    )


class SearchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    collection_id: int = Field(gt=0)
    strategy: Literal["keyword", "vector", "hybrid"] = "keyword"
    top_k: int = Field(default=3, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def nonblank_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Please enter a question.")
        return value


@app.get("/")
def home():
    return {"service": "DataSage API", "docs": "/docs", "status": "running"}


@app.get("/api/health")
def health():
    """A successful response confirms a real connection to the selected DB."""
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT current_database() AS database,
                   current_setting('server_version') AS postgres_version,
                   EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') AS vector_enabled,
                   to_regclass('datasage.document') IS NOT NULL AS datasage_schema_present
            """
        ).fetchone()
    return {"status": "ok", **row}


@app.get("/api/collections")
def get_collections():
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT c.collection_id, c.name, c.description,
                   COUNT(d.document_id)::integer AS count
            FROM datasage.collection AS c
            LEFT JOIN datasage.document AS d ON d.collection_id = c.collection_id
            GROUP BY c.collection_id
            ORDER BY c.collection_id
            """
        ).fetchall()
    return {"collections": rows}


@app.get("/api/documents")
def get_documents():
    """Show each document's most recent version and up to 8 passage previews.

    This is intentionally a small-library endpoint, not an unrestricted export.
    """
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT d.document_id, d.collection_id, d.title, d.source_url, d.uploaded_at,
                   v.version_id, v.version_no, v.parse_status,
                   (SELECT COUNT(*)::integer FROM datasage.document_chunk AS dc
                    WHERE dc.version_id = v.version_id) AS chunk_count
            FROM datasage.document AS d
            LEFT JOIN LATERAL (
                SELECT dv.version_id, dv.version_no, dv.parse_status
                FROM datasage.document_version AS dv
                WHERE dv.document_id = d.document_id
                ORDER BY dv.version_no DESC
                LIMIT 1
            ) AS v ON TRUE
            ORDER BY d.document_id
            LIMIT 100
            """
        ).fetchall()

        version_ids = [row["version_id"] for row in rows if row["version_id"] is not None]
        chunks = []
        if version_ids:
            chunks = conn.execute(
                """
                SELECT version_id, chunk_id, chunk_index, content, page_start, page_end
                FROM (
                    SELECT dc.version_id, dc.chunk_id, dc.chunk_index, dc.content,
                           dc.page_start, dc.page_end,
                           ROW_NUMBER() OVER (
                               PARTITION BY dc.version_id ORDER BY dc.chunk_index
                           ) AS preview_rank
                    FROM datasage.document_chunk AS dc
                    WHERE dc.version_id = ANY(%s::bigint[])
                ) AS ranked_chunks
                WHERE preview_rank <= 8
                ORDER BY version_id, chunk_index
                """,
                (version_ids,),
            ).fetchall()

    chunks_by_version = {}
    for chunk in chunks:
        version_id = chunk.pop("version_id")
        chunks_by_version.setdefault(version_id, []).append(chunk)
    for doc in rows:
        doc["chunks"] = chunks_by_version.get(doc["version_id"], [])
        doc.pop("version_id", None)
    return {"documents": rows}


@app.get("/api/history")
def get_history():
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT query_id, question, requested_at
            FROM datasage.search_query
            ORDER BY requested_at DESC, query_id DESC
            LIMIT 100
            """
        ).fetchall()
        ids = [row["query_id"] for row in rows]
        runs = []
        if ids:
            runs = conn.execute(
                """
                SELECT run_id, query_id, strategy, index_mode, top_k, latency_ms
                FROM datasage.retrieval_run
                WHERE query_id = ANY(%s::bigint[])
                ORDER BY executed_at DESC, run_id DESC
                """,
                (ids,),
            ).fetchall()
    by_query = {q["query_id"]: q for q in rows}
    for q in rows:
        q["runs"] = []
    for r in runs:
        by_query[r.pop("query_id")]["runs"].append(r)
    return {"history": rows}


@app.get("/api/analytics")
def get_analytics():
    with db_connection() as conn:
        summary = conn.execute(
            """
            SELECT
                (SELECT COUNT(*)::integer FROM datasage.document) AS documents,
                (SELECT COUNT(*)::integer FROM datasage.document_chunk) AS chunks,
                (SELECT COUNT(*)::integer FROM datasage.search_query) AS questions,
                (SELECT COUNT(*)::integer FROM datasage.retrieval_run) AS runs
            """
        ).fetchone()
        latencies = conn.execute(
            """
            SELECT strategy, index_mode, latency_ms
            FROM datasage.retrieval_run
            ORDER BY executed_at DESC, run_id DESC
            LIMIT 24
            """
        ).fetchall()
        evaluation = conn.execute(
            """
            SELECT e.case_id, e.question, e.category, l.chunk_id, l.relevance_grade
            FROM datasage.evaluation_case AS e
            JOIN datasage.relevance_label AS l ON l.case_id = e.case_id
            ORDER BY e.case_id, l.chunk_id
            LIMIT 100
            """
        ).fetchall()
    return {
        "summary": summary,
        "latencies": latencies,
        "evaluation": evaluation,
        "note": "Data includes original synthetic seed rows; their stored latencies are placeholders, not measured benchmarks.",
    }


@app.post("/api/search")
def search(payload: SearchRequest):
    """Execute a *real SQL keyword search* and persist query/run/hits.

    Vector and hybrid are deliberately disabled until real query embeddings
    are available. The 384-D demo vectors are synthetic and unsuitable for
    meaningful query-time semantic retrieval.
    """
    if payload.strategy != "keyword":
        raise HTTPException(
            status_code=501,
            detail=f"{payload.strategy.title()} search is not implemented yet. Real document and query embeddings are required.",
        )

    with db_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM datasage.collection WHERE collection_id = %s",
            (payload.collection_id,),
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Collection not found.")

        started = perf_counter()
        # Only latest *parsed* versions are considered. Collection scoping is
        # applied in SQL, rather than filtering the result in the browser.
        hits = conn.execute(
            """
            WITH newest AS (
                SELECT DISTINCT ON (document_id)
                       document_id, version_id, parse_status
                FROM datasage.document_version
                ORDER BY document_id, version_no DESC
            )
            SELECT ch.chunk_id, d.document_id, d.title AS document_title,
                   ch.content, ch.page_start, ch.page_end,
                   ts_rank_cd(ch.search_vector,
                       websearch_to_tsquery('english', %s))::float8 AS score
            FROM datasage.document_chunk AS ch
            JOIN newest AS v ON ch.version_id = v.version_id
            JOIN datasage.document AS d ON d.document_id = v.document_id
            WHERE d.collection_id = %s
              AND v.parse_status = 'parsed'
              AND ch.search_vector @@ websearch_to_tsquery('english', %s)
            ORDER BY score DESC, ch.chunk_id
            LIMIT %s
            """,
            (payload.question, payload.collection_id, payload.question, payload.top_k),
        ).fetchall()
        latency_ms = round((perf_counter() - started) * 1000, 3)

        # The seed script creates user_account.user_id=1. Authentication and
        # per-user sessions are a later milestone, not implemented here.
        default_user_id = int(os.getenv("DEMO_USER_ID", "1"))
        query_id = conn.execute(
            """
            INSERT INTO datasage.search_query (user_id, collection_id, question)
            VALUES (%s, %s, %s) RETURNING query_id
            """,
            (default_user_id, payload.collection_id, payload.question),
        ).fetchone()["query_id"]
        run_id = conn.execute(
            """
            INSERT INTO datasage.retrieval_run
                (query_id, strategy, index_mode, top_k, latency_ms)
            VALUES (%s, 'keyword', 'gin', %s, %s) RETURNING run_id
            """,
            (query_id, payload.top_k, latency_ms),
        ).fetchone()["run_id"]
        for position, hit in enumerate(hits, start=1):
            hit["rank"] = position
            conn.execute(
                """
                INSERT INTO datasage.retrieval_hit (run_id, chunk_id, rank, score)
                VALUES (%s, %s, %s, %s)
                """,
                (run_id, hit["chunk_id"], position, hit["score"]),
            )

    return {
        "query_id": query_id,
        "run_id": run_id,
        "strategy": "keyword",
        "index_mode": "gin",  # GIN index exists; planner may choose seq scan on tiny datasets.
        "top_k": payload.top_k,
        "latency_ms": latency_ms,
        "hits": hits,
        "answer": {
            "text": hits[0]["content"],
            "model_name": "extractive-preview",  # Not AI-generated.
        } if hits else None,
        "note": "Live PostgreSQL full-text search. The top passage is shown verbatim; AI answer generation is not implemented yet.",
    }
