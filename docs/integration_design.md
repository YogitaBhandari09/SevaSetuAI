# SevaSetu AI — Integration Design

## 1. Dual-database responsibility split

| Store | Purpose | Key entities / collections |
|---|---|---|
| **PostgreSQL** (`DATABASE_URL`, via SQLAlchemy 2.0 + `psycopg`) | Transactional operational state and scheduling invariants | `customers`, `technicians`, `visits`, `technician_slots`, `waiting_list`, `call_responses`, `final_schedule` |
| **MongoDB** (`MONGODB_URI`, via `pymongo`) | Documentary record of conversations, extracted JSON, reasoning, and escalations | `call_transcripts`, `extracted_details`, `agent_decisions`, `escalations` |

When `DATABASE_URL` is unset, `backend/app/database/db.py` logs a warning and falls back to a local SQLite file (`data/sevasetu_dev.db`). When `MONGODB_URI` is unset, `MongoRepository.configured()` returns `False` and does **not** silently substitute PostgreSQL or local JSON files.

## 2. Scheduling invariants (deterministic Python + DB constraints)

- Unique `(technician_id, slot_date, slot_code)` constraint on `technician_slots`.
- Row-level locking during booking transactions in PostgreSQL.
- `unavailable`, `blocked`, and `full` slots and inactive technicians are never assigned.
- Ambiguous time preferences never invent an exact slot time.
- Urgent safety signals (e.g., burning smell, sparks, smoke) route to human review, never routine auto-scheduling.
- Every scheduling outcome stores a one-line explanation in PostgreSQL and MongoDB.

## 3. Knowledge retrieval (RAG)

- Source documents live under `knowledge_base/` (appliance categories, policies, FAQs, and MOCK price list).
- `RepairKnowledgeIndex` loads Markdown and JSON chunks with source metadata.
- Lexical retrieval works offline by default; optional semantic retrieval uses ChromaDB + Gemini embeddings (`RAG_USE_SEMANTIC=true`).
- Queries scoring below `RAG_MIN_SCORE` (default `0.18`) return no excerpts so the agent refuses rather than fabricating prices or policies.

## 4. LangGraph orchestration & LangSmith tracing

- `backend/app/agent/graph.py` implements a typed `StateGraph` coordinating the Calling Agent, Detail Collection Agent, deterministic validator, RAG lookup, Decision & Scheduling Agent, and persistence.
- `backend/app/core/config.py` forwards `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT`, and `LANGSMITH_TRACING` into standard environment variables so LangChain and LangGraph emit traces automatically when credentials are present.

## 5. Graceful degradation without external credentials

| Dependency | With credentials/service | Without credentials/service |
|---|---|---|
| Gemini LLM | Live `ChatGoogleGenerativeAI` structured output | Deterministic `offline_extractor.py` (in tests and offline demo) |
| PostgreSQL | Configured `DATABASE_URL` (`postgresql+psycopg://`) | Logged SQLite dev fallback (`data/sevasetu_dev.db`) |
| MongoDB | Live `pymongo` collections and indexes | Explicitly unconfigured (`mongo_configured: false`); tests use `InMemoryMongoRepository` |
| LangSmith | Remote traces in `LANGSMITH_PROJECT` | Tracing disabled cleanly without failing workflow execution |
