# SevaSetu

**Home Appliance Service Coordination** — AI-assisted customer calling and technician scheduling.

SevaSetu is a working demo of a multilingual (Hindi/English) appliance-repair visit coordination
desk. A coordinator can run a simulated customer call, collect repair details by keypad, text, or
microphone, let the three-agent LangGraph workflow extract and validate those details, and apply
deterministic scheduling rules (confirm, cancel, reschedule, waiting-list promotion, human
escalation). The dashboard updates from persisted operational data.

> **Demo Mode:** all customer names, phone numbers, addresses, technicians, schedules, and prices
> in this repository are **MOCK demo data**. The call simulator does **not** place real phone calls
> or send messages. Demo data can be reset from the dashboard.

## Architecture and database choices

- **Frontend:** React + TypeScript + Vite (`frontend/`). Shows the call workspace, live service
  status, technician schedule, waiting list, call history, and human escalations.
- **Backend:** FastAPI (`backend/app/main.py`) with API routes in `backend/app/api/sevasetu.py`.
- **Orchestration:** a three-agent LangGraph workflow (`backend/app/agent/graph.py`):
  1. **Calling Agent** (`backend/app/agents/calling_agent.py`) — keypad responses, corrections,
     no-answer retry/escalation, and opt-out ("do not call again").
  2. **Detail Collection Agent** (`backend/app/agents/detail_agent.py`) — structured Hindi/English
     extraction using LangChain + Gemini (`backend/app/ai/llm.py`), with a deterministic
     offline fallback (`backend/app/ai/offline_extractor.py`) only when no Gemini key is
     configured. Uncertain fields are left empty; nothing is invented.
  3. **Decision & Scheduling Agent** (`backend/app/agents/decision_agent.py`) — deterministic
     Python scheduling rules, safety escalation, conflict handling, and one-line explanations.
- **PostgreSQL** (`DATABASE_URL`, SQLAlchemy + `psycopg`): chosen for transactional operational
  state where consistency matters — customers, technicians, visits, technician slots, waiting
  list, call responses, and the materialized final schedule. Slot bookings rely on unique
  `(technician_id, slot_date, slot_code)` constraints, a partial unique index for active reserved
  slots, and row-level locking in booking transactions. If `DATABASE_URL` is unset, the app uses
  a clearly labelled local **SQLite fallback** (`data/sevasetu_dev.db`) for development.
- **MongoDB** (`MONGODB_URI`, `pymongo`): chosen for documentary records that are naturally
  document-shaped — call transcripts, extracted JSON, agent decisions, and escalation records.
  Collections: `call_transcripts`, `extracted_details`, `agent_decisions`, `escalations`. If
  `MONGODB_URI` is unset or unreachable, documentary reads/writes degrade gracefully and the UI
  reports this honestly; MongoDB is never silently replaced with PostgreSQL or local JSON.
- **RAG knowledge base** (`backend/app/services/rag_service.py`): cited answers from
  `knowledge_base/` with a deterministic lexical fallback by default; semantic retrieval with
  ChromaDB + Gemini embeddings is optional (`RAG_USE_SEMANTIC=true`). Unsupported questions
  below `RAG_MIN_SCORE` are handed off to a human rather than fabricated.
- **LangSmith** (optional): traces LangGraph/LangChain runs when `LANGSMITH_API_KEY` and
  `LANGSMITH_TRACING=true` are configured.

## Voice input flow (end to end)

1. The browser checks secure context, `navigator.mediaDevices.getUserMedia`, and `MediaRecorder`
   support. It selects a MIME type the browser actually supports: WebM/Opus or Ogg for
   Chrome/Edge/Firefox, MP4/AAC for Safari.
2. A recording up to 60 seconds is captured; tracks and recorder resources are always released,
   including on permission denial, device errors, short recordings, or setup failures.
3. Supported browser recordings are uploaded **directly** with their base MIME type
   (`audio/webm`, `audio/ogg`, `audio/mp4`, ...). Conversion to PCM16 WAV happens only as a
   fallback when the browser emits a format the backend does not accept.
4. `POST /api/simulation/transcribe` (multipart form: `session_id`, `language`, `audio`) reads the
   upload in bounded chunks, enforces `MAX_AUDIO_BYTES` (8 MB default), validates magic bytes and
   size with stage-specific errors (`413`, `415`, `400`), and transcribes with Gemini using
   `GEMINI_AUDIO_MODEL` (audio-capable; default `gemini-3.5-flash`, overridable by env).
5. The UI shows the recognized Hindi/English transcript, then sends that exact text to the
   existing `POST /api/simulation/turn` endpoint so the **same LangGraph workflow** extracts,
   validates, decides, and persists. The original call language is preserved.
6. `POST /api/simulation/audio` remains available for one-step transcribe-and-turn clients; it
   routes the transcript through the same workflow.
7. Gemini transcription failures map to distinct responses: `503` not configured/unavailable,
   `429` quota exhausted, `504` timeout, `422` empty transcript, `502` provider failure. The UI
   never replaces failed speech with fake text; on a turn failure the real recognized transcript
   is kept in the message box for manual retry. Raw audio is not logged and is not stored in the
   databases (temporary Gemini upload files, used only above the inline size limit, are deleted).

The UI exposes the voice pipeline stages: **Ready → Recording → Uploading → Transcribing →
Processing → Completed/Error**.

## Dashboard and service indicators

The product UI removes all internship/assignment framing and shows a visible **Demo Mode** label.
Service pills are derived from `/api/health` and `/api/dashboard` instead of assumptions:

- **PostgreSQL** vs **SQLite fallback active** (from `database.postgresql_configured` and
  `sql_fallback_active`).
- **MongoDB connected** / **unreachable** / **not configured** (from `mongodb.configured` and the
  live `mongodb.reachable` ping).
- **Gemini configured** / **request OK** / **request failed** — configuration is shown separately
  from the last live request outcome in that server process (`last_request.state`).
- **LangSmith tracing on/off** — only shown as on when tracing is actually enabled.
- **RAG semantic search** vs **keyword fallback** — reflects the actual retrieval mode.

The call workspace also shows customer and technician details, a call-flow checklist, recognized
voice input, the agent transcript, the last turn's decision trace (agent, outcome, reason,
validation, urgency, persistence), and loading/empty/error states. Resolving an escalation is a
human action recorded in demo data.

## API overview

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Service configuration plus database readiness, MongoDB reachability, Gemini configured/last-request state, LangSmith tracing, RAG mode, audio limits. |
| `GET /api/dashboard` | Metrics, tomorrow's schedule by technician, visits, waiting list, call history, open escalations, service status. |
| `POST /api/simulation/start` | Start a simulated call for a pending visit in English (`en`) or Hindi (`hi`). |
| `POST /api/simulation/transcribe` | Validate and transcribe one audio recording; returns recognized text only. |
| `POST /api/simulation/turn` | Send keypad/text/no-answer input through the existing LangGraph workflow. |
| `POST /api/simulation/audio` | Backward-compatible one-step transcribe + turn through the same workflow. |
| `POST /api/rag/ask` | Source-aware knowledge-base question; unsupported questions hand off to a human. |
| `POST /api/escalations/{visit_id}/resolve` | Record a human coordinator resolution for an escalation. |
| `POST /api/admin/reset` | Reset MOCK demo data to 10 visits, 3 technicians, 4 waiting-list customers. |

## Quick start (local)

### Backend

```powershell
pip install -r requirements.txt
python scripts/init_databases.py
uvicorn backend.app.main:app --reload
```

Without `DATABASE_URL`, the backend uses the local SQLite fallback and reports that in the UI.
Copy `.env.example` to `.env` (Git-ignored) and fill in real values only if you want live Gemini,
PostgreSQL, MongoDB, or LangSmith integration.

### Frontend

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

Open `http://localhost:5173`. For local development without `frontend/.env`, the frontend uses
`http://127.0.0.1:8000`. For a custom local backend, create `frontend/.env` with
`VITE_API_URL=http://127.0.0.1:<port>`.

## Deployment configuration

Expected deployed origins:

- Frontend (Vercel): `https://seva-setu-ai-plum.vercel.app`
- Backend (Render): `https://sevasetu-ai-api.onrender.com`

Configuration required in the hosting dashboards (values are not stored in git; this repository
change does not deploy anything):

- **Vercel:** set `VITE_API_URL=https://sevasetu-ai-api.onrender.com` for the production build.
  Production builds never fall back to localhost: if `VITE_API_URL` is unset, the frontend uses the
  documented Render API URL.
- **Render:** set `FRONTEND_URL=https://seva-setu-ai-plum.vercel.app` (plus database, Gemini, and
  optional LangSmith variables). The backend CORS allowlist permits that production origin,
  `FRONTEND_URL`, and local dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`) for
  JSON and multipart audio requests (`GET`, `POST`, `OPTIONS`, headers `Content-Type`,
  `Accept`, `Accept-Language`).
- Never commit `.env` or `frontend/.env`; `.gitignore` excludes them. Rotate any exposed key
  through the provider and update the hosting dashboard manually.
- Changes take effect only after rebuilding/redeploying Vercel and restarting/redeploying Render.

## Tests and verification

```powershell
# Backend (mocked/offline fixtures; no paid API calls)
python -m pytest backend/tests/test_audio_api.py -q --tb=short
python -m pytest backend/tests/test_mandatory_cases.py -q --tb=short
python -m pytest backend/tests/test_rag_and_mongo.py -q --tb=short
python -m pytest backend/tests/test_scheduling_and_api.py -q --tb=short
python -m pytest backend/tests/test_gemini_model_config.py -q --tb=short

# Frontend unit tests + production build
npm --prefix frontend test
npm --prefix frontend run build
```

See [`docs/test_results.md`](docs/test_results.md) for the latest actual results. Items that
require a real external run (live deployment redeploy, Safari microphone capture, live MongoDB
Atlas, etc.) are listed explicitly there and in [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).

## Assignment and operations deliverables

- **Integration design diagram:** [`docs/integration_design.md`](docs/integration_design.md) —
  browser voice pipeline, FastAPI endpoints, LangGraph routing, PostgreSQL/MongoDB split,
  Gemini/RAG/LangSmith, and deployment/CORS.
- **Diagram source:** [`docs/architecture.mmd`](docs/architecture.mmd) (Mermaid flowchart).
- **LangGraph flow diagram:** included in [`docs/integration_design.md`](docs/integration_design.md#3-langgraph-flow).
- **Structured extraction examples:** [`data/training_examples.jsonl`](data/training_examples.jsonl) —
  10 valid Hindi/English/Hinglish JSONL examples with message text and extracted fields.
- **PostgreSQL schema:** [`docs/postgresql_schema.sql`](docs/postgresql_schema.sql) — DDL for all
  seven operational tables, constraints, and indexes.
- **Technician-wise tomorrow schedule query:**
  [`scripts/demo_schedule_query.sql`](scripts/demo_schedule_query.sql) (also summarized in the
  integration design). Run with `psql "$DATABASE_URL" -f scripts/demo_schedule_query.sql`.
- **MongoDB example document and escalation query:**
  [`data/mongodb_sample_document.json`](data/mongodb_sample_document.json) and
  [`scripts/mongodb_queries.js`](scripts/mongodb_queries.js) (representative documents plus
  `db.escalations` open-case and reason-category queries).
- **LangSmith successful/failed trace guide:** [`docs/langsmith_demo.md`](docs/langsmith_demo.md)
  (exact env vars, real workflow commands, dashboard verification, and explicit note that offline
  runs do not upload traces; no trace URLs are pre-populated — record only real observed IDs/URLs).
- **Live integration setup / deployment:** [`docs/LIVE_INTEGRATION_SETUP.md`](docs/LIVE_INTEGRATION_SETUP.md)
  and [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).
- **Demo walkthrough:** [`docs/demo_script.md`](docs/demo_script.md). A demo video is **not**
  committed or claimed here; record one only from a real deployed walkthrough.

## Required assignment deliverables (exact repository paths)

- `sql/demo_queries.sql` — PostgreSQL operational schema (Customers, Technicians, Visits,
  Waiting List, Call Responses, Final Schedule), primary/foreign keys and indexes, the
  technician-slot uniqueness constraint, tomorrow's-technician schedule query, and a safe
  duplicate-booking demonstration using a savepoint.
- `mongodb/demo_queries.js` — Illustrative MOCK MongoDB documents and queries matching the
  actual `MongoRepository` structure: full-call transcript, structured extraction
  (`RepairExtraction`), agent decisions/reasons, human-escalation query using exact stored
  field names. Documents are illustrative, not live records; live MongoDB persistence is not
  claimed (Atlas connectivity previously blocked).
- `data/finetuning_samples.jsonl` — Exactly 10 valid JSONL records (English, Hindi/Hinglish)
  validated against the actual `RepairExtraction` Pydantic schema. Illustrative only; no
  model fine-tuning claimed.
- `docs/test_case_results.md` — Results for the eight mandatory assignment scenarios with
  expected behaviour, actual result, pass/fail/blocked status, and verification references.
- `docs/flow_diagram.md` — Mermaid flowchart of the actual LangGraph `StateGraph` with real
  node names and transitions (no imaginary nodes).
- `docs/integration_design.md` — Integration design: architecture diagram, FastAPI APIs,
  proposed webhooks, PostgreSQL operational tables, MongoDB conversation records, agent
  workflow, human coordinator, failure handling and idempotency; distinguishes implemented
  from proposed functionality.
