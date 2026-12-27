# SevaSetu AI — Transformation Plan (VoxoraAI → SevaSetu AI)

## 1. Existing architecture (Phase 0 audit)

VoxoraAI ("ResortVoice AI") is a FastAPI + React/Vite prototype for a fictional hotel receptionist (**The Palm Grove Resort**).

| Layer | Existing implementation | Assessment |
|---|---|---|
| API | `backend/app/main.py` (FastAPI, CORS, rate limiting, NDJSON streaming), `backend/app/api/live.py` (opt-in Gemini Live WebRTC) | FastAPI app skeleton, middleware, health endpoint and validation patterns are reusable; hotel conversation and reservation routes must be replaced. Live WebRTC endpoint is out of scope (text simulation). |
| Agents | `backend/app/agent/graph.py` (LangGraph `StateGraph` with typed `GraphState`), `state.py`, `prompts.py`, `live_tools.py` | LangGraph orchestration pattern is reusable; all nodes/intents/tools are hotel-specific and must be replaced by three SevaSetu agents. |
| LLM | `backend/app/services/gemini_service.py`, `shared/gemini_runtime.py`, `langchain-google-genai` installed, `google-genai` 2.33.0 installed, `langgraph` 1.2.25 installed | `shared/gemini_runtime.py` retry/error classification is reusable. Need LangChain `ChatGoogleGenerativeAI` + `with_structured_output` for the Detail Agent and LangSmith tracing configuration. |
| RAG | `backend/app/services/rag_service.py` (`HotelKnowledgeIndex`, Markdown/JSON chunking, lexical fallback, optional ChromaDB + Gemini embeddings) | Chunking, Chroma persistence and lexical fallback are reusable; loading/retrieval must be made source-aware with a relevance threshold and SevaSetu knowledge files. |
| SQL | `backend/app/database/db.py` (SQLAlchemy 2.0, `normalize_database_url`, PostgreSQL pool options), `backend/app/models/models.py` (rooms, guests, reservations), `database/schema.sql` | Engine/session layer is reusable and already supports `DATABASE_URL` + PostgreSQL. The hotel schema must be replaced with customers, technicians, visits, technician slots, waiting list, call responses, final schedule. |
| MongoDB | None | Must be created from scratch (`pymongo` added; repository + collections + indexes + representative document + queries). |
| Audio | `backend/app/services/audio_validation.py`, `frontend/src/audioPipeline.js`, `audioErrors.js`, `voicePlayback.js` | Reusable for optional speech input (browser recording → transcription → text turn). TTS/live WebRTC path is not needed for text simulation. |
| Frontend | `frontend/` React + TypeScript + Vite; `src/main.tsx` hotel chat UI; `src/liveVoice.js` WebRTC | Build tooling and pure audio/error utility modules are reusable; main UI and live voice modules are hotel-specific and must be replaced by an operations dashboard. |
| Tests/docs | 115 pytest tests, 6 frontend node tests, `README.md`, `docs/implementation_handoff.md` | Hotel-specific tests/docs must be replaced; generic runtime/config/audio utility tests can be retained. |
| Env | `.env.example`, `backend/app/core/config.py`, `config.py` | Env-loading conventions reusable; add `GEMINI_MODEL`, `LANGSMITH_*`, `MONGODB_URI`, `MONGODB_DB`, `DATABASE_URL`, `SEVASETU_*`. |

### Dependencies already installed
`fastapi`, `uvicorn`, `sqlalchemy`, `pydantic`, `langgraph`, `langchain`, `langchain-google-genai`, `langsmith`, `chromadb`, `google-genai`, `psycopg[binary]`, `pytest`, `python-dotenv`, `python-multipart`, `httpx`. `pymongo` was missing and has been added to `requirements.txt`.

### Architectural issues found
- No MongoDB integration anywhere (no transcript/decision persistence).
- No structured output extraction or Pydantic validation for natural-language details.
- No technician scheduling, slot uniqueness or transaction-safe conflict handling.
- RAG lexical fallback had no source-aware confidence threshold, so weak matches could be presented as facts.
- Hotel reservation logic (`Reservation`, `RoomCategory`, `seed_inventory`) is tightly coupled to the graph and API.
- Model names in `.env.example` (`gemini-3.5-flash-lite`) are live-provider specific; a generic `GEMINI_MODEL` with backward-compatible fallback is needed.

### Infrastructure that must not be broken
- `backend/app/database/db.py` URL normalization and engine options (PostgreSQL via `psycopg`).
- `shared/gemini_runtime.py` bounded retries and error categorization.
- Frontend utility modules (`audioPipeline.js`, `audioErrors.js`, `streaming.js`, `conversationState.js`) and their passing node tests.

## 2. Reuse / Modify / Replace / Create decisions

### Reuse as-is
- `shared/gemini_runtime.py`
- `backend/app/database/db.py` (extend config constants only)
- `backend/app/services/audio_validation.py`, `sentence_splitter.py`, `rate_limiter.py`
- `frontend/src/audioPipeline.js`, `audioErrors.js`, `streaming.js`, `conversationState.js`, `voicePlayback.js` and their tests
- Frontend Vite/React/TypeScript toolchain and `package-lock.json`
- `tests/test_gemini_runtime.py`, `backend/tests/test_config_model.py` (adapted if needed)

### Modify
- `backend/app/core/config.py` — SevaSetu settings + LangSmith + MongoDB + env aliases.
- `backend/app/services/gemini_service.py` — reuse transcription + error handling, replace hotel system prompt.
- `backend/app/services/rag_service.py` — generalize into `RepairKnowledgeIndex` with source-aware thresholding and Chroma support.
- `backend/app/main.py` — new FastAPI application, routes, lifecycle, dashboard.
- `.env.example`, `.gitignore`, `requirements.txt`, `frontend/package.json`, `frontend/index.html`, `frontend/src/styles.css`, `README.md`.

### Replace
- `backend/app/models/models.py` — SevaSetu operational SQLAlchemy models.
- `backend/app/agent/state.py`, `prompts.py`, `graph.py` — typed `SevaSetuState`, prompt modules, three-agent LangGraph workflow.
- `backend/app/schemas/schemas.py` — Pydantic extraction, scheduling and API schemas.
- `frontend/src/main.tsx` — SevaSetu AI operations dashboard.
- `knowledge_base/` — SevaSetu FAQs, appliance categories, policies and MOCK price list.
- `data/` — remove `hotel_profile.json`; add `training_examples.jsonl`, `mongodb_sample_document.json`.
- `database/schema.sql` — SevaSetu schema/notes for PostgreSQL.
- Tests — replace hotel tests with deterministic SevaSetu tests including 8 mandatory cases.

### Create
- `backend/app/agents/` — `calling_agent.py`, `detail_agent.py`, `decision_agent.py`, `validation.py` (deterministic safety rules).
- `backend/app/services/scheduling_service.py` — transaction-safe PostgreSQL scheduling, slot uniqueness, waiting-list promotion.
- `backend/app/repositories/mongo_repository.py` — MongoDB transcripts/extractions/decisions/escalations.
- `backend/app/ai/llm.py` — LangChain + Gemini structured output & FAQ chains.
- `backend/app/api/sevasetu.py` — simulation, dashboard, RAG, escalation endpoints.
- `scripts/seed_demo.py`, `scripts/demo_schedule_query.sql`, `scripts/mongodb_queries.js`, `scripts/demo_langsmith_traces.py`.
- `docs/TRANSFORMATION_PLAN.md`, `docs/IMPLEMENTATION_STATUS.md`, `docs/test_results.md`, `docs/demo_script.md`, `docs/integration_design.md`, `docs/architecture.mmd`, `docs/langsmith_demo.md`.
- `data/training_examples.jsonl` (exactly 10 examples).

### Remove (hotel business logic, unused after transformation)
- `app.py`, `config.py`, `services/` (Streamlit hotel receptionist), `database/` (enquiries SQL), `data/hotel_profile.json`, `knowledge_base/*` (hotel docs), `scripts/benchmark_local.py`, `scripts/test_gemini.py`, `scripts/test_speech.py`, `tests/` (hotel tests), `backend/app/api/live.py`, `backend/app/agent/live_tools.py`, `backend/app/services/live_provider.py`, `backend/app/services/live_sessions.py`, `backend/app/services/reservation_service.py`, `backend/app/services/conversation_state.py`, `backend/scripts/live_mock_benchmark.py`, hotel-specific backend tests, `frontend/src/liveVoice.js`, `frontend/tests/liveVoice.test.mjs`, `docs/implementation_handoff.md`, `.streamlit/`.

## 3. Proposed SevaSetu architecture

```text
React Dashboard (Vite/TS)
   |  text simulation / keypad / speech upload / RAG FAQ / ops views
   v
FastAPI  (backend/app/main.py + api/sevasetu.py)
   |-- LangGraph workflow (backend/app/agent/graph.py)
   |     START -> load_visit -> calling_agent -> conditional routing
   |            -> detail_agent -> validate -> rag / human_handoff / decision_agent
   |            -> decision_agent -> update_schedule -> persist -> END
   |-- Agents
   |     1. Calling Agent: keypress/correction/no-answer/opt-out
   |     2. Detail Collection Agent: LangChain + Gemini structured output (Hindi/English)
   |     3. Decision & Scheduling Agent: deterministic Python scheduling + one-line reason
   |-- RAG: knowledge_base/ -> RepairKnowledgeIndex (ChromaDB optional + lexical) -> source-aware answers
   |-- PostgreSQL (SQLAlchemy): customers, technicians, visits, technician_slots, waiting_list, call_responses, final_schedule
   |-- MongoDB (pymongo): call_transcripts, extracted_details, agent_decisions, escalations
   |-- LangSmith: tracing via env + @traceable on graph invocation
```

### Scheduling invariants (enforced in deterministic Python + DB constraints)
1. Unique `(technician_id, slot_date, slot_code)` in `technician_slots`; `SELECT ... FOR UPDATE` in booking transactions.
2. Reject `unavailable`, `blocked`, `full` slots and inactive technicians.
3. Never silently overwrite a reserved slot; raise a conflict and offer alternatives / human handoff.
4. Do not invent an exact time from vague preferences.
5. Urgent safety keywords and unresolved conflicts go to human review, never routine auto-scheduling.
6. Every decision records a one-line explanation in PostgreSQL and MongoDB.

## 4. Implementation sequence
1. **Phase 0** — Audit + this plan + initial status doc. *(done)*
2. **Phase 1/5a** — Config, SQLAlchemy models, PostgreSQL seed/tracking, remove hotel logic.
3. **Phase 2/3** — Schemas, deterministic validation, three agents, LangGraph workflow, LangChain/Gemini client.
4. **Phase 5b** — MongoDB repository, representative document, queries.
5. **Phase 4** — Repair knowledge base + source-aware RAG.
6. **Phase 6** — LangSmith tracing configuration and trace demo script.
7. **Phase 1/API** — FastAPI simulation + dashboard endpoints.
8. **Phase 7** — React dashboard + eight mandatory automated test cases + `docs/test_results.md`.
9. **Phase 8/9/10** — JSONL examples, integration design, architecture diagram, demo script, README, final verification.
