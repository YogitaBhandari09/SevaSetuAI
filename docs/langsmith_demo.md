# SevaSetu AI — LangSmith Tracing Guide

LangSmith tracing is configured via environment variables in `backend/app/core/config.py`.

> **Important**: Running `scripts/demo_langsmith_traces.py` **offline** (without `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true`) executes the workflow locally only and does **not** upload any remote traces to LangSmith. Never treat offline console output as proof of remote trace upload.

## 1. Required environment variables

Set these in your local `.env` (never commit real keys):

```env
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_PROJECT=SevaSetuAI
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
```

Verify the environment is active before running:

```powershell
python -c "from backend.app.core.config import service_status, LANGSMITH_PROJECT; print(service_status(), LANGSMITH_PROJECT)"
```

Expected: `langsmith_tracing=True`.

## 2. Generating a successful LangSmith trace

```powershell
python scripts/demo_langsmith_traces.py
```

The script invokes `invoke_workflow` (decorated with `@traceable(name="sevasetu_call_workflow", run_type="chain")`) on two representative cases against an isolated in-memory SQLite database:
1. `trace-demo-wrong-key` (invalid keypad entry `7` handled by `calling_agent`)
2. `trace-demo-urgent` (burning smell escalated by `detail_collection_agent` -> `validate_extracted_details` -> `human_handoff_node` -> `decision_agent`)

## 3. Generating a failed LangSmith trace (genuine execution error)

To verify error visibility in LangSmith using a real workflow failure (without modifying production code), invoke `invoke_workflow` with an invalid `visit_id` (e.g., `999999`) so `load_customer_and_visit` raises `ValueError: Visit 999999 not found.`:

```powershell
python -c "from backend.app.agent.graph import invoke_workflow, build_dependencies; from backend.app.database.db import SessionLocal; db = SessionLocal(); invoke_workflow({'session_id':'ERR-DEMO','call_id':'CALL-ERR-DEMO','visit_id':999999,'language':'en','input_type':'text','user_input':'confirm','stage':'calling','transcript':[],'dependencies':build_dependencies(db)})"
```

Note: `invoke_workflow` catches the exception, logs it, and returns a `human_review` fallback state. Because the exception occurs inside the traced child node (`load_customer_and_visit`), the child run records the real `ValueError` traceback in LangSmith.

## 4. Verifying both traces in the LangSmith dashboard

1. Open LangSmith (`https://smith.langchain.com`) and select the project matching `LANGSMITH_PROJECT` (`SevaSetuAI`).
2. Locate the **successful** `sevasetu_call_workflow` runs and inspect:
   - Child node spans traversed (`load_customer_and_visit`, `calling_agent`, `detail_collection_agent`, `validate_extracted_details`, `human_handoff_node`, `decision_agent`, `persist_and_end`).
   - Structured extraction payload, validation status, and `decision_reason`.
3. Filter by **Error** status (or open the `CALL-ERR-DEMO` run) to inspect the **failed** trace:
   - Confirm the `load_customer_and_visit` child span displays the `ValueError: Visit 999999 not found.` exception and stack trace.
   - Confirm the outer `invoke_workflow` span captured the safe `human_review` containment response.
4. No remote trace IDs are pre-populated in this repository; record actual trace URLs/IDs only after running with live credentials.
