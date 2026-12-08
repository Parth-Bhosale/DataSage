"""End-to-end API tests against a real PostgreSQL + pgvector database.

These write rows (searches, uploads, answers), so they run only when
DATASAGE_TEST_DB=1. Point DB_* at a disposable database loaded with
Database/DataSage_Create_Tables.sql and DataSage_Insert_Data.sql.
"""

import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.getenv("DATASAGE_TEST_DB") != "1",
                                reason="set DATASAGE_TEST_DB=1 to run against a test database")


@pytest.fixture(scope="module")
def client():
    from starlette.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        for _ in range(180):  # wait for the startup re-embed of the seed chunks
            if c.get("/api/embeddings/status").json()["rebuild"]["state"] != "running":
                break
            time.sleep(1)
        yield c


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["vector_enabled"] and body["datasage_schema_present"]
    assert body["embedding"]["stale"] is False


@pytest.mark.parametrize("strategy,index", [("keyword", "exact"), ("vector", "exact"), ("vector", "hnsw"),
                                            ("hybrid", "exact"), ("hybrid", "hnsw")])
def test_search_strategies_find_indexing_notes(client, strategy, index):
    r = client.post("/api/search", json={"question": "How do database indexes improve retrieval performance?",
                                         "collection_id": 1, "strategy": strategy, "vector_index": index,
                                         "top_k": 3, "provider": "none"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hits"][0]["document_title"] == "Database Indexing Notes"
    assert body["answer"]["generated"] is False
    run = client.get(f"/api/runs/{body['run_id']}").json()
    assert [h["chunk_id"] for h in run["hits"]] == [h["chunk_id"] for h in body["hits"]]


def test_generated_answer_with_citations_is_stored(client, monkeypatch):
    from app import llm

    configured = {"anthropic"}
    monkeypatch.setattr(llm.config, "api_key", lambda p: "test-key" if p in configured else "")
    monkeypatch.setattr(llm, "generate",
                        lambda provider, model, system, prompt: ("Indexes reduce rows examined [1]. Hybrid fuses lists [2][7].",
                                                                 model or "claude-test"))
    r = client.post("/api/search", json={"question": "database indexes and hybrid retrieval", "collection_id": 1,
                                         "strategy": "hybrid", "top_k": 3, "provider": "auto"})
    body = r.json()
    assert r.status_code == 200, body
    answer = body["answer"]
    assert answer["generated"] and answer["model_name"] == "anthropic:claude-test"
    assert [c["citation_no"] for c in answer["citations"]] == [1, 2]  # [7] is out of range and dropped
    run = client.get(f"/api/runs/{body['run_id']}").json()
    stored = run["answers"][0]
    assert stored["answer_text"].startswith("Indexes reduce")
    assert [c["chunk_id"] for c in stored["citations"]] == [body["hits"][0]["chunk_id"], body["hits"][1]["chunk_id"]]


def test_llm_failure_falls_back_to_passage(client, monkeypatch):
    from app import llm

    monkeypatch.setattr(llm.config, "api_key", lambda p: "test-key" if p == "openai" else "")

    def boom(*_a, **_k):
        raise llm.LLMError("quota exceeded")

    monkeypatch.setattr(llm, "generate", boom)
    body = client.post("/api/search", json={"question": "semantic search", "collection_id": 1,
                                            "strategy": "keyword", "provider": "openai"}).json()
    assert body["answer"]["generated"] is False and body["answer_error"] == "quota exceeded"


def test_upload_version_and_search(client):
    text = ("Write-ahead logging records every change before data pages are written. "
            "After a crash, PostgreSQL replays the WAL to restore consistency. ") * 10
    r = client.post("/api/documents/upload", data={"collection_id": "1", "title": "WAL Notes"},
                    files={"file": ("wal.txt", text.encode(), "text/plain")})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["parse_status"] == "parsed" and doc["chunks"] >= 1
    same = client.post("/api/documents/upload", data={"collection_id": "1", "document_id": str(doc["document_id"])},
                       files={"file": ("wal.txt", text.encode(), "text/plain")}).json()
    assert same["duplicate"] is True
    v2 = client.post("/api/documents/upload", data={"collection_id": "1", "document_id": str(doc["document_id"])},
                     files={"file": ("wal2.txt", (text + " Checkpoints bound recovery time.").encode(), "text/plain")}).json()
    assert v2["version_no"] == 2
    hits = client.post("/api/search", json={"question": "crash recovery replay log", "collection_id": 1,
                                            "strategy": "vector", "provider": "none"}).json()["hits"]
    assert hits[0]["document_title"] == "WAL Notes"
    # only the newest version's chunks are searchable
    assert len({h["chunk_id"] for h in hits if h["document_title"] == "WAL Notes"}) <= v2["chunks"]


def test_collection_scope(client):
    r = client.post("/api/search", json={"question": "database indexes", "collection_id": 2,
                                         "strategy": "hybrid", "provider": "none"})
    assert r.status_code == 200 and r.json()["hits"] == []
    assert client.post("/api/search", json={"question": "x y", "collection_id": 999}).status_code == 404


def test_evaluate_and_explain(client):
    body = client.post("/api/evaluate", json={"top_k": 3, "log": False}).json()
    assert {s["strategy"] for s in body["summary"]} == {"keyword", "vector", "hybrid"}
    assert all(s["recall"] == 1.0 for s in body["summary"])
    plan = client.post("/api/explain", json={"question": "indexes", "collection_id": 1, "strategy": "hybrid"}).json()
    assert any("Execution Time" in line for line in plan["plan"])
