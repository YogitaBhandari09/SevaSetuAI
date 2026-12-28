# SevaSetu AI — Integration Design

SevaSetu is a demo-only (mock data, no real phone calls) appliance service coordination
application. This document explains how the browser, FastAPI backend, LangGraph agents, Gemini
(text + audio), PostgreSQL, MongoDB, RAG, LangSmith, and deployment origins fit together.

## 1. System integration diagram

```mermaid
flowchart LR
    subgraph Browser["Browser (React + Vite, Vercel or localhost)"]
        UI["Product UI + Demo Mode label"]
        Voice["Voice capture\nsecure context check\nMediaRecorder MIME selection\nraw upload or WAV fallback"]
        Status["Status pills\nfrom /api/health + /api/dashboard"]
    end

    subgraph API["FastAPI backend (Render or localhost:8000)"]
        CORS["CORS allowlist\nVercel prod origin + FRONTEND_URL + dev origins"]
        Routes["Simulation & admin routes\n/api/health, /api/dashboard\n/api/simulation/start|transcribe|turn|audio\n/api/rag/ask, /api/escalations, /api/admin/reset"]
        AudioVal["Audio validation\nbounded chunk read, MAX_AUDIO_BYTES\nMIME normalization + magic bytes"]
        Transcribe["Gemini audio transcription\nGEMINI_AUDIO_MODEL\nretry/timeout + timeout errors"]
        Graph["LangGraph workflow\nload -> calling -> detail -> validate\n-> rag -> human_handoff -> decision -> persist"]
    end

    subgraph External["External / optional services"]
        Gemini["Google Gemini API\ntext extraction + FAQ + audio\nembeddings when RAG_USE_SEMANTIC=true"]
        PG[("PostgreSQL\noperational state\nconstraints + row locks")]
        SQLite[("SQLite fallback\nlogged dev mode only")]
        Mongo[("MongoDB\ncall_transcripts, extracted_details,\nagent_decisions, escalations")]
        RAG["RepairKnowledgeIndex\nknowledge_base/ + optional ChromaDB"]
        LS["LangSmith tracing\nonly when LANGSMITH_TRACING=true"]
    end

    UI --> Voice
    UI --> Status
    UI -->|"JSON turn / start / RAG / admin"| CORS
    Voice -->|"multipart audio\nsession_id + language"| CORS
    CORS --> Routes
    Routes --> AudioVal
    AudioVal -->|"valid format / size"| Transcribe
    Transcribe -->|"transcribed text"| Routes
    Transcribe -.->|"audio bytes; temp file deleted if > inline limit"| Gemini
    Routes -->|"recognized text enters same text turn"| Graph
    Graph -->|"LangChain structured extraction / FAQ"| Gemini
    Graph --> RAG
    RAG -.-> Gemini
    Graph -->|"operational state, call_responses, final_schedule"| PG
    PG -.->|"when DATABASE_URL unset"| SQLite
    Graph -->|"documentary records; failures logged, not fatal"| Mongo
    Graph -.->|"traces when enabled"| LS
    Status -->|"health reports configured vs live state"| Routes
```

## 2. End-to-end voice flow

1. **Browser support check** (`frontend/src/audioPipeline.js`): requires a secure context
   (`https://` or localhost), `navigator.mediaDevices.getUserMedia`, and `MediaRecorder`.
   Unsupported contexts show a specific error and users can continue by text.
2. **Recording**: `main.tsx` obtains microphone access, picks the first browser-supported MIME
   candidate (`audio/webm;codecs=opus`, `audio/webm`, `audio/mp4;codecs=mp4a.40.2`,
   `audio/mp4`, `audio/ogg;codecs=opus`, `audio/ogg`), enforces a 60-second maximum and a
   minimum duration, and releases tracks/timers on every success or failure path.
3. **Format handling**: supported browser recordings upload directly with their base MIME type
   (no WAV conversion). WAV encoding is used only as a fallback if the browser produces an
   unsupported MIME type.
4. **Upload validation** (`backend/app/services/audio_validation.py`,
   `backend/app/api/sevasetu.py`): reads the upload in bounded 1 MB chunks, stops with `413`
   above `MAX_AUDIO_BYTES`, rejects unsupported MIME with `415`, empty/too-short with `400`,
   and magic-byte mismatches with `400`. Errors include `{message, stage, code}`.
5. **Transcription** (`backend/app/services/gemini_service.py`): `POST
   /api/simulation/transcribe` validates again, ensures `GEMINI_API_KEY` is configured, and
   calls Gemini with the audio-capable `GEMINI_AUDIO_MODEL` (default `gemini-3.5-flash`).
   Failures map to distinct statuses: `503` not configured/temporary outage, `429` quota,
   `504` timeout, `422` empty transcript, `502` provider failure. Raw audio is not logged or
   stored in PostgreSQL/MongoDB; temporary Gemini file uploads (only for audio above the inline
   limit) are deleted in a `finally` block.
6. **Same LangGraph workflow**: the recognized transcript is displayed in the UI and sent as
   `input_type: "text"` to `POST /api/simulation/turn` with the session's original language.
   `POST /api/simulation/audio` keeps the one-step transcribe+turn behavior for compatibility.
7. **UI states**: Ready → Requesting permission → Recording → Uploading → Transcribing →
   Processing → Completed/Error. Recognized Hindi/English text is shown before/alongside the
   agent reply. Failed speech is never replaced with fake text; if the turn fails after
   transcription, the real transcript is placed in the message box for manual retry.

## 3. LangGraph flow

`backend/app/agent/graph.py` compiles this `StateGraph`:

```mermaid
flowchart TD
    START([START]) --> LOAD[load_customer_and_visit]
    LOAD --> CALL[calling_agent]
    CALL -->|"FAQ / price question"| RAG[rag_node]
    CALL -->|"detail collection / correction"| DETAIL[detail_collection_agent]
    CALL -->|"confirm / cancel / opt-out / no-answer"| DECIDE[decision_agent]
    CALL -->|"invalid key / no schedule change"| PERSIST[persist_and_end]
    DETAIL -->|"is_faq"| RAG
    DETAIL -->|"structured details"| VALIDATE[validate_extracted_details]
    VALIDATE -->|"urgent / unclear / ambiguous"| HUMAN[human_handoff_node]
    VALIDATE -->|"valid scheduling request"| DECIDE
    VALIDATE -->|"no schedule change"| PERSIST
    RAG -->|"unsupported / below threshold"| HUMAN
    RAG -->|"supported answer"| PERSIST
    HUMAN --> DECIDE
    DECIDE --> PERSIST
    PERSIST --> END([END])
```

- **Calling Agent** handles keypad input (`1` confirm, `2` cancel, `3` reschedule), wrong keys,
  corrections, no-answer attempts, and do-not-call opt-out.
- **Detail Collection Agent** extracts structured fields with LangChain + Gemini structured
  output. If `GEMINI_API_KEY` is absent, it uses the conservative offline extractor (uncertain
  fields stay empty; no facts invented).
- **Deterministic validation** checks required fields, ambiguous time preferences, and safety
  urgency before any scheduling logic.
- **RAG node** answers from `knowledge_base/` only; below-threshold questions hand off to a
  human and never fabricate prices.
- **Human handoff node** creates escalation records and routes to decision/human review.
- **Decision & Scheduling Agent** applies deterministic rules (slot locks, unique
  technician/date/slot booking, waiting-list promotion, urgent safety escalation) and writes a
  one-line reason.
- **Persist and end** stores operational state and call response in SQL, documentary records in
  MongoDB when available, and updates the materialized final schedule.

## 4. Dual-database responsibilities

| Store | Purpose | Key entities / collections |
|---|---|---|
| **PostgreSQL** (`DATABASE_URL`, SQLAlchemy 2.0 + `psycopg`) | Transactional operational state and scheduling invariants | `customers`, `technicians`, `visits`, `technician_slots`, `waiting_list`, `call_responses`, `final_schedule` |
| **MongoDB** (`MONGODB_URI`, `pymongo`) | Documentary record of conversations, extracted JSON, reasoning, and escalations | `call_transcripts`, `extracted_details`, `agent_decisions`, `escalations` |

When `DATABASE_URL` is unset, `backend/app/database/db.py` logs a warning and falls back to a
local SQLite file (`data/sevasetu_dev.db`); `/api/health` and the UI show the fallback honestly.
When `MONGODB_URI` is unset or unreachable, `MongoRepository` degrades without silently
substituting another store; the UI reports configured vs reachable status separately.

### Scheduling invariants

- Unique `(technician_id, slot_date, slot_code)` constraint on `technician_slots` plus partial
  unique index `uq_active_slot_booking` for active `reserved` rows.
- Row-level locking (`SELECT ... FOR UPDATE`) during booking transactions on PostgreSQL.
- Unavailable/blocked/full slots and inactive technicians are never assigned.
- Ambiguous time preferences never invent an exact slot; urgent safety signals always route to
  human review.
- Every outcome stores a reason in SQL and (when available) MongoDB.

### PostgreSQL schema and technician-wise tomorrow schedule query

Full reference DDL: [`docs/postgresql_schema.sql`](postgresql_schema.sql). Execute the
technician-wise query directly with:

```powershell
psql "$DATABASE_URL" -f scripts/demo_schedule_query.sql
```

Core query:

```sql
SELECT
    t.name AS technician,
    t.skills,
    COUNT(v.id) AS assigned_visits,
    STRING_AGG(
        COALESCE(v.slot_code, 'NO SLOT') || ': ' || c.name || ' (' || v.status || ')',
        ' | ' ORDER BY v.slot_code, v.id
    ) AS schedule
FROM technicians t
LEFT JOIN visits v
       ON v.technician_id = t.id
      AND v.slot_date = CURRENT_DATE + 1
      AND v.status IN ('scheduled', 'confirmed', 'rescheduled', 'human_review')
LEFT JOIN customers c ON c.id = v.customer_id
WHERE t.active = TRUE
GROUP BY t.id, t.name, t.skills
ORDER BY t.id;
```

The script also contains a slot-occupancy/conflict check and the waiting-list query.

### MongoDB example document and escalation query

Representative documents for all four collections are in
[`data/mongodb_sample_document.json`](../data/mongodb_sample_document.json). A representative
`escalations` document:

```json
{
  "call_id": "CALL-8f2a1c93ab",
  "visit_id": 1,
  "customer_id": 1,
  "reason_category": "urgent_safety",
  "reason": "Urgent safety or unclear request (urgent_safety); escalated immediately to human review without auto-scheduling.",
  "details": {
    "extracted": {
      "appliance": "washing_machine",
      "problem": "burning_smell",
      "is_urgent": true
    }
  },
  "status": "open",
  "created_at": "2026-12-28T10:00:03Z"
}
```

Escalation queries (full set in [`scripts/mongodb_queries.js`](../scripts/mongodb_queries.js)):

```javascript
// All human escalation cases, newest first
db.escalations.find(
  { status: { $in: ["open", "resolved"] } },
  {
    _id: 0,
    case_id: 1,
    call_id: 1,
    visit_id: 1,
    customer_id: 1,
    reason_category: 1,
    reason: 1,
    status: 1,
    created_at: 1,
    resolved_at: 1
  }
).sort({ created_at: -1 });

// Open handoffs grouped by reason category
db.escalations.aggregate([
  { $match: { status: "open" } },
  { $group: { _id: "$reason_category", cases: { $sum: 1 }, visit_ids: { $push: "$visit_id" } } },
  { $sort: { cases: -1 } }
]);
```

## 5. Knowledge retrieval (RAG)

- Source documents live under `knowledge_base/` (appliance categories, policies, FAQs, and a
  MOCK price list).
- Lexical source-aware retrieval works offline by default; optional semantic retrieval uses
  ChromaDB + Gemini embeddings when `RAG_USE_SEMANTIC=true`.
- Queries scoring below `RAG_MIN_SCORE` (default `0.18`) return no excerpts so the agent
  refuses and escalates rather than fabricating prices or policies.
- `/api/health` reports `rag.semantic` and `rag.mode` (`semantic` or `keyword_fallback`); the UI
  shows which mode is actually active.

## 6. LangSmith tracing

`backend/app/core/config.py` forwards `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`,
`LANGSMITH_ENDPOINT`, `LANGSMITH_WORKSPACE_ID`, and `LANGSMITH_TRACING` to the process
environment so LangGraph/LangChain emit traces when enabled. The health/dashboard service pill
reports tracing as **on** only when the backend environment has tracing enabled; it does not
claim a trace was uploaded.

Exact commands for a successful workflow trace and a genuine failed trace (invalid visit ID)
are in [`docs/langsmith_demo.md`](langsmith_demo.md). No trace URLs or IDs are fabricated or
pre-populated; record only IDs/URLs observed after a real run with valid credentials.

## 7. Deployment, API URL, and CORS

| Tier | Origin | Configuration |
|---|---|---|
| Frontend | `https://seva-setu-ai-plum.vercel.app` | Set `VITE_API_URL=https://sevasetu-ai-api.onrender.com` in Vercel. Production builds use that Render URL if `VITE_API_URL` is unset and never fall back to `localhost`. |
| Backend | `https://sevasetu-ai-api.onrender.com` | Set `FRONTEND_URL=https://seva-setu-ai-plum.vercel.app` (plus database/Gemini/LangSmith env vars) on Render. |

- `backend/app/main.py` allows the production Vercel origin, `FRONTEND_URL`, and local dev
  origins (`http://localhost:5173`, `http://127.0.0.1:5173`), with methods `GET`, `POST`,
  `OPTIONS` and headers `Content-Type`, `Accept`, `Accept-Language`. Multipart audio uploads use
  the same preflight path with `Content-Type: multipart/form-data`.
- No secrets are committed; `.env` and `frontend/.env` are Git-ignored. Environment changes in
  Vercel/Render must be applied in their dashboards and followed by redeploy/restart.
- Changing code or `.env` locally does not update the deployed sites; a redeploy is a separate
  action requiring explicit approval.

## 8. Truthful service status fields

| Indicator | Source fields | Honest UI labels |
|---|---|---|
| SQL database | `database.postgresql_configured`, `database.sql_fallback_active` | `PostgreSQL` or `SQLite fallback active` |
| MongoDB | `mongodb.configured`, live `mongodb.reachable` ping | `MongoDB connected`, `MongoDB unreachable`, `MongoDB not configured` |
| Gemini (configured) | `gemini.configured`, `gemini.model`, `gemini.audio_model` | `Gemini configured` / `Gemini not configured` |
| Gemini (last request) | `gemini.last_request` from in-process runtime status | `Gemini request OK` / `Gemini request failed` with kind/category/time; `no_calls_yet` stays neutral |
| LangSmith | `langsmith.tracing` | `LangSmith tracing on` / `LangSmith tracing off` |
| RAG | `rag.semantic`, `rag.mode` | `RAG semantic search` / `RAG keyword fallback` |

The health and dashboard endpoints never report a service as working solely because a
credential is present; for example, MongoDB configured but unreachable is shown as unreachable,
and Gemini configured with no successful call yet is not labelled as a verified live call.

## 9. Graceful degradation without external credentials

| Dependency | With credentials/service | Without credentials/service |
|---|---|---|
| Gemini LLM | Live `ChatGoogleGenerativeAI` structured output | Deterministic `offline_extractor.py` (tests/offline demo) |
| Gemini audio | Live `GEMINI_AUDIO_MODEL` transcription | Clear `503` error; text simulation remains usable |
| PostgreSQL | Configured `DATABASE_URL` (`postgresql+psycopg://`) | Logged SQLite dev fallback (`data/sevasetu_dev.db`) |
| MongoDB | Live `pymongo` collections and indexes | Explicitly unconfigured/unreachable reporting; tests use `InMemoryMongoRepository` |
| LangSmith | Remote traces when tracing enabled | Tracing disabled cleanly without failing workflow execution |

## 10. Integration notes: implemented vs proposed

This section distinguishes functionality already implemented in the repository from proposed
integrations that would be needed for a production appliance-service coordination product.

### Implemented (in this repository)

- **FastAPI APIs**: `GET /api/health`, `GET /api/dashboard`, `POST /api/simulation/start`,
  `POST /api/simulation/transcribe`, `POST /api/simulation/turn`, `POST /api/simulation/audio`,
  `POST /api/rag/ask`, `POST /api/escalations/{visit_id}/resolve`, `POST /api/admin/reset`.
- **PostgreSQL operational tables**: `customers`, `technicians`, `visits`,
  `technician_slots`, `waiting_list`, `call_responses`, `final_schedule` (SQLAlchemy models in
  `backend/app/models/models.py`), with `uq_technician_slot` uniqueness and the partial
  `uq_active_slot_booking` index for double-booking protection.
- **MongoDB conversation records**: `call_transcripts`, `extracted_details`,
  `agent_decisions`, `escalations` via `MongoRepository`; graceful degradation when
  `MONGODB_URI` is unset/unreachable.
- **Agent workflow**: three-agent LangGraph (Calling → Detail Collection → Decision &
  Scheduling) with validation, RAG, human handoff, and persistence.
- **Human coordinator**: escalations created for urgent/ambiguous/unsupported cases; exposed on
  the `/escalations` dashboard tab with a resolve action.
- **Failure handling & idempotency**: bounded audio upload reads, stage-specific errors
  (`413/415/400/503/504/422/502`), Gemini retry/timeout, row-locked slot booking, idempotent
  demo seeding (`seed_demo_data(force=False)`), MongoDB failures logged but not fatal.

### Proposed (not implemented)

- **Existing booking platform integration**: no connector to a third-party booking/CRM system
  (e.g., Salesforce, ServiceTitan, Zoho) is implemented. A production integration would expose
  webhooks for booking creation/cancellation/reschedule and sync `final_schedule` state.
- **Proposed webhooks**: outbound webhooks for visit confirmation, cancellation, reschedule,
  and human-escalation events are not implemented. Inbound webhooks from a booking platform
  would need signature verification and idempotent handling (dedupe by `call_id`/`visit_id`).
- **Real customer calling**: no telephony provider (Twilio, etc.) integration; all calls are
  simulated. No real phone numbers are dialed.

## 11. Related deliverables

- `sql/demo_queries.sql` — schema, constraints, technician-wise schedule query, and safe
  duplicate-booking demonstration.
- `mongodb/demo_queries.js` — illustrative MongoDB documents and queries.
- `docs/flow_diagram.md` — actual LangGraph `StateGraph` flowchart.
- `docs/test_case_results.md` — eight mandatory assignment scenario results.
- `data/finetuning_samples.jsonl` — 10 validated structured-extraction samples.
