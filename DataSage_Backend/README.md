# DataSage Backend — Phase 1: Live PostgreSQL integration

FastAPI backend matching the **existing** 12-table `datasage` schema and the React project's `src/api.js` contract.

## Implemented

| Endpoint | Status | PostgreSQL tables |
|---|---|---|
| `GET /api/health` | live DB connectivity | PostgreSQL metadata |
| `GET /api/collections` | live | `collection`, `document` |
| `GET /api/documents` | live | `document`, `document_version`, `document_chunk` |
| `GET /api/history` | live | `search_query`, `retrieval_run` |
| `GET /api/analytics` | live | `document`, `document_chunk`, `search_query`, `retrieval_run`, `evaluation_case`, `relevance_label` |
| `POST /api/search` (keyword) | live SQL + logs | `document_chunk`, `document_version`, `document`, `search_query`, `retrieval_run`, `retrieval_hit` |
| `POST /api/search` (vector/hybrid) | **not implemented** (`501`) | requires real embeddings |

**Important limitations**: No authentication, no PDF upload/ingestion, no AI generation, and no real vector/hybrid retrieval yet. Seeded vector values and some latency rows are artificial examples. The sample `user_account` ID 1 is used only for local development. Never deploy this version publicly.

## Windows PowerShell setup

Open a **second VS Code terminal**. Leave the React `npm run dev` terminal running.

From the `DataSage` project folder, put this unzipped directory alongside your existing frontend folder:

```text
DataSage/
├── DataSage_Frontend/
└── DataSage_Backend/
```

Navigate to backend:

```powershell
cd .\DataSage_Backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks venv activation, run `Set-ExecutionPolicy -Scope Process Bypass` in that terminal only, then activate again; or skip activation and use `.\.venv\Scripts\python.exe` in the following commands.

Edit `.env`: replace `REPLACE_WITH_YOUR_LOCAL_POSTGRES_PASSWORD`. Leave the actual password **only** in `.env`, not in React or Git.

Start backend:

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Test in browser:

- http://127.0.0.1:8000/api/health — should show `database: datasage`, `vector_enabled: true`, `datasage_schema_present: true`.
- http://127.0.0.1:8000/api/documents — should return the existing *Database Indexing Notes*, *Semantic Search Notes*, and *Hybrid Retrieval Notes*.
- http://127.0.0.1:8000/docs — interactive Swagger API docs.

If your local PostgreSQL uses a different port (e.g. 5433), update `DB_PORT` in `.env`.

## Connect the React frontend

In the existing `DataSage_Frontend/.env` (NOT the backend `.env`), set:

```dotenv
VITE_DATA_MODE=live
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Restart `npm run dev` after changing a Vite `.env` file.

- **Document Library** now displays real documents, latest versions, and first eight chunks per document.
- **Search History** displays queries and retrieval runs recorded in PostgreSQL.
- **Retrieval Analytics** displays database counts, stored run latencies, and relevance labels. Original seed latencies are **placeholders**, not measured benchmarks.
- **Research Assistant**: select **Keyword** mode for a working SQL search. The initial React default may be **Hybrid**, which is intentionally unavailable until a later milestone.

### Optional, important copy change in the existing React App.jsx

Because this backend currently returns a **retrieved passage preview**, *not an AI-generated answer*, replace this JSX label expression:

```jsx
{DATA_MODE==='demo'?'Passage preview (not AI-generated)':'Generated answer'}
```

with:

```jsx
{(DATA_MODE==='demo' || searchResult.answer?.model_name === 'extractive-preview')
  ? 'Retrieved passage (not AI-generated)'
  : 'Generated answer'}
```

This edit prevents the UI from incorrectly calling a quoted chunk an AI answer.

## Keyword search smoke test

In FastAPI Swagger at `/docs`, run `POST /api/search` with:

```json
{
  "question": "How do database indexes improve retrieval performance?",
  "collection_id": 1,
  "strategy": "keyword",
  "top_k": 3
}
```

This uses PostgreSQL `websearch_to_tsquery()` + the existing `document_chunk.search_vector` column. It records the question, run, and ranked hits via parameterized SQL in a single transaction. You should see a passage from *Database Indexing Notes*.

A successful search creates **new rows** in `search_query` and `retrieval_run` and, if there are hits, `retrieval_hit`. It does **not** generate LLM responses or write `generated_answer` / `answer_citation` yet.

## Common errors

- **503**: PostgreSQL service not started, password incorrect, or `datasage` tables missing. Check backend terminal for the detailed error.
- **CORS in browser**: check `CORS_ORIGINS` matches the frontend host (`localhost:5173` or `127.0.0.1:5173`).
- **React still says Demo mode**: set `VITE_DATA_MODE=live` in the **frontend** `.env`, restart Vite.
- **501 for vector/hybrid**: expected in this phase; select **Keyword**.
- **Foreign key failure on keyword search**: `DEMO_USER_ID` in backend `.env` must correspond to an existing `datasage.user_account.user_id`.

## Security and design notes

This is a **local development prototype**. It has no authentication or authorization, and should not be exposed over the Internet. The backend binds to `127.0.0.1`. Sensitive settings are excluded from source control. All user inputs are passed into SQL as query parameters rather than concatenated into SQL strings. FastAPI CORS settings and psycopg connection usage follow their official docs.
