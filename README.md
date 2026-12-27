# SevaSetu AI

SevaSetu AI is a multilingual (Hindi/English) appliance repair calling simulation and technician scheduling demo built with FastAPI, LangGraph, LangChain, PostgreSQL (SQLAlchemy), MongoDB (`pymongo`), source-aware RAG, and React + TypeScript + Vite.

All customer names, phone numbers, addresses, technicians, schedules, and prices in this repository are **MOCK demo data**.

## Key features

- **Three-agent LangGraph workflow** (`backend/app/agent/graph.py`):
  1. **Calling Agent** (`backend/app/agents/calling_agent.py`): keypad responses, corrections, no-answer retry/escalation, and opt-out ("do not call again").
  2. **Detail Collection Agent** (`backend/app/agents/detail_agent.py`): structured Hindi/English detail extraction via LangChain + Gemini, with deterministic offline fallback (`backend/app/ai/offline_extractor.py`).
  3. **Decision & Scheduling Agent** (`backend/app/agents/decision_agent.py`): deterministic Python scheduling rules, safety escalation, conflict handling, and one-line explanations.
- **Deterministic safety & scheduling invariants**: unique `(technician_id, slot_date, slot_code)` slot constraint, row locks in PostgreSQL, no silent overwrites, no invented times from vague preferences, and human review for urgent safety signals (e.g., burning smell).
- **Source-aware RAG** (`backend/app/services/rag_service.py`): serves cited answers from `knowledge_base/` with lexical fallback by default and optional ChromaDB + Gemini embeddings (`RAG_USE_SEMANTIC=true`). Refuses unsupported questions below `RAG_MIN_SCORE`.
- **Dual database design**:
  - **PostgreSQL** (`DATABASE_URL`): operational tables (`customers`, `technicians`, `visits`, `technician_slots`, `waiting_list`, `call_responses`, `final_schedule`), with a logged SQLite dev fallback (`data/sevasetu_dev.db`) when `DATABASE_URL` is unset.
  - **MongoDB** (`MONGODB_URI`): documentary collections (`call_transcripts`, `extracted_details`, `agent_decisions`, `escalations`). Reports unconfigured cleanly when `MONGODB_URI` is unset.
- **Optional LangSmith tracing**: configured via `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_TRACING`, and `LANGSMITH_ENDPOINT`.
- **Operations dashboard** (`frontend/`): React + TypeScript + Vite UI for simulation, technician schedules, waiting list, escalations, and RAG queries.

## Quick start

### Backend

```powershell
pip install -r requirements.txt
python scripts/seed_demo.py
uvicorn backend.app.main:app --reload
```

### Frontend

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

Open `http://localhost:5173`.

## Running tests

Run backend and frontend test suites separately:

```powershell
# Backend (individual files for fast feedback)
python -m pytest backend/tests/test_mandatory_cases.py -v --tb=short
python -m pytest backend/tests/test_rag_and_mongo.py -v --tb=short
python -m pytest backend/tests/test_scheduling_and_api.py -v --tb=short

# Frontend
npm --prefix frontend test
npm --prefix frontend run build
```

See [docs/test_results.md](docs/test_results.md) for the latest recorded results.

## Documentation

- [Transformation Plan](docs/TRANSFORMATION_PLAN.md)
- [Implementation Status](docs/IMPLEMENTATION_STATUS.md)
- [Integration Design](docs/integration_design.md)
- [Architecture Diagram](docs/architecture.mmd)
- [Test Results](docs/test_results.md)
- [LangSmith Demo Guide](docs/langsmith_demo.md)
- [Demo Script](docs/demo_script.md)
