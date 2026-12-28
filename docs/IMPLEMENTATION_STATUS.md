# SevaSetu AI — Implementation Status

Last updated: 2026-12-28

> **Current voice/UI pass:** the working tree has uncommitted changes for the microphone/audio
> pipeline and product UI redesign described in the section below. Git history contains two
> earlier commits (`4285f28` initial, `a2be8a1` MongoDB recursion fix); no commits, pushes, or
> deployments were performed for this pass. Earlier historical notes in this file are retained
> for audit context.

## Latest pass (uncommitted): voice pipeline + product UI

- **Backend audio handling** (`backend/app/services/audio_validation.py`,
  `backend/app/services/gemini_service.py`, `backend/app/services/runtime_status.py`,
  `backend/app/api/sevasetu.py`, `backend/app/ai/llm.py`, `backend/app/main.py`):
  - Added `audio/m4a`, `audio/x-m4a`, `audio/aac`, `audio/wave` handling; browser MIME aliases
    normalize to canonical Gemini types (`audio/mp4` → `audio/m4a`, `audio/x-wav` → `audio/wav`).
  - Audio uploads are read in bounded 1 MB chunks and rejected early above `MAX_AUDIO_BYTES`;
    validation errors are stage-specific (`413` too large, `415` unsupported format, `400` too
    short/invalid content).
  - Added `POST /api/simulation/transcribe` (recognized text only) while keeping
    `POST /api/simulation/audio` compatible. Both route text through the existing LangGraph
    workflow and preserve the call language.
  - Gemini transcription errors map distinctly (`503` not configured/temporary outage, `429`
    quota, `504` timeout, `422` empty transcript, `502` provider failure); raw audio is not
    logged or persisted, and temporary upload files are deleted.
  - Gemini runtime status is tracked separately from configuration and exposed via health and
    dashboard fields; MongoDB reachability is reported separately from configuration and
    `get_escalations()` is skipped when unreachable.
  - CORS allowlist includes the production Vercel origin (`https://seva-setu-ai-plum.vercel.app`),
    `FRONTEND_URL`, and localhost dev origins for JSON and multipart audio.
- **Frontend voice + product UI** (`frontend/src/audioPipeline.js`, `audioErrors.js`,
  `apiConfig.js`, `main.tsx`, `styles.css`):
  - Runtime support checks for secure context, `getUserMedia`, and `MediaRecorder`; ordered MIME
    selection for Chromium/Firefox/Safari; direct raw upload for supported formats with WAV only
    as fallback; 60-second max, minimum duration, size checks; guaranteed track/timer cleanup.
  - Voice stages displayed (Ready, Recording, Uploading, Transcribing, Processing,
    Completed/Error) with elapsed timer; recognized Hindi/English transcript card shown before
    the agent response; stage-specific error messages; duplicate submit/record guards; no fake
    transcript on failure.
  - Product identity updated to **SevaSetu — Home Appliance Service Coordination** with a
    visible **Demo Mode** label and "no real calls" copy; internship/assignment text removed.
  - Truthful service pills derived from `/api/health` + dashboard (PostgreSQL vs SQLite fallback;
    MongoDB connected/unreachable/not configured; Gemini configured vs last live request
    state; LangSmith tracing on/off; RAG semantic vs keyword fallback).
  - Customer/technician info, call-flow checklist, decision trace, responsive/mobile layout,
    loading/empty/error states, and escalation/MongoDB caveats.
- **Deployment config:** production builds use `VITE_API_URL` or documented Render fallback and
  do not contain a localhost API fallback; docs updated for Vercel/Render env vars, diagrams,
  PostgreSQL schema, voice flow, and truthful checks.
- **Verification in this pass (mocked/offline):**
  - `python -m pytest backend/tests/test_audio_api.py -q --tb=short`: **9 passed**.
  - `npm --prefix frontend test`: **50 passed, 0 failed**.
  - `npm --prefix frontend run build`: **succeeded**; production bundle contains the Render API
    URL and **no `127.0.0.1:8000` fallback**.
  - Full backend suite and `git diff --check`: see `docs/test_results.md` (updated after this pass).
- **Not verified by this pass (requires real run/action):**
  - Deployed Vercel/Render sites still serve the previous build until explicitly redeployed;
    production env values in hosting dashboards are not changed by this repo pass.
  - Live browser microphone E2E after redeploy (especially Safari/iOS MP4/AAC capture) and live
    Gemini audio transcription on Render; local Windows host cannot test Safari.
  - Live MongoDB Atlas connectivity remains externally blocked by the server-side TLS rejection
    recorded below; no workaround was applied.
  - Live LangSmith traces of the new voice turn and a demo video were not generated here.

> Historical notes below this point describe earlier passes and retain their original
> timestamps/results; they are not re-verified by the current working-tree changes.

## Six Targeted Audit Fixes Completed

1. **Hindi/English ambiguity detection fixed**
   - `backend/app/agents/validation.py`: corrected `"कभी\s*also|"` -> `"कभी\s*भी|कभी|"` in `VAGUE_TIME_RE`.
   - `backend/app/agent/prompts.py`: corrected `"कभीAlso"` -> `"कभी भी"` in `EXTRACTION_SYSTEM_PROMPT`.
   - Added regression test `test_hindi_and_english_ambiguous_time_detection`.
2. **LangGraph FAQ routing from `detail_collection_agent` fixed**
   - `backend/app/agent/graph.py`: added `route_after_detail_collection` conditional edge routing `is_faq=True` to `rag_node` and normal detail collection to `validate_extracted_details`.
   - Added regression test `test_detail_collection_faq_routes_to_rag_node`.
3. **Duplicate MongoDB escalation removed**
   - `backend/app/agents/decision_agent.py`: removed redundant `mongo.save_escalation(...)` call for `unsupported_faq` (already persisted by `human_handoff_node`).
   - Added regression test `test_unsupported_faq_creates_single_mongo_escalation`.
4. **Sample MongoDB document keypad mapping corrected**
   - `data/mongodb_sample_document.json`: updated prompt text and keypress example to match the actual Calling Agent (`1=confirm`, `2=cancel`, `3=reschedule`).
5. **Obsolete hotel/resort branding cleaned up**
   - `frontend/package-lock.json`: updated `"name"` from `"resortvoice-ai"` to `"sevasetu-ai"` (matching `frontend/package.json`).
   - `frontend/tests/conversationState.test.mjs` & `frontend/tests/voicePlayback.test.mjs`: replaced hotel/resort test strings with SevaSetu AI strings.
   - `backend/app/services/gemini_service.py`: removed VoxoraAI reference from module docstring comment.
   - `backend/app/services/scheduling_service.py` & `data/training_examples.jsonl`: replaced `"31 Palm Grove"` address with `"31 Gulmohar Heights"`.
   - `docs/TRANSFORMATION_PLAN.md`: preserved as-is so the historical derivation from an existing codebase remains accurately documented.
6. **LangSmith trace instructions improved**
   - `docs/langsmith_demo.md`: documented reproducible steps for both a **successful** trace (`scripts/demo_langsmith_traces.py`) and a **failed** trace (`visit_id=999999` raising `ValueError`), required env vars, dashboard verification, and explicit note that offline runs do **not** upload remote traces.
7. **MongoDB repository infinite recursion fixed (improved)**
   - `backend/app/repositories/mongo_repository.py`: `db` property now uses an `_indexing_in_progress` guard flag (set before calling `ensure_indexes()`, cleared in `finally`) to prevent recursion while allowing retries after failure. `ensure_indexes()` uses `self._db` directly instead of `self.db`/`self._get_database()`, eliminating any call path through the `db` property. `_indexes_ready` is only set to True after successful index creation — failures are caught and logged without permanently marking indexes as ready. `ping()` remains read-only (uses `_get_database()`, never `self.db`).

## Files Changed in This Pass
- `backend/app/agents/validation.py`
- `backend/app/agent/prompts.py`
- `backend/app/agent/graph.py`
- `backend/app/agents/decision_agent.py`
- `backend/app/repositories/mongo_repository.py`
- `backend/app/services/gemini_service.py`
- `backend/app/services/scheduling_service.py`
- `backend/tests/test_rag_and_mongo.py`
- `data/mongodb_sample_document.json`
- `data/training_examples.jsonl`
- `frontend/package-lock.json`
- `frontend/tests/conversationState.test.mjs`
- `frontend/tests/voicePlayback.test.mjs`
- `docs/langsmith_demo.md`
- `docs/IMPLEMENTATION_STATUS.md`

## Targeted Verification Results
- `python -m pytest backend/tests/test_rag_and_mongo.py -v --tb=short`: **12 passed, 0 failed** — includes `test_mongo_repository_initializes_indexes_without_recursion`.
- `python -m pytest -q`: **39 passed, 0 failed** (full backend suite).
- Targeted recursion guard test (simulates production bug where `ensure_indexes()` calls `self.db`): **PASSED** — no infinite recursion, 10 indexes created exactly once, failed creation allows retry, `_indexes_ready` only set after success.
- Unreachable MongoDB handling: **PASSED** — `ping()` returns False, `db` property returns without recursion, index creation failure caught and logged.
- `npm --prefix frontend test`: **39 passed, 0 failed**.
- `npm --prefix frontend run build`: **succeeded**.
- `git diff --check`: **clean** (exit code 0).

## Remaining External Service Limitations (Unverified Live)
- The original offline-only notes above were superseded by the live integration checks recorded below.

## Live Integration Readiness — 2026-12-28

`python scripts/check_integrations.py --live` results after configuration:

| Service | Status | Sanitized detail |
|---|---|---|
| Gemini (`gemini-3.5-flash`) | OK | Live model metadata probe succeeded; no generation/embedding call made. |
| Neon PostgreSQL (`psycopg`) | OK | Connection and schema verified (7 tables present). |
| MongoDB Atlas | Connection failed | TLS handshake rejected by all 3 Atlas shards (`tlsv1 alert internal error`). DNS+TCP work; TLS is server-side rejected. Not a client code or credential issue. |
| LangSmith | OK (403 resolved) | Authenticated on `https://aws.api.smith.langchain.com` with `lsv2_pt` personal token; `LANGSMITH_WORKSPACE_ID` unset so the token's default workspace is used. |

### LangSmith 403 resolution
- Cause: `LANGSMITH_ENDPOINT` pointed at `https://api.smith.langchain.com` while the account's confirmed host is `https://aws.api.smith.langchain.com`; `.env` also contained an `hhttps://` typo in that line.
- Fix: `backend/app/core/config.py` now supports and exports `LANGSMITH_WORKSPACE_ID` (SDK `0.14.17` sends `X-Tenant-Id` automatically) and defaults `LANGSMITH_ENDPOINT` to the verified AWS host; `scripts/check_integrations.py` passes `workspace_id` explicitly and reports actionable 403/401 diagnostics; `.env`, `.env.example`, `docs/LIVE_INTEGRATION_SETUP.md`, and `docs/langsmith_demo.md` updated.
- Workspace scoping: if a specific workspace UUID is required, set `LANGSMITH_WORKSPACE_ID` in `.env`; no custom authorization headers were added.

### Remote trace verification (not offline-only)
- Project `SevaSetuAI` visible on `https://aws.api.smith.langchain.com` (`project_id=51fb52fe-e95a-45eb-b305-a4980628b498`).
- `python scripts/demo_langsmith_traces.py` -> 3 successful `sevasetu_call_workflow` root runs confirmed remotely, including `01a2bba9-cb0a-7b09-9db6-ae3a29d8be5f` and `01a2bba9-8aa5-7e33-8462-15788df7092c`.
- Failed execution (`visit_id=999999`, `ValueError: Visit 999999 not found.`) -> 2 remote error runs confirmed: `load_customer_and_visit` (`01a2bba9-cbb3-744c-8d60-0d6ad73bec29`, status `error`) and `LangGraph` (`01a2bba9-cbb0-7072-b750-d243d4fc3062`, status `error`).
- Tests: `python -m pytest -q` -> 39 passed. Git history untouched (1 commit); no commits, pushes, or deployments.

## Code Fixes Applied in This Debugging Session

### 1. `backend/app/repositories/mongo_repository.py` — `ping()` made read-only
**Root cause:** `MongoRepository.ping()` accessed `self.db`, whose property getter automatically calls `ensure_indexes()` — a write operation that creates indexes. This meant the integration checker's "ping" was unexpectedly creating/modifying database objects.

**Fix:** Changed `ping()` to use `self._get_database()` instead of `self.db`, so it sends only a `ping` command without triggering index creation. Index initialization remains available via `repo.ensure_indexes()` or `python scripts/init_databases.py`.

### 2. `scripts/check_integrations.py` — MongoDB check separated read-only from initialization
**Root cause:** `check_mongodb()` accessed `repo.db` for collection/index inspection, which triggered `ensure_indexes()` — an unexpected side effect in a read-only connectivity checker.

**Fix:** Changed `database = repo.db` to `database = repo._get_database()` for the inspection portion, so the live checker never creates indexes or collections. Added documentation that index initialization is a separate operation.

## End-to-End Verification Status (Phase 2 live; Phases 3/4/5/6/8 blocked by environment network outage)

### Phase 2 — Real Gemini invocation (VERIFIED — live generation)
- `SevaSetuLLM` mode: `gemini`, model `gemini-3.5-flash` (actual generation, not metadata-only).
- Hindi: `"मेरी washing machine पानी leak कर रही है। घर के पास SBI बैंक है और मैं दोपहर 2 से 4 बजे उपलब्ध हूं।"`
  → `{appliance: washing_machine, problem: water_leakage, address: None, landmark: SBI Bank, preferred_time_slot: 14:00-16:00, language: hi, is_urgent: False, requires_human: False}` — Pydantic `RepairExtraction.model_validate` OK.
- English equivalent → identical structured result (`language: en`).
- Malformed/incomplete responses: vague slot → `preferred_time_slot=None` (no invention); invalid `language`/`preferred_time_slot` type → Pydantic `ValidationError` re-raised (no silent fact injection).

### Phase 7 — Frontend (VERIFIED — offline)
- `npm --prefix frontend run build`: **succeeded** (`dist/` produced).
- `npm --prefix frontend test`: **39 passed, 0 failed**.
- Backend `uvicorn backend.app.main:app --reload`: **NOT started** — lifespan calls `Base.metadata.create_all` + `seed_demo_data` which require the Neon `DATABASE_URL`, currently unreachable (see blocker below). API health/dashboard/simulation endpoints therefore not exercised against a running server.

### Environment blocker (external services, not application)
- **Neon PostgreSQL**: Previously had DNS failure, now resolved — `check_integrations.py --live` reports PostgreSQL OK, 7 tables present. DNS and TCP both work.
- **MongoDB Atlas**: DNS (SRV) resolves to 3 shard hosts; TCP port 27017 connects on all 3; **TLS handshake fails** with `tlsv1 alert internal error` on every shard. Confirmed on both Python 3.10 (OpenSSL 1.1.1s) and Python 3.13 (OpenSSL 3.0.18) — this is **not** a client Python/OpenSSL version issue. No proxy configured. certifi CA bundle present. System clock current.
  - **Classification: TLS failure / service-side rejection.** The Atlas server itself sends the internal error alert during handshake.
  - **Required external action:** Confirm the MongoDB Atlas cluster is not paused; check the Atlas cluster's TLS/network configuration; retry from the same network later. Do not disable TLS verification. Do not replace hostnames with IP addresses. Do not modify the Atlas network access list to allow all IPs.

### Temporary schema note
- Created isolated Neon schema `sevasetu_e2e_tmp` (separate from production `public`) and seeded demo tables there while connectivity was available. It contains seed/demo data only; no E2E synthetic test records were written (Phase 3 script failed at first `commit` once DNS broke). Cleanup of this isolated schema is pending network recovery; production `public` data was never modified.

### Git
- `git rev-list --count HEAD` -> 1 commit (`Initial commit: SevaSetu AI`). Working tree has uncommitted changes only; no commits, pushes, or deployments.

## Conclusion
- **Verified working:** Gemini generation (`gemini-3.5-flash`), Neon PostgreSQL (7 tables, read-only), LangSmith (authenticated, remote traces confirmed), frontend build + 39 tests, backend 39 tests.
- **Code fixed but not live-verified:** `MongoRepository.ping()` and `check_integrations.py` MongoDB check — read-only separation implemented correctly, but cannot be live-verified until Atlas TLS is restored.
- **Blocked by external infrastructure:** MongoDB Atlas TLS handshake (`tlsv1 alert internal error` on all 3 shards). Root cause is server-side Atlas cluster state or network TLS interference, not application code or credentials. Full end-to-end verification cannot be claimed complete until Atlas connectivity is restored.

### Network Diagnostics Results (read-only; no code/credential/database changes)

Extracted hostnames (no secrets displayed):
- Neon: `ep-red-dream-bsgx4fn2-pooler.c-7.ap-southeast-1.aws.neon.tech`, default port 5432
- MongoDB: `sevasetuai.xlmmxhx.mongodb.net` (SRV scheme), default port 27017

DNS resolution:
- Neon hostname (A): **FAIL** — no records returned; `getaddrinfo` error 11001 persists after `ipconfig /flushdns` attempt (flush requires elevation, not forced). Network DNS resolver: `10.169.72.246` (WiFi 2).
- MongoDB cluster hostname (A): no direct A record.
- MongoDB SRV (`_mongodb._tcp.sevasetuai.xlmmxhx.mongodb.net`): **OK** — 3 SRV records returned (all priority 0, weight 0, port 27017):
  - `ac-kasxb36-shard-00-00.xlmmxhx.mongodb.net`
  - `ac-kasxb36-shard-00-01.xlmmxhx.mongodb.net`
  - `ac-kasxb36-shard-00-02.xlmmxhx.mongodb.net`

TCP connectivity:
- Neon:5432 — not testable (DNS fails first).
- MongoDB shards:27017 — **OK** on all 3 shards.
- `aws.api.smith.langchain.com`:443 — **OK** (LangSmith reachable).

TLS:
- System clock: current (2026-12-28T10:36:55Z); not a clock issue.
- certifi CA bundle present; OpenSSL 1.1.1s.
- MongoDB TLS handshake to all 3 shards: **FAIL** — `tlsv1 alert internal error` (server-generated TLS alert on every shard). Not a client certificate/hostname/clock problem.

Classification & recommended corrective action:
- Neon PostgreSQL: **DNS failure** — smallest action: confirm the Neon project/serverless pooler endpoint is active and the hostname is correct; test from an alternate network/DNS resolver; possible paused project or removed pooler DNS.
- MongoDB Atlas: **TLS failure / service-side rejection** — DNS+TCP work, TLS rejected by server (`tlsv1 alert internal error`). Smallest action: retry later (transient server-side); confirm Atlas cluster is not paused; do not disable TLS verification.
- LangSmith: reachable (no action needed).

Git: `git rev-list --count HEAD` -> 1 commit (`Initial commit: SevaSetu AI`). Working tree uncommitted; no commits, pushes, or deployments. Temporary Neon schema `sevasetu_e2e_tmp` preserved; production `public` data never modified.

## Deployment Readiness

**Render backend readiness: YES** (with MongoDB degraded gracefully)

- **Dockerfile**: `python:3.10-slim`, `pip install -r requirements.txt`, `uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}` — no changes needed.
- **Startup**: FastAPI lifespan only initializes PostgreSQL (`Base.metadata.create_all` + `seed_demo_data`). No MongoDB initialization at startup — MongoDB is lazily accessed per-request via `get_mongo_dependency()`.
- **Health endpoint** (`/api/health`): Calls `mongo.ping()` which is read-only. If MongoDB is unreachable, returns `mongodb.reachable: false` with HTTP 200 — does not prevent the backend from starting or serving requests.
- **All MongoDB read/write operations** (`save_transcript`, `save_extraction`, `save_agent_decision`, `save_escalation`, `get_*`) catch `PyMongoError` and return `None`/empty results — failures degrade gracefully without crashing unrelated functionality.
- **Required environment variables** (values never disclosed): `MONGODB_URI`, `MONGODB_DB`, `MONGODB_SERVER_SELECTION_TIMEOUT_MS`, `DATABASE_URL`, `GEMINI_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`.

## Conclusion


