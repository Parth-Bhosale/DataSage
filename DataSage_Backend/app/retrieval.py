"""Keyword, vector and hybrid retrieval in PostgreSQL.

Every strategy searches only the newest *parsed* version of each document in
the requested collection. The scoping is in SQL, never applied afterwards.

- keyword : full-text search over document_chunk.search_vector (GIN index).
            The question's stemmed lexemes are OR-ed, so a natural-language
            question matches passages containing any of its terms, and
            ts_rank_cd ranks passages that cover more of them higher.
- vector  : cosine distance (<=>) between the query embedding and
            document_chunk.embedding. index_mode 'exact' disables index scans
            so every embedding is compared; 'hnsw' allows the HNSW index.
- hybrid  : Reciprocal Rank Fusion of the keyword and vector rankings,
            score = sum over lists of 1 / (60 + rank), computed in one SQL query.
"""

from __future__ import annotations

from time import perf_counter

from . import db

RRF_K = 60
CANDIDATES_PER_LIST = 50  # how deep each list is read before fusion

NEWEST = """
newest AS (
    SELECT DISTINCT ON (document_id) document_id, version_id, parse_status
    FROM datasage.document_version
    ORDER BY document_id, version_no DESC
)"""

TSQUERY = """
q AS (
    SELECT to_tsquery('simple', COALESCE(string_agg(quote_literal(lexeme), ' | '), '')) AS tsq
    FROM unnest(tsvector_to_array(to_tsvector('english', %(question)s))) AS lexeme
)"""

SCOPE = """
    FROM datasage.document_chunk AS ch
    JOIN newest AS v ON ch.version_id = v.version_id
    JOIN datasage.document AS d ON d.document_id = v.document_id
    WHERE d.collection_id = %(collection_id)s
      AND v.parse_status = 'parsed'"""

HIT_COLUMNS = """ch.chunk_id, d.document_id, d.title AS document_title, ch.chunk_index,
           ch.content, ch.page_start, ch.page_end"""

KEYWORD_SQL = f"""
WITH {NEWEST}, {TSQUERY}
SELECT {HIT_COLUMNS},
       ts_rank_cd(ch.search_vector, q.tsq)::float8 AS score
FROM datasage.document_chunk AS ch
JOIN newest AS v ON ch.version_id = v.version_id
JOIN datasage.document AS d ON d.document_id = v.document_id
CROSS JOIN q
WHERE d.collection_id = %(collection_id)s
  AND v.parse_status = 'parsed'
  AND ch.search_vector @@ q.tsq
ORDER BY score DESC, ch.chunk_id
LIMIT %(top_k)s
"""

# ORDER BY must be the bare distance expression for the HNSW index to apply.
VECTOR_SQL = f"""
WITH {NEWEST}
SELECT * FROM (
    SELECT {HIT_COLUMNS},
           (1 - (ch.embedding <=> %(embedding)s::vector))::float8 AS score
    {SCOPE}
    ORDER BY ch.embedding <=> %(embedding)s::vector
    LIMIT %(top_k)s
) AS nearest
ORDER BY score DESC, chunk_id
"""

HYBRID_SQL = f"""
WITH {NEWEST}, {TSQUERY},
kw AS (
    SELECT chunk_id, ROW_NUMBER() OVER (ORDER BY score DESC, chunk_id) AS r
    FROM (
        SELECT ch.chunk_id, ts_rank_cd(ch.search_vector, q.tsq) AS score
        FROM datasage.document_chunk AS ch
        JOIN newest AS v ON ch.version_id = v.version_id
        JOIN datasage.document AS d ON d.document_id = v.document_id
        CROSS JOIN q
        WHERE d.collection_id = %(collection_id)s
          AND v.parse_status = 'parsed'
          AND ch.search_vector @@ q.tsq
        ORDER BY score DESC, ch.chunk_id
        LIMIT %(candidates)s
    ) AS s
),
vec AS (
    SELECT chunk_id, ROW_NUMBER() OVER (ORDER BY dist, chunk_id) AS r
    FROM (
        SELECT ch.chunk_id, ch.embedding <=> %(embedding)s::vector AS dist
        {SCOPE}
        ORDER BY ch.embedding <=> %(embedding)s::vector
        LIMIT %(candidates)s
    ) AS s
),
fused AS (
    SELECT chunk_id,
           kw.r AS keyword_rank,
           vec.r AS vector_rank,
           COALESCE(1.0 / (%(rrf_k)s + kw.r), 0) + COALESCE(1.0 / (%(rrf_k)s + vec.r), 0) AS score
    FROM kw FULL OUTER JOIN vec USING (chunk_id)
)
SELECT ch.chunk_id, d.document_id, d.title AS document_title, ch.chunk_index,
       ch.content, ch.page_start, ch.page_end,
       f.score::float8 AS score, f.keyword_rank::integer, f.vector_rank::integer
FROM fused AS f
JOIN datasage.document_chunk AS ch ON ch.chunk_id = f.chunk_id
JOIN datasage.document_version AS dv ON dv.version_id = ch.version_id
JOIN datasage.document AS d ON d.document_id = dv.document_id
ORDER BY f.score DESC, f.chunk_id
LIMIT %(top_k)s
"""

SQL_BY_STRATEGY = {"keyword": KEYWORD_SQL, "vector": VECTOR_SQL, "hybrid": HYBRID_SQL}


class RetrievalError(RuntimeError):
    pass


def index_exists(conn, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"datasage.{name}",)).fetchone()["ok"]


def resolve_index_mode(conn, strategy: str, vector_index: str) -> str:
    """Map a strategy plus 'exact'/'hnsw' to retrieval_run.index_mode."""
    gin = index_exists(conn, "document_chunk_search_vector_gin")
    if vector_index == "hnsw" and not index_exists(conn, "document_chunk_embedding_hnsw"):
        raise RetrievalError("The HNSW index does not exist. Restart the backend or run Database/DataSage_Indexes.sql.")
    if strategy == "keyword":
        return "gin" if gin else "none"
    if strategy == "vector":
        return vector_index
    return f"gin_{vector_index}"


def _apply_planner_settings(conn, vector_index: str) -> None:
    if vector_index == "exact":
        # HNSW is used through plain index scans; GIN uses bitmap scans and is unaffected.
        conn.execute("SET LOCAL enable_indexscan = off")
    else:
        conn.execute("SET LOCAL enable_indexscan = on")
        conn.execute("SET LOCAL hnsw.ef_search = 100")
        # Keep scanning the graph until enough rows pass the collection filter.
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")


def _params(question: str, collection_id: int, top_k: int, embedding: list[float] | None) -> dict:
    return {
        "question": question,
        "collection_id": collection_id,
        "top_k": top_k,
        "candidates": max(CANDIDATES_PER_LIST, top_k),
        "rrf_k": RRF_K,
        "embedding": db.vector_literal(embedding) if embedding is not None else None,
    }


def retrieve(conn, strategy: str, question: str, collection_id: int, top_k: int,
             embedding: list[float] | None, vector_index: str = "exact") -> tuple[list[dict], float]:
    """Run one retrieval and return (hits, sql_latency_ms). Hits carry 1-based 'rank'."""
    if strategy not in SQL_BY_STRATEGY:
        raise RetrievalError(f"Unknown strategy {strategy!r}.")
    if strategy != "keyword" and embedding is None:
        raise RetrievalError("A query embedding is required for vector and hybrid search.")
    if strategy != "keyword":
        _apply_planner_settings(conn, vector_index)
    started = perf_counter()
    hits = conn.execute(SQL_BY_STRATEGY[strategy], _params(question, collection_id, top_k, embedding)).fetchall()
    latency_ms = round((perf_counter() - started) * 1000, 3)
    if strategy != "keyword":
        conn.execute("RESET enable_indexscan")
    for rank, hit in enumerate(hits, start=1):
        hit["rank"] = rank
    return hits, latency_ms


def explain(conn, strategy: str, question: str, collection_id: int, top_k: int,
            embedding: list[float] | None, vector_index: str = "exact") -> list[str]:
    """EXPLAIN (ANALYZE, BUFFERS) for the exact SQL that retrieve() runs."""
    if strategy != "keyword":
        _apply_planner_settings(conn, vector_index)
    rows = conn.execute(
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + SQL_BY_STRATEGY[strategy],
        _params(question, collection_id, top_k, embedding),
    ).fetchall()
    return [next(iter(r.values())) for r in rows]


def log_run(conn, query_id: int, strategy: str, index_mode: str, top_k: int,
            latency_ms: float, hits: list[dict]) -> int:
    run_id = conn.execute(
        """
        INSERT INTO datasage.retrieval_run (query_id, strategy, index_mode, top_k, latency_ms)
        VALUES (%s, %s, %s, %s, %s) RETURNING run_id
        """,
        (query_id, strategy, index_mode, top_k, latency_ms),
    ).fetchone()["run_id"]
    if hits:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO datasage.retrieval_hit (run_id, chunk_id, rank, score) VALUES (%s, %s, %s, %s)",
                [(run_id, h["chunk_id"], h["rank"], h["score"]) for h in hits],
            )
    return run_id


def log_query(conn, user_id: int, collection_id: int, question: str, evaluation_case_id: int | None = None) -> int:
    return conn.execute(
        """
        INSERT INTO datasage.search_query (user_id, collection_id, evaluation_case_id, question)
        VALUES (%s, %s, %s, %s) RETURNING query_id
        """,
        (user_id, collection_id, evaluation_case_id, question),
    ).fetchone()["query_id"]
