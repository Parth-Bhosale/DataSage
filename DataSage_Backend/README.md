# DataSage Backend (FastAPI + PostgreSQL + pgvector)

Retrieval and citation-grounded answers over the 12-table `datasage` schema.

## What it does

| Feature | Endpoint(s) | Tables |
|---|---|---|
| Health and DB check | `GET /api/health` | PostgreSQL metadata |
| Collections | `GET/POST /api/collections` | `collection`, `document` |
| Library with versions and chunks | `GET /api/documents` | `document`, `document_version`, `document_chunk` |
| Upload PDF/TXT/MD (new document or new version) | `POST /api/documents/upload` | `document`, `document_version`, `document_chunk` |
| Keyword search (tsvector + GIN) | `POST /api/search` `strategy=keyword` | `document_chunk` … `retrieval_hit` |
| Vector search (pgvector cosine, exact or HNSW) | `POST /api/search` `strategy=vector` | same |
| Hybrid search (Reciprocal Rank Fusion in SQL) | `POST /api/search` `strategy=hybrid` | same |
| Cited AI answers via OpenAI, Gemini or Claude | `POST /api/search` (`provider`, `model`) | `generated_answer`, `answer_citation` |
| History and provenance trace | `GET /api/history`, `GET /api/runs/{id}` | `search_query`, `retrieval_run`, `retrieval_hit`, `generated_answer`, `answer_citation` |
| Analytics (latency avg/p50/p95 by method) | `GET /api/analytics` | `retrieval_run`, … |
| Evaluation: Recall@k, MRR, nDCG | `POST /api/evaluate` | `evaluation_case`, `relevance_label`, plus logged runs |
| EXPLAIN ANALYZE of any search | `POST /api/explain` | — |
| API keys, models, embedding model | `/api/settings…`, `/api/llm/{provider}/…`, `/api/embeddings/…` | — |

Interactive docs: http://127.0.0.1:8000/docs

### How a search works

1. **Retrieve** in PostgreSQL, scoped to the collection and each document's newest *parsed* version:
   - *keyword*: the question's stemmed lexemes are OR-ed into a `tsquery` and ranked with `ts_rank_cd`, so natural-language questions match passages containing any of their terms.
   - *vector*: the question is embedded and ordered by `embedding <=> query` (cosine distance). `vector_index=exact` disables index scans (full comparison); `hnsw` uses the HNSW index.
   - *hybrid*: both lists are read 50 deep and fused in one SQL query: `score = Σ 1/(60 + rank)`.
2. **Log** `search_query`, `retrieval_run` (measured SQL latency, index mode) and ranked `retrieval_hit` rows, and commit.
3. **Answer**: the passages are numbered `[1]…[k]` and sent to the chosen LLM with instructions to answer only from them and cite by number. The answer goes to `generated_answer`; each cited number becomes an `answer_citation` row pointing at that passage's chunk. Without a key, or if the LLM call fails, the top passage is returned verbatim and labelled as not AI-generated.

### API keys (OpenAI, Gemini, Claude)

Add any combination, either:

- **in the app**: open *Settings & API Keys*, paste a key, click *Save key* and then *Test connection*; or
- **in `.env`**: set `OPENAI_API_KEY`, `GEMINI_API_KEY` and/or `ANTHROPIC_API_KEY`.

Keys stay on the backend. The Settings page writes them into `DataSage_Backend/.env` (git-ignored), and the API only ever returns the last 4 characters. Each search can choose its provider (*Answer with* on the Research page) or use the default (`LLM_PROVIDER`: `auto`, `openai`, `gemini`, `anthropic` or `none`). Models can be picked per provider on the Settings page from the live model list your key can access, or set with `OPENAI_MODEL` / `GEMINI_MODEL` / `ANTHROPIC_MODEL`.

### Embeddings

`document_chunk.embedding` is `vector(384)`, so every provider is configured for 384 dimensions:

| `EMBEDDING_PROVIDER` | Model | Key |
|---|---|---|
| `local` (default) | `BAAI/bge-small-en-v1.5` via fastembed, CPU | none; downloads ~130 MB on first use |
| `openai` | `text-embedding-3-small`, `dimensions=384` | OpenAI |
| `gemini` | `gemini-embedding-001`, `output_dimensionality=384` | Gemini |

The model behind the stored vectors is recorded in a comment on the `embedding` column, so no extra table is needed. If it differs from the configured model (as with the synthetic seed vectors), the backend re-embeds all chunks in the background at startup (`AUTO_REEMBED=true`). Vector/hybrid searches return 409 until the rebuild finishes. Changing the provider on the Settings page triggers a rebuild too.

## Setup (Windows PowerShell)

Prerequisites: PostgreSQL 18 with **pgvector** installed in that server. Check with `CREATE EXTENSION vector;`.

1. Create the database and load the schema and seed data (pgAdmin Query Tool, or psql):

   ```powershell
   psql -U postgres -c "CREATE DATABASE datasage"
   psql -U postgres -d datasage -f ..\Database\DataSage_Create_Tables.sql
   psql -U postgres -d datasage -f ..\Database\DataSage_Insert_Data.sql
   psql -U postgres -d datasage -f ..\Database\DataSage_Indexes.sql   # optional; the backend also creates these
   ```

2. Install and configure the backend:

   ```powershell
   cd .\DataSage_Backend
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process Bypass
   python -m pip install -r requirements.txt
   Copy-Item .env.example .env           # then set DB_PASSWORD (and optionally API keys)
   ```

3. Run it:

   ```powershell
   python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   At startup the backend syncs identity sequences, creates the GIN/HNSW indexes if missing, and re-embeds stale vectors.

4. Start the frontend (see `DataSage_Frontend/README.md`) and open http://localhost:5173.

## Loading a larger corpus and evaluating

```powershell
python -m app.cli ingest C:\path\to\pdfs --collection 1   # every PDF/TXT/MD in the folder
python -m app.cli reembed                                   # after changing EMBEDDING_PROVIDER
python -m app.cli evaluate --top-k 5                        # Recall@k / MRR / nDCG per strategy
python -m app.cli evaluate --top-k 5 --hnsw                 # same, using the HNSW index
```

To evaluate on real documents, add rows to `evaluation_case` and `relevance_label` (grade 0–3) pointing at the ingested `chunk_id`s. The Analytics page then shows Recall@k, MRR and nDCG for each method, and evaluation runs are linked through `search_query.evaluation_case_id`.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest                     # unit tests (chunking, citations, metrics)
```

The end-to-end API tests write rows, so they run only against a disposable database:

```powershell
$env:DATASAGE_TEST_DB="1"; $env:DB_NAME="datasage_test"; python -m pytest
```

## Notes and limits

- `DataSage_Insert_Data.sql` now ends with `COMMIT` (it previously never committed when run with psql) and advances the identity sequences after inserting explicit IDs. The backend also repairs the sequences at startup for databases loaded with the old script; otherwise the first search would fail on `search_query_pkey`.
- Scanned PDFs without a text layer are stored with `parse_status = 'failed'` (OCR is not included).
- No authentication: all actions use `DEMO_USER_ID`. The server binds to `127.0.0.1` and only allows the configured CORS origins. Do not expose it to a network, especially since the Settings endpoints can write API keys.
- Latencies stored in `retrieval_run` are SQL execution time only; embedding and LLM time are reported separately in the search response. Seeded runs 1–3 are placeholders.
