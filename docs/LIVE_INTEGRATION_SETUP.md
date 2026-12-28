# SevaSetu AI — Live Integration Setup

This guide covers configuring real external services using the **exact** environment
variable names read by the source code. All names below were verified from
`backend/app/core/config.py`, `backend/app/ai/llm.py`, `backend/app/services/rag_service.py`,
`backend/app/services/gemini_service.py`, `backend/app/database/db.py`,
`backend/app/repositories/mongo_repository.py`, `backend/app/agent/graph.py`,
`shared/gemini_runtime.py`, and `frontend/src/main.tsx`.

> Never commit `.env` or `frontend/.env`. `.env` is Git-ignored; `.env.example` contains placeholders only.
> Do not paste API keys or database passwords into chat, issues, or logs.

---

## 1. Exact environment variables

### Google Gemini (LangChain structured output, FAQ replies, embeddings, audio transcription)

| Variable | Default in code | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Required for live Gemini calls; without it, extraction uses a clearly labelled offline rule-based fallback and FAQ answers quote retrieved KB text only. |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Model used by `ChatGoogleGenerativeAI.with_structured_output(RepairExtraction)` and LangChain FAQ generation. Fallback aliases: `GEMINI_TEXT_MODEL`. |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Used by `GeminiEmbeddingProvider` for ChromaDB semantic RAG when `RAG_USE_SEMANTIC=true`. |
| `GEMINI_AUDIO_MODEL` | `gemini-3.5-flash` | Audio transcription model in `GeminiService`; must be an audio-capable Gemini model. Default is overridable via env; alias fallback: `GEMINI_TEXT_MODEL`. |
| `GEMINI_REQUEST_TIMEOUT_MS` | `30000` (shared runtime default `45000`) | HTTP timeout in ms for `shared/gemini_runtime.create_gemini_client`. |
| `GEMINI_MAX_ATTEMPTS` | `2` | Bounded retries configured in config (runtime helper also reads `GEMINI_REQUEST_TIMEOUT_MS`). |

### PostgreSQL (operational data via SQLAlchemy)

| Variable | Default in code | Purpose |
|---|---|---|
| `DATABASE_URL` | unset → `sqlite:///data/sevasetu_dev.db` (logged dev fallback) | Production target. `postgres://` and `postgresql://` are normalized to `postgresql+psycopg://`; driver `psycopg[binary]` is required. |

When `DATABASE_URL` is unset, `/api/health` reports `postgresql_configured: false` and
`sql_fallback_active: true`. SQLite is **never** reported as live PostgreSQL.

### MongoDB (conversation and agent logs — separate from PostgreSQL)

| Variable | Default in code | Purpose |
|---|---|---|
| `MONGODB_URI` | empty | Connection URI used by `MongoRepository`. Without it, transcripts/extractions/decisions/escalations are not persisted and no silent substitution occurs. |
| `MONGODB_DB` | `sevasetu_ai` | Database name. |
| `MONGODB_SERVER_SELECTION_TIMEOUT_MS` | `2000` | PyMongo server selection timeout in ms (clamped to 200–30000). |

Collections created/used: `call_transcripts`, `extracted_details`, `agent_decisions`, `escalations`.
Indexes are initialized idempotently by `MongoRepository.ensure_indexes()`, including a unique
`(call_id, visit_id)` index on `call_transcripts` and query indexes on `visit_id`, `status`,
`reason_category`, and `created_at`.

### LangSmith (remote execution tracing)

| Variable | Default in code | Purpose |
|---|---|---|
| `LANGSMITH_API_KEY` | empty | Enables LangChain/LangGraph trace upload; exported to the process environment by `config.py`. Prefix `lsv2_pt` = personal token; `lsv2_sk` = service key. |
| `LANGSMITH_WORKSPACE_ID` | empty | Workspace UUID; exported to `os.environ` so the SDK sends `X-Tenant-Id` for workspace-scoped requests (personal tokens and organization service keys). Leave empty to use the token's default workspace. |
| `LANGSMITH_TRACING` | `true` if `LANGSMITH_API_KEY` is set, else `false` | Set `true` explicitly to emit remote traces. |
| `LANGSMITH_PROJECT` | `SevaSetuAI` | Target project name for traces. |
| `LANGSMITH_ENDPOINT` | `https://aws.api.smith.langchain.com` | Must match your LangSmith account's host: US `https://api.smith.langchain.com`, EU `https://eu.api.smith.langchain.com`, APAC `https://apac.api.smith.langchain.com`, AWS-dedicated `https://aws.api.smith.langchain.com`. |

### URLs, RAG, and application settings

| Variable | Default in code | Purpose |
|---|---|---|
| `FRONTEND_URL` | `http://localhost:5173` | Allowed CORS origin for the backend. Set to `https://seva-setu-ai-plum.vercel.app` on Render; the backend allowlist also includes that production Vercel origin and local dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`). |
| `VITE_API_URL` | `http://127.0.0.1:8000` in dev; production build falls back to `https://sevasetu-ai-api.onrender.com` when unset | Read by Vite from `frontend/.env` (or shell env) to locate the backend API. Production builds never silently call localhost. Set `VITE_API_URL=https://sevasetu-ai-api.onrender.com` in Vercel. |
| `ENVIRONMENT` | `development` | Free-form environment label. |
| `RAG_USE_SEMANTIC` | `false` | Enables ChromaDB + Gemini embeddings; `false` uses deterministic lexical source-aware retrieval. |
| `RAG_TOP_K` | `3` | Number of knowledge chunks retrieved (1–8). |
| `RAG_MIN_SCORE` | `0.18` | Minimum lexical relevance score. |
| `RATE_LIMIT_PER_MINUTE` | `120` | Sliding-window API rate limit per client IP. |
| `MAX_AUDIO_BYTES` | `8388608` | Maximum uploaded audio size (bytes), enforced during bounded chunk reads and audio validation. Browser WebM/Ogg/MP4/M4A/WAV/MP3/AAC uploads are accepted; WAV conversion is only a frontend fallback for unrecognized browser MIME types. |
| `FOLLOW_UP_MAX_ATTEMPTS` | `2` | No-answer attempts before human escalation. |

---

## 2. How to obtain and configure credentials

1. **Gemini**: create an API key in Google AI Studio (`https://aistudio.google.com/apikey`)
   and set `GEMINI_API_KEY`. Keep `GEMINI_MODEL=gemini-3.5-flash` unless you intentionally
   choose another Gemini model available to your key.
2. **PostgreSQL**: provision a PostgreSQL 14+ database (local, Docker, or managed). Set
   `DATABASE_URL` for a dedicated database/user, e.g.
   `postgresql+psycopg://<user>:<password>@<host>:5432/sevasetu_ai`.
   The `psycopg[binary]` driver is already in `requirements.txt`.
3. **MongoDB**: provision MongoDB 6+ (local or MongoDB Atlas) and set `MONGODB_URI`, e.g.
   `mongodb://<user>:<password>@<host>:27017/?authSource=admin` or an Atlas SRV URI.
4. **LangSmith**: sign in to the LangSmith URL for your account, copy the hostname shown in
   your browser address bar, and set `LANGSMITH_ENDPOINT` to the corresponding API host
   (do not guess the region). Create an API key under Settings → API Keys, set
   `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=SevaSetuAI`, and
   optionally `LANGSMITH_WORKSPACE_ID` (workspace UUID from Settings → Workspace) to scope
   personal tokens or organization service keys explicitly.
5. **Local `.env`**: copy `.env.example` to `.env` at the repository root and fill in values.
   For the frontend, create `frontend/.env` with `VITE_API_URL=http://127.0.0.1:8000` if your
   backend is not on the default URL.

Example (placeholders only — do not commit):

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash
GEMINI_EMBEDDING_MODEL=gemini-embedding-001
GEMINI_AUDIO_MODEL=gemini-3.5-flash
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/sevasetu_ai
MONGODB_URI=mongodb://localhost:27017
MONGODB_DB=sevasetu_ai
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_WORKSPACE_ID=
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=SevaSetuAI
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com
FRONTEND_URL=http://localhost:5173
VITE_API_URL=http://127.0.0.1:8000
```

---

## 3. Safe database initialization

These commands are **non-destructive**: they only create missing tables/indexes and seed
MOCK demo data when the SQL database is empty. They never drop databases, tables, or rows.

```powershell
# From D:\Projects(Major)\SevaSetuAI
python scripts/init_databases.py
```

- SQLAlchemy uses `Base.metadata.create_all` plus `seed_demo_data(force=False)`.
- MongoDB indexes are initialized via `MongoRepository.ensure_indexes()` when `MONGODB_URI` is set.
- To avoid auto-seeding on startup, do not run the app's lifespan; otherwise `backend/app/main.py`
  performs the same safe `create_all` + idempotent seed.

The PostgreSQL schema includes foreign keys, indexes, `uq_technician_slot`, and the partial
unique index `uq_active_slot_booking` (`WHERE status = 'reserved'`). Row-level locking
(`SELECT ... FOR UPDATE`) protects all slot booking transactions.

---

## 4. Local verification commands

Configuration-only (no network calls):

```powershell
python scripts/check_integrations.py
```

Lightweight live probes (metadata GET for Gemini model, `SELECT 1` + table check for
PostgreSQL, `ping` + collection/index check for MongoDB, `read_project` for LangSmith):

```powershell
python scripts/check_integrations.py --live
python scripts/check_integrations.py --live --json
```

`--live` avoids expensive Gemini generation/embedding calls. Errors are redacted so API keys
and URL passwords never appear in output.

Application health endpoint (after starting the backend with `uvicorn backend.app.main:app --reload`):

```powershell
curl http://127.0.0.1:8000/api/health
```

Expected with live integrations:
`database.postgresql_configured: true`, `database.sql_fallback_active: false`,
`database.tables_ready: true`, `mongodb.configured: true`, `mongodb.reachable: true`,
`gemini.configured: true`, `langsmith.tracing: true`, `rag.semantic` reflects `RAG_USE_SEMANTIC`.

Run tests (uses isolated in-memory SQLite, mocked LLM and in-memory Mongo test double — no paid API calls):

```powershell
python -m pytest backend/tests/test_audio_api.py -q --tb=short
python -m pytest backend/tests/test_mandatory_cases.py backend/tests/test_rag_and_mongo.py backend/tests/test_scheduling_and_api.py backend/tests/test_gemini_model_config.py -q --tb=short
npm --prefix frontend test
npm --prefix frontend run build
```

### Voice flow verification checklist

- `GET /api/health` reports `audio.max_upload_bytes`, `gemini.audio_model`, and
  `gemini.last_request.state` (`no_calls_yet` / `ok` / `failed`).
- In a browser on HTTPS (or localhost), start a simulated call, select **Record voice message**,
  allow microphone permission, speak in English or Hindi, then select **Stop & transcribe**.
- The UI should show `Ready → Recording → Uploading → Transcribing → Processing →
  Completed/Error`, then the **Recognized voice input** card with the transcript, followed by the
  agent reply and decision trace from the same LangGraph workflow.
- Stage failures map to distinct responses: `413` audio too large (stage `upload`), `415`
  unsupported MIME (stage `upload`), `400` too short / invalid content, `503` Gemini not
  configured or unavailable, `429` quota exhausted, `504` transcription timeout, `422` empty
  transcript, `502` provider failure (stage `transcription`). The UI keeps the real recognized
  transcript for retry if the subsequent turn fails and never inserts fake speech text.

### Deployment configuration (manual; not applied by this repo)

| Where | Variable | Value |
|---|---|---|
| Vercel (frontend production build) | `VITE_API_URL` | `https://sevasetu-ai-api.onrender.com` |
| Render (backend service) | `FRONTEND_URL` | `https://seva-setu-ai-plum.vercel.app` |

The backend CORS allowlist includes the Vercel production origin, `FRONTEND_URL`, and localhost
dev origins, with `GET`, `POST`, `OPTIONS` and `Content-Type`, `Accept`, `Accept-Language`
headers (sufficient for JSON and multipart audio uploads). After changing hosting env vars,
redeploy/restart the affected service. Never commit secrets.

---

## 5. Verifying remote LangSmith traces

1. Ensure `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true` are set and
   `python scripts/check_integrations.py --live` reports LangSmith OK.
2. Generate real traced workflow runs:
   ```powershell
   python scripts/demo_langsmith_traces.py
   ```
   Or drive a real simulation turn through `/api/simulation/start` and `/api/simulation/turn`
   (or `/api/simulation/transcribe` followed by `/api/simulation/turn` for voice input).
3. Generate a genuine failed trace (child node raises `ValueError`):
   ```powershell
   python -c "from backend.app.agent.graph import invoke_workflow, build_dependencies; from backend.app.database.db import SessionLocal; db = SessionLocal(); invoke_workflow({'session_id':'ERR-DEMO','call_id':'CALL-ERR-DEMO','visit_id':999999,'language':'en','input_type':'text','user_input':'confirm','stage':'calling','transcript':[],'dependencies':build_dependencies(db)})"
   ```
   See `docs/langsmith_demo.md` for full details.
4. In `https://smith.langchain.com`, open project `SevaSetuAI`, confirm the
   `sevasetu_call_workflow` successful runs with child spans
   (`load_customer_and_visit`, `calling_agent`, `detail_collection_agent`,
   `validate_extracted_details`, `human_handoff_node`, `decision_agent`, `persist_and_end`),
   and filter by Error status to inspect the failed `load_customer_and_visit` span.
5. Record actual trace URLs/IDs only after observing them in LangSmith; none are pre-populated
   in this repository.

---

## 6. Troubleshooting

| Symptom | Check |
|---|---|
| `missing_config` for Gemini | `GEMINI_API_KEY` not loaded; confirm `.env` is at repo root and not empty. Offline fallback is active — no live calls. |
| `connection_failed` for Gemini | Key invalid, model unavailable for the key, or network/proxy blocked. `scripts/check_integrations.py --live` reports the exception type with redacted text. |
| `missing_config` for PostgreSQL | `DATABASE_URL` unset; SQLite dev fallback is active and clearly labelled. |
| `connection_failed` for PostgreSQL | Wrong host/port/credentials, SSL requirement, or firewall. Verify with `psql "$DATABASE_URL" -c "SELECT 1"`; ensure `psycopg[binary]` is installed. |
| `schema_incomplete` for PostgreSQL | Tables missing; run `python scripts/init_databases.py` (non-destructive). |
| `missing_config` for MongoDB | `MONGODB_URI` unset; documentary logs are not stored anywhere (no silent substitution). |
| `connection_failed` for MongoDB | Wrong URI/authSource, Atlas IP allowlist, or server down; increase `MONGODB_SERVER_SELECTION_TIMEOUT_MS` if needed. |
| `disabled` for LangSmith | `LANGSMITH_TRACING` is `false`; set it to `true`. |
| LangSmith HTTP 403 Forbidden | `LANGSMITH_ENDPOINT` does not match your account's browser hostname, `LANGSMITH_WORKSPACE_ID` is wrong/missing for a multi-workspace account, the key is inactive/revoked, or organization IP allowlisting blocks the request. |
| LangSmith `read_project` returns 404 / "Project not found" | Authenticated but the project has no traces yet; it is created automatically on the first traced run. |
| CORS or API URL errors in browser | `FRONTEND_URL` must match the Vite origin; `frontend/.env` must set `VITE_API_URL` to the backend URL. |
| Semantic RAG not active | Set `RAG_USE_SEMANTIC=true` with valid `GEMINI_API_KEY` and `GEMINI_EMBEDDING_MODEL`; otherwise deterministic lexical source-aware retrieval is used. |

### Live verification status

See `docs/IMPLEMENTATION_STATUS.md` for the latest live integration results. Run
`python scripts/check_integrations.py --live` after configuring credentials to confirm status.
