"""Text embeddings for passages and queries, always 384-dimensional.

Providers:
- local  : fastembed + BAAI/bge-small-en-v1.5 (native 384-D, no API key, runs on CPU)
- openai : text-embedding-3-small with dimensions=384
- gemini : gemini-embedding-001 with output_dimensionality=384

All vectors are L2-normalised so cosine distance (<=>) behaves the same for
every provider. Stored vectors and query vectors must come from the same
model; db.stored_embedding_tag records which model produced the stored ones.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Iterable

from . import config, db

logger = logging.getLogger("datasage.embeddings")

_local_model = None
_local_lock = threading.Lock()
BATCH = 64


class EmbeddingError(RuntimeError):
    pass


def _normalise(vec: Iterable[float]) -> list[float]:
    values = [float(v) for v in vec]
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def _check_dim(vectors: list[list[float]]) -> list[list[float]]:
    for v in vectors:
        if len(v) != config.EMBEDDING_DIM:
            raise EmbeddingError(
                f"Embedding model returned {len(v)} dimensions; the schema requires {config.EMBEDDING_DIM}."
            )
    return vectors


def _local():
    global _local_model
    name = config.embedding_model()
    with _local_lock:
        if _local_model is None or _local_model[0] != name:
            from fastembed import TextEmbedding

            logger.info("Loading local embedding model %s (downloaded once, ~130 MB)…", name)
            model = TextEmbedding(name, cache_dir=str(config.BACKEND_DIR / ".cache" / "fastembed"))
            _local_model = (name, model)
        return _local_model[1]


def _embed(texts: list[str], kind: str) -> list[list[float]]:
    """kind is 'query' or 'passage'."""
    if not texts:
        return []
    provider = config.embedding_provider()
    model = config.embedding_model()
    try:
        if provider == "local":
            m = _local()
            out = m.query_embed(texts) if kind == "query" else m.passage_embed(texts)
            return _check_dim([_normalise(v) for v in out])

        if provider == "openai":
            from openai import OpenAI

            key = config.api_key("openai")
            if not key:
                raise EmbeddingError("EMBEDDING_PROVIDER=openai but no OpenAI API key is configured.")
            client = OpenAI(api_key=key)
            vectors = []
            for i in range(0, len(texts), BATCH):
                resp = client.embeddings.create(model=model, input=texts[i:i + BATCH], dimensions=config.EMBEDDING_DIM)
                vectors.extend(_normalise(d.embedding) for d in resp.data)
            return _check_dim(vectors)

        if provider == "gemini":
            from google import genai
            from google.genai import types

            key = config.api_key("gemini")
            if not key:
                raise EmbeddingError("EMBEDDING_PROVIDER=gemini but no Gemini API key is configured.")
            client = genai.Client(api_key=key)
            task = "RETRIEVAL_QUERY" if kind == "query" else "RETRIEVAL_DOCUMENT"
            vectors = []
            for i in range(0, len(texts), BATCH):
                resp = client.models.embed_content(
                    model=model,
                    contents=texts[i:i + BATCH],
                    config=types.EmbedContentConfig(task_type=task, output_dimensionality=config.EMBEDDING_DIM),
                )
                vectors.extend(_normalise(e.values) for e in resp.embeddings)
            return _check_dim(vectors)
    except EmbeddingError:
        raise
    except Exception as exc:  # provider SDK errors: auth, quota, network
        raise EmbeddingError(f"{provider} embedding failed: {exc}") from exc
    raise EmbeddingError(f"Unknown embedding provider {provider!r}.")


def embed_query(text: str) -> list[float]:
    return _embed([text], "query")[0]


def embed_passages(texts: list[str]) -> list[list[float]]:
    return _embed(texts, "passage")


# ---------------------------------------------------------------------------
# Rebuilding stored embeddings
# ---------------------------------------------------------------------------

_status_lock = threading.Lock()
_status = {"state": "idle", "done": 0, "total": 0, "error": None, "tag": None, "finished_at": None}


def rebuild_status() -> dict:
    with _status_lock:
        return dict(_status)


def _set_status(**kw) -> None:
    with _status_lock:
        _status.update(kw)


def is_rebuilding() -> bool:
    return rebuild_status()["state"] == "running"


def rebuild_all() -> dict:
    """Re-embed every stored chunk with the configured model, then record the model tag.

    Runs in one transaction per batch; the tag is written only after all
    chunks are updated, so an interrupted rebuild still reads as stale.
    """
    tag = config.embedding_tag()
    _set_status(state="running", done=0, total=0, error=None, tag=tag, finished_at=None)
    try:
        with db.connect() as conn:
            ids = [r["chunk_id"] for r in conn.execute(
                "SELECT chunk_id FROM datasage.document_chunk ORDER BY chunk_id").fetchall()]
        _set_status(total=len(ids))
        for i in range(0, len(ids), BATCH):
            batch = ids[i:i + BATCH]
            with db.connect() as conn:
                rows = conn.execute(
                    "SELECT chunk_id, content FROM datasage.document_chunk "
                    "WHERE chunk_id = ANY(%s::bigint[]) ORDER BY chunk_id",
                    (batch,),
                ).fetchall()
                vectors = embed_passages([r["content"] for r in rows])
                with conn.cursor() as cur:
                    cur.executemany(
                        "UPDATE datasage.document_chunk SET embedding = %s::vector WHERE chunk_id = %s",
                        [(db.vector_literal(v), r["chunk_id"]) for r, v in zip(rows, vectors)],
                    )
            _set_status(done=min(i + BATCH, len(ids)))
        with db.connect() as conn:
            db.set_stored_embedding_tag(conn, tag)
        _set_status(state="done", finished_at=time.time())
        logger.info("Re-embedded %d chunks with %s", len(ids), tag)
    except Exception as exc:
        logger.exception("Embedding rebuild failed")
        _set_status(state="failed", error=str(exc), finished_at=time.time())
    return rebuild_status()


def start_rebuild_in_background() -> bool:
    if is_rebuilding():
        return False
    _set_status(state="running", done=0, total=0, error=None, tag=config.embedding_tag(), finished_at=None)
    threading.Thread(target=rebuild_all, name="embedding-rebuild", daemon=True).start()
    return True


def embedding_state(conn) -> dict:
    stored = db.stored_embedding_tag(conn)
    chunks = conn.execute("SELECT COUNT(*)::integer AS n FROM datasage.document_chunk").fetchone()["n"]
    current = config.embedding_tag()
    return {
        "provider": config.embedding_provider(),
        "model": config.embedding_model(),
        "dimensions": config.EMBEDDING_DIM,
        "stored_model": stored,
        "chunks": chunks,
        # No chunks means nothing to be stale.
        "stale": bool(chunks) and stored != current,
        "rebuild": rebuild_status(),
    }
