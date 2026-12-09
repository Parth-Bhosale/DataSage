# DataSage — Frontend (React + Vite)

A four-page web UI for the 12-table DataSage course project. It includes an **offline demo mode** using synthetic sample data and a **live API mode** connected to the FastAPI server.

> **Important:** Demo mode is *not connected to PostgreSQL*. The content and latencies mirror the synthetic `02_insert_demo_data.sql` fixtures and are not measured retrieval results. The demo does not produce embeddings, execute PostgreSQL queries, or call an LLM.

## Start on Windows (PowerShell or VS Code terminal)

Install Node.js 20.19+ (or Node 22+). Then:

```powershell
cd DataSage_Frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open the localhost URL displayed by Vite (typically http://localhost:5173).

For a production build:

```powershell
npm run build
npm run preview
```

### Switch to your real FastAPI server

In `.env`, change to:

```dotenv
VITE_DATA_MODE=live
VITE_API_BASE_URL=http://localhost:8000
```

Restart the Vite dev server. In live mode, backend errors are shown in the UI; the frontend never silently substitutes demo data when the server fails.

In your FastAPI server, enable CORS for `http://localhost:5173`. Do not put database credentials or secret API keys in this frontend or in `VITE_` environment variables (they are browser-visible).

## Pages

1. **Research Assistant:** search question, collection, retrieval strategy, top-k, returned passages and citations.
2. **Document Library:** collection filter, searchable document list, version and chunk preview. In live mode, upload PDF/TXT/MD documents or new versions using an upload dialog (up to 25 MB), then refresh the library automatically.
3. **Search History:** user questions, recorded search methods, and example run latencies.
4. **Retrieval Analytics:** seed counts and sample latency bars; not a benchmark until real measurements exist.

## Live backend API integration

Return JSON with these shapes (additional fields are fine):

- `GET /api/collections` → `{ "collections": [{"collection_id":1,"name":"Database Systems","description":"..."}] }`
- `GET /api/documents` → `{ "documents": [{"document_id":1,"collection_id":1,"title":"Database Indexing Notes","version_no":1,"parse_status":"parsed","chunk_count":1,"chunks":[{"chunk_id":1,"content":"...","page_start":1}]}] }`
- `GET /api/history` → `{ "history": [{"query_id":1,"question":"...","requested_at":"2026-11-11T11:00:00Z","runs":[{"run_id":1,"strategy":"keyword","index_mode":"gin","latency_ms":2.5}]}] }`
- `GET /api/analytics` → `{ "summary":{"documents":3,"chunks":3,"questions":3,"runs":3},"latencies":[{"strategy":"keyword","index_mode":"gin","latency_ms":2.5}],"evaluation":[] }`
- `POST /api/search` request → `{ "question":"What is indexing?", "collection_id":1, "strategy":"keyword", "top_k":3 }`
- `POST /api/documents/upload` → multipart form with `file`, `collection_id`, optional `title`, optional `document_id` (new version). The backend handles text extraction, chunking and embeddings.
- `POST /api/search` response → `{ "strategy":"keyword", "index_mode":"gin", "latency_ms":2.5, "hits":[{"chunk_id":1,"document_title":"Database Indexing Notes","rank":1,"score":0.42,"content":"...","page_start":1}], "answer":{"text":"...","model_name":"..."} }`

The browser does not query PostgreSQL directly. Database operations occur in the FastAPI server, which uses parameterized SQL and enforces the selected collection scope for every returned chunk and citation.

## Mapping to existing DataSage tables

- Library: `collection`, `document`, `document_version`, `document_chunk`
- Search: `search_query`, `retrieval_run`, `retrieval_hit`
- Answers: `generated_answer`, `answer_citation`
- History and analytics: `search_query`, `retrieval_run`, `evaluation_case`, `relevance_label`

## Notes and limitations

- Authentication is not implemented; the backend uses a demo user.
- **Upload requires `VITE_DATA_MODE=live`.** Demo mode cannot upload files.
- A scanned PDF without selectable text needs OCR, which is not included. The backend records that version with a failed parse status.
- Search history created during demo use is local/session-only and is not written to PostgreSQL.
- The Settings, EXPLAIN, evaluation and full provenance API routes exist in the backend but do not have dedicated controls in this four-page frontend.
- This UI upload feature must be tested against a running local FastAPI server and database before claiming successful end-to-end integration.
