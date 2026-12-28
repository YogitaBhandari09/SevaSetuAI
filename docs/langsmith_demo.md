# SevaSetu AI — LangSmith Tracing Guide

LangSmith tracing is configured via environment variables in `backend/app/core/config.py`.

> **Important**: Running `scripts/demo_langsmith_traces.py` **offline** (without `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true`) executes the workflow locally only and does **not** upload any remote traces to LangSmith. Never treat offline console output as proof of remote trace upload.

## 1. Required environment variables

Set these in your local `.env` (never commit real keys):

```env
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_WORKSPACE_ID=your_workspace_uuid
LANGSMITH_PROJECT=SevaSetuAI
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com
```

`LANGSMITH_ENDPOINT` must match the hostname shown in your LangSmith browser URL:

| Browser hostname | API endpoint |
|---|---|
| `smith.langchain.com` (US) | `https://api.smith.langchain.com` |
| `eu.smith.langchain.com` (EU) | `https://eu.api.smith.langchain.com` |
| `apac.smith.langchain.com` (APAC) | `https://apac.api.smith.langchain.com` |
| AWS-dedicated deployment | `https://aws.api.smith.langchain.com` |

Key prefixes identify the token type (`lsv2_pt` = personal token, `lsv2_sk` = service key).
The installed LangSmith SDK (`0.14.17`) reads `LANGSMITH_WORKSPACE_ID` and sends the
`X-Tenant-Id` header automatically; do not invent custom authorization headers. If the
workspace ID is omitted, the token's default workspace is used. On HTTP 403, verify the
endpoint region, workspace membership/ID, key active status, and any organization IP
allowlist before regenerating keys.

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

1. Open your LangSmith browser URL (the hostname matching `LANGSMITH_ENDPOINT`) and select the project matching `LANGSMITH_PROJECT` (`SevaSetuAI`).
2. Locate the **successful** `sevasetu_call_workflow` runs and inspect:
   - Child node spans traversed (`load_customer_and_visit`, `calling_agent`, `detail_collection_agent`, `validate_extracted_details`, `human_handoff_node`, `decision_agent`, `persist_and_end`).
   - Structured extraction payload, validation status, and `decision_reason`.
3. Filter by **Error** status (or open the `CALL-ERR-DEMO` run) to inspect the **failed** trace:
   - Confirm the `load_customer_and_visit` child span displays the `ValueError: Visit 999999 not found.` exception and stack trace.
   - Confirm the outer `invoke_workflow` span captured the safe `human_review` containment response.
4. No remote trace URLs or IDs are pre-populated, generated, or fabricated in this repository;
   record actual trace URLs/IDs only after running with live credentials and observing them in
   the LangSmith dashboard. A demo video is also not included; record one only from a real run.
