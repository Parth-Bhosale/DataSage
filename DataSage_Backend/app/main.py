"""DataSage FastAPI backend.

- Library: collections, documents with versions and chunks, PDF/TXT/MD upload
- Retrieval: keyword (tsvector + GIN), vector (pgvector, exact or HNSW),
  hybrid (Reciprocal Rank Fusion in SQL); every search is logged to
  search_query / retrieval_run / retrieval_hit
- Answers: citation-grounded generation with OpenAI, Gemini or Claude,
  stored in generated_answer / answer_citation
- Evaluation: Recall@k, MRR and nDCG over evaluation_case / relevance_label,
  plus EXPLAIN ANALYZE for any search
- Settings: API keys for each LLM provider and the embedding model, kept on
  the server only

Expects the `datasage` schema from Database/DataSage_Create_Tables.sql.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Literal, Optional

import psycopg
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import answers, config, db, embeddings, evaluation, ingest, llm, retrieval

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("datasage.api")

Strategy = Literal["keyword", "vector", "hybrid"]
VectorIndex = Literal["exact", "hnsw"]
ProviderChoice = Literal["auto", "none", "openai", "gemini", "anthropic"]
LLMProvider = Literal["openai", "gemini", "anthropic"]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.startup_maintenance()
    if config.auto_reembed():
        try:
            with db.connect() as conn:
                state = embeddings.embedding_state(conn)
            if state["stale"]:
                logger.info("Stored embeddings (%s) do not match %s; re-embedding in the background.",
                            state["stored_model"] or "synthetic seed vectors", config.embedding_tag())
                embeddings.start_rebuild_in_background()
        except psycopg.Error as exc:
            logger.warning("Could not check embeddings at startup: %s", exc)
    yield


app = FastAPI(
    title="DataSage API",
    version="1.0.0",
    description="Document retrieval and citation-grounded answers over the DataSage 12-table PostgreSQL schema.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(psycopg.Error)
async def database_exception_handler(_request, exc: psycopg.Error):
    # Do not expose credentials or raw SQL errors to the browser.
    logger.exception("PostgreSQL operation failed: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database operation failed. Check that PostgreSQL is running and the datasage schema exists."},
    )


@app.exception_handler(embeddings.EmbeddingError)
async def embedding_exception_handler(_request, exc: embeddings.EmbeddingError):
    logger.warning("Embedding error: %s", exc)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class Question(BaseModel):
    question: str = Field(min_length=2, max_length=1500)

    @field_validator("question")
    @classmethod
    def nonblank_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Please enter a question.")
        return value


class SearchRequest(Question):
    collection_id: int = Field(gt=0)
    strategy: Strategy = "keyword"
    top_k: int = Field(default=3, ge=1, le=20)
    vector_index: VectorIndex = "exact"
    provider: Optional[ProviderChoice] = None  # None = server default (LLM_PROVIDER)
    model: Optional[str] = Field(default=None, max_length=200)


class ExplainRequest(Question):
    collection_id: int = Field(gt=0)
    strategy: Strategy = "keyword"
    top_k: int = Field(default=3, ge=1, le=20)
    vector_index: VectorIndex = "exact"


class EvaluateRequest(BaseModel):
    strategies: list[Strategy] = Field(default_factory=lambda: ["keyword", "vector", "hybrid"], min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)
    vector_index: VectorIndex = "exact"
    min_grade: int = Field(default=1, ge=1, le=3)
    log: bool = True


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)


class KeyUpdate(BaseModel):
    api_key: str = Field(min_length=8, max_length=500)
    model: Optional[str] = Field(default=None, max_length=200)
    persist: bool = True


class ModelUpdate(BaseModel):
    model: Optional[str] = Field(default=None, max_length=200)
    persist: bool = True


class LLMDefaultUpdate(BaseModel):
    default_provider: ProviderChoice
    persist: bool = True


class EmbeddingUpdate(BaseModel):
    provider: Literal["local", "openai", "gemini"]
    persist: bool = True


class ProviderTest(BaseModel):
    model: Optional[str] = Field(default=None, max_length=200)


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@app.get("/")
def home():
    return {"service": "DataSage API", "docs": "/docs", "status": "running"}


@app.get("/api/health")
def health():
    """A successful response confirms a real connection to the selected DB."""
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT current_database() AS database,
                   current_setting('server_version') AS postgres_version,
                   EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') AS vector_enabled,
                   to_regclass('datasage.document') IS NOT NULL AS datasage_schema_present
            """
        ).fetchone()
        state = embeddings.embedding_state(conn) if row["datasage_schema_present"] else None
    return {"status": "ok", **row, "embedding": state, "llm_providers_configured": llm.configured_providers()}


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------

@app.get("/api/collections")
def get_collections():
    with db.connect() as conn:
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


@app.post("/api/collections", status_code=201)
def create_collection(payload: CollectionCreate):
    with db.connect() as conn:
        row = conn.execute(
            """
            INSERT INTO datasage.collection (created_by_user_id, name, description)
            VALUES (%s, %s, %s) RETURNING collection_id, name, description
            """,
            (config.demo_user_id(), payload.name.strip(), (payload.description or "").strip() or None),
        ).fetchone()
    return {**row, "count": 0}


@app.get("/api/documents")
def get_documents():
    """Each document's newest version, its version count and up to 8 passage previews."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT d.document_id, d.collection_id, d.title, d.source_url, d.uploaded_at,
                   v.version_id, v.version_no, v.parse_status, v.created_at AS version_created_at,
                   (SELECT COUNT(*)::integer FROM datasage.document_version AS dv2
                    WHERE dv2.document_id = d.document_id) AS version_count,
                   (SELECT COUNT(*)::integer FROM datasage.document_chunk AS dc
                    WHERE dc.version_id = v.version_id) AS chunk_count
            FROM datasage.document AS d
            LEFT JOIN LATERAL (
                SELECT dv.version_id, dv.version_no, dv.parse_status, dv.created_at
                FROM datasage.document_version AS dv
                WHERE dv.document_id = d.document_id
                ORDER BY dv.version_no DESC
                LIMIT 1
            ) AS v ON TRUE
            ORDER BY d.document_id
            LIMIT 500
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
                           ROW_NUMBER() OVER (PARTITION BY dc.version_id ORDER BY dc.chunk_index) AS preview_rank
                    FROM datasage.document_chunk AS dc
                    WHERE dc.version_id = ANY(%s::bigint[])
                ) AS ranked_chunks
                WHERE preview_rank <= 8
                ORDER BY version_id, chunk_index
                """,
                (version_ids,),
            ).fetchall()

    chunks_by_version: dict[int, list] = {}
    for chunk in chunks:
        chunks_by_version.setdefault(chunk.pop("version_id"), []).append(chunk)
    for doc in rows:
        doc["chunks"] = chunks_by_version.get(doc["version_id"], [])
        doc.pop("version_id", None)
    return {"documents": rows}


@app.post("/api/documents/upload", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    collection_id: int = Form(..., gt=0),
    title: Optional[str] = Form(default=None, max_length=300),
    document_id: Optional[int] = Form(default=None, gt=0),
    source_url: Optional[str] = Form(default=None, max_length=1000),
):
    """Upload a PDF/TXT/MD file as a new document, or as a new version of document_id."""
    data = await file.read(ingest.MAX_UPLOAD_BYTES + 1)
    try:
        with db.connect() as conn:
            result = ingest.ingest(conn, collection_id=collection_id, filename=file.filename or "upload.txt",
                                   data=data, title=title, document_id=document_id, source_url=source_url)
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


# ---------------------------------------------------------------------------
# Search and answers
# ---------------------------------------------------------------------------

def _require_fresh_embeddings(conn) -> None:
    state = embeddings.embedding_state(conn)
    if state["rebuild"]["state"] == "running":
        done, total = state["rebuild"]["done"], state["rebuild"]["total"]
        raise HTTPException(status_code=409, detail=f"Embeddings are being rebuilt ({done}/{total} chunks). Try again shortly, or use Keyword search.")
    if state["stale"]:
        raise HTTPException(
            status_code=409,
            detail=(f"Stored embeddings come from {state['stored_model'] or 'synthetic seed values'}, not the configured "
                    f"model {config.embedding_tag()}. Rebuild embeddings on the Settings page first."),
        )


@app.post("/api/search")
def search(payload: SearchRequest):
    """Retrieve passages, log the run, then generate a cited answer if a provider is available."""
    try:
        provider = llm.resolve_provider(payload.provider)
    except llm.LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    embedding, embedding_ms = None, None
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM datasage.collection WHERE collection_id = %s",
                            (payload.collection_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Collection not found.")
        if payload.strategy != "keyword":
            _require_fresh_embeddings(conn)
            started = perf_counter()
            embedding = embeddings.embed_query(payload.question)
            embedding_ms = round((perf_counter() - started) * 1000, 3)
        try:
            index_mode = retrieval.resolve_index_mode(conn, payload.strategy, payload.vector_index)
            hits, latency_ms = retrieval.retrieve(conn, payload.strategy, payload.question, payload.collection_id,
                                                  payload.top_k, embedding, payload.vector_index)
        except retrieval.RetrievalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        query_id = retrieval.log_query(conn, config.demo_user_id(), payload.collection_id, payload.question)
        run_id = retrieval.log_run(conn, query_id, payload.strategy, index_mode, payload.top_k, latency_ms, hits)
    # The retrieval is committed before generation, so a slow or failing LLM call
    # never holds a transaction open or loses the logged run.

    answer, answer_error, generation_ms = None, None, None
    if hits and provider:
        started = perf_counter()
        try:
            text, model_used = llm.generate(provider, payload.model, answers.SYSTEM_PROMPT,
                                            answers.build_prompt(payload.question, hits))
            generation_ms = round((perf_counter() - started) * 1000, 1)
            cited = answers.parse_citations(text, len(hits))
            model_name = f"{provider}:{model_used}"
            with db.connect() as conn:
                saved = answers.save_answer(conn, run_id, text, model_name, hits, cited)
            answer = {"text": text, "model_name": model_name, "provider": provider, "model": model_used,
                      "generated": True, **saved}
        except llm.LLMError as exc:
            answer_error = str(exc)
            logger.warning("Answer generation failed: %s", exc)
    if hits and answer is None:
        answer = {"text": hits[0]["content"], "model_name": "extractive-preview", "generated": False, "citations": []}

    if not hits:
        note = "No passages matched in this collection."
    elif answer.get("generated"):
        note = f"Answer generated by {answer['model_name']} from the retrieved passages only; numbers in brackets cite the passages below."
    elif answer_error:
        note = "Answer generation failed, so the top passage is shown verbatim."
    else:
        note = "No LLM provider is configured, so the top passage is shown verbatim. Add an API key on the Settings page."

    return {
        "query_id": query_id,
        "run_id": run_id,
        "strategy": payload.strategy,
        "index_mode": index_mode,
        "top_k": payload.top_k,
        "latency_ms": latency_ms,
        "embedding_ms": embedding_ms,
        "generation_ms": generation_ms,
        "hits": hits,
        "answer": answer,
        "answer_error": answer_error,
        "note": note,
    }


@app.post("/api/explain")
def explain(payload: ExplainRequest):
    """EXPLAIN (ANALYZE, BUFFERS) of the retrieval SQL, without logging a run."""
    embedding = None
    with db.connect() as conn:
        if payload.strategy != "keyword":
            _require_fresh_embeddings(conn)
            embedding = embeddings.embed_query(payload.question)
        try:
            index_mode = retrieval.resolve_index_mode(conn, payload.strategy, payload.vector_index)
        except retrieval.RetrievalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        plan = retrieval.explain(conn, payload.strategy, payload.question, payload.collection_id,
                                 payload.top_k, embedding, payload.vector_index)
        conn.rollback()  # EXPLAIN ANALYZE executes the query; keep nothing
    return {"strategy": payload.strategy, "index_mode": index_mode, "plan": plan}


# ---------------------------------------------------------------------------
# History and analytics
# ---------------------------------------------------------------------------

@app.get("/api/history")
def get_history():
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT q.query_id, q.question, q.requested_at, q.collection_id, q.evaluation_case_id
            FROM datasage.search_query AS q
            ORDER BY q.requested_at DESC, q.query_id DESC
            LIMIT 200
            """
        ).fetchall()
        ids = [row["query_id"] for row in rows]
        runs = []
        if ids:
            runs = conn.execute(
                """
                SELECT r.run_id, r.query_id, r.strategy, r.index_mode, r.top_k, r.latency_ms, r.executed_at,
                       (SELECT COUNT(*)::integer FROM datasage.retrieval_hit AS h WHERE h.run_id = r.run_id) AS hit_count,
                       (SELECT a.model_name FROM datasage.generated_answer AS a
                        WHERE a.run_id = r.run_id ORDER BY a.answer_id DESC LIMIT 1) AS answer_model
                FROM datasage.retrieval_run AS r
                WHERE r.query_id = ANY(%s::bigint[])
                ORDER BY r.executed_at DESC, r.run_id DESC
                """,
                (ids,),
            ).fetchall()
    by_query = {q["query_id"]: q for q in rows}
    for q in rows:
        q["runs"] = []
    for r in runs:
        by_query[r.pop("query_id")]["runs"].append(r)
    return {"history": rows}


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    """One retrieval run with its ranked hits and any answers with their citations (provenance trace)."""
    with db.connect() as conn:
        run = conn.execute(
            """
            SELECT r.run_id, r.strategy, r.index_mode, r.top_k, r.latency_ms, r.executed_at,
                   q.query_id, q.question, q.collection_id, c.name AS collection_name
            FROM datasage.retrieval_run AS r
            JOIN datasage.search_query AS q ON q.query_id = r.query_id
            JOIN datasage.collection AS c ON c.collection_id = q.collection_id
            WHERE r.run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        run["hits"] = conn.execute(
            """
            SELECT h.rank, h.score, ch.chunk_id, ch.content, ch.page_start, ch.page_end,
                   d.document_id, d.title AS document_title, dv.version_no
            FROM datasage.retrieval_hit AS h
            JOIN datasage.document_chunk AS ch ON ch.chunk_id = h.chunk_id
            JOIN datasage.document_version AS dv ON dv.version_id = ch.version_id
            JOIN datasage.document AS d ON d.document_id = dv.document_id
            WHERE h.run_id = %s
            ORDER BY h.rank
            """,
            (run_id,),
        ).fetchall()
        answer_rows = conn.execute(
            """
            SELECT a.answer_id, a.answer_text, a.model_name, a.created_at,
                   COALESCE(json_agg(json_build_object(
                       'citation_no', ac.citation_no, 'chunk_id', ac.chunk_id,
                       'document_title', d.title, 'page_start', ch.page_start)
                       ORDER BY ac.citation_no) FILTER (WHERE ac.chunk_id IS NOT NULL), '[]') AS citations
            FROM datasage.generated_answer AS a
            LEFT JOIN datasage.answer_citation AS ac ON ac.answer_id = a.answer_id
            LEFT JOIN datasage.document_chunk AS ch ON ch.chunk_id = ac.chunk_id
            LEFT JOIN datasage.document_version AS dv ON dv.version_id = ch.version_id
            LEFT JOIN datasage.document AS d ON d.document_id = dv.document_id
            WHERE a.run_id = %s
            GROUP BY a.answer_id
            ORDER BY a.answer_id
            """,
            (run_id,),
        ).fetchall()
    run["answers"] = answer_rows
    return run


@app.get("/api/analytics")
def get_analytics():
    with db.connect() as conn:
        summary = conn.execute(
            """
            SELECT
                (SELECT COUNT(*)::integer FROM datasage.document) AS documents,
                (SELECT COUNT(*)::integer FROM datasage.document_chunk) AS chunks,
                (SELECT COUNT(*)::integer FROM datasage.search_query) AS questions,
                (SELECT COUNT(*)::integer FROM datasage.retrieval_run) AS runs,
                (SELECT COUNT(*)::integer FROM datasage.generated_answer) AS answers,
                (SELECT COUNT(*)::integer FROM datasage.answer_citation) AS citations
            """
        ).fetchone()
        latencies = conn.execute(
            """
            SELECT run_id, strategy, index_mode, latency_ms
            FROM datasage.retrieval_run
            ORDER BY executed_at DESC, run_id DESC
            LIMIT 24
            """
        ).fetchall()
        by_method = conn.execute(
            """
            SELECT strategy, index_mode, COUNT(*)::integer AS runs,
                   ROUND(AVG(latency_ms)::numeric, 3)::float8 AS avg_ms,
                   ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms))::numeric, 3)::float8 AS p50_ms,
                   ROUND((percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms))::numeric, 3)::float8 AS p95_ms
            FROM datasage.retrieval_run
            GROUP BY strategy, index_mode
            ORDER BY strategy, index_mode
            """
        ).fetchall()
        evaluation_rows = conn.execute(
            """
            SELECT e.case_id, e.question, e.category, l.chunk_id, l.relevance_grade
            FROM datasage.evaluation_case AS e
            JOIN datasage.relevance_label AS l ON l.case_id = e.case_id
            ORDER BY e.case_id, l.chunk_id
            LIMIT 200
            """
        ).fetchall()
        models = conn.execute(
            """
            SELECT model_name, COUNT(*)::integer AS answers
            FROM datasage.generated_answer
            GROUP BY model_name ORDER BY answers DESC
            """
        ).fetchall()
    return {
        "summary": summary,
        "latencies": latencies,
        "by_method": by_method,
        "evaluation": evaluation_rows,
        "answer_models": models,
        "note": "Latencies are measured SQL execution times (excluding embedding and LLM time). "
                "The three seeded runs (IDs 1-3) are placeholders from the sample data.",
    }


@app.post("/api/evaluate")
def evaluate(payload: EvaluateRequest):
    strategies = list(dict.fromkeys(payload.strategies))
    with db.connect() as conn:
        if any(s != "keyword" for s in strategies):
            _require_fresh_embeddings(conn)
        try:
            return evaluation.run(conn, strategies, payload.top_k, payload.vector_index, payload.min_grade, payload.log)
        except retrieval.RetrievalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Settings: API keys, models, embeddings
# ---------------------------------------------------------------------------

def _key_hint(key: str) -> str | None:
    return f"…{key[-4:]}" if key else None


@app.get("/api/settings")
def get_settings():
    providers = []
    for pid, meta in config.LLM_PROVIDERS.items():
        key = config.api_key(pid)
        providers.append({
            "id": pid,
            "label": meta["label"],
            "configured": bool(key),
            "key_hint": _key_hint(key),
            "model": config.env(meta["model_env"]) or config.DEFAULT_MODELS[pid] or None,
        })
    with db.connect() as conn:
        state = embeddings.embedding_state(conn)
    return {
        "llm": {"default_provider": config.default_llm_provider(), "providers": providers,
                "active_provider": llm.resolve_provider("auto") if config.default_llm_provider() == "auto"
                else config.default_llm_provider()},
        "embedding": {**state, "providers": [{"id": k, **v} for k, v in config.EMBEDDING_PROVIDERS.items()]},
    }


@app.put("/api/settings/keys/{provider}")
def set_api_key(provider: LLMProvider, payload: KeyUpdate):
    config.set_setting(config.LLM_PROVIDERS[provider]["key_env"], payload.api_key.strip(), payload.persist)
    if payload.model is not None:
        config.set_setting(config.LLM_PROVIDERS[provider]["model_env"], payload.model.strip(), payload.persist)
    llm._model_cache.pop(provider, None)
    return get_settings()


@app.delete("/api/settings/keys/{provider}")
def delete_api_key(provider: LLMProvider, persist: bool = True):
    config.set_setting(config.LLM_PROVIDERS[provider]["key_env"], None, persist)
    if provider == "gemini":
        config.set_setting("GOOGLE_API_KEY", None, persist)
    llm._model_cache.pop(provider, None)
    return get_settings()


@app.put("/api/settings/models/{provider}")
def set_model(provider: LLMProvider, payload: ModelUpdate):
    config.set_setting(config.LLM_PROVIDERS[provider]["model_env"], (payload.model or "").strip() or None, payload.persist)
    return get_settings()


@app.put("/api/settings/llm")
def set_default_provider(payload: LLMDefaultUpdate):
    choice = payload.default_provider
    if choice in config.LLM_PROVIDERS and not config.api_key(choice):
        raise HTTPException(status_code=400, detail=f"Add a {config.LLM_PROVIDERS[choice]['label']} API key first.")
    config.set_setting("LLM_PROVIDER", payload.default_provider, payload.persist)
    return get_settings()


@app.put("/api/settings/embedding")
def set_embedding_provider(payload: EmbeddingUpdate):
    """Switch the embedding model; all stored chunks are re-embedded in the background."""
    if embeddings.is_rebuilding():
        raise HTTPException(status_code=409, detail="An embedding rebuild is already running.")
    if payload.provider != "local" and not config.api_key(payload.provider):
        raise HTTPException(status_code=400, detail=f"Add a {payload.provider} API key before using it for embeddings.")
    config.set_setting("EMBEDDING_PROVIDER", payload.provider, payload.persist)
    config.set_setting("EMBEDDING_MODEL", None, payload.persist)
    with db.connect() as conn:
        stale = embeddings.embedding_state(conn)["stale"]
    if stale:
        embeddings.start_rebuild_in_background()
    return get_settings()


@app.get("/api/llm/{provider}/models")
def get_models(provider: LLMProvider, refresh: bool = False):
    try:
        return {"provider": provider, "models": llm.list_models(provider, refresh)}
    except llm.LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/llm/{provider}/test")
def test_llm(provider: LLMProvider, payload: ProviderTest | None = None):
    try:
        return llm.test_provider(provider, payload.model if payload else None)
    except llm.LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/embeddings/rebuild", status_code=202)
def rebuild_embeddings():
    if not embeddings.start_rebuild_in_background():
        raise HTTPException(status_code=409, detail="An embedding rebuild is already running.")
    return embeddings.rebuild_status()


@app.get("/api/embeddings/status")
def embedding_status():
    with db.connect() as conn:
        return embeddings.embedding_state(conn)
