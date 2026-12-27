# SevaSetu AI — Implementation Status

Last updated: 2026-12-28

> All changes remain uncommitted in the working tree. No `.git` history, remotes, or branches were modified, and no commits, pushes, or deployments were performed.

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

## Files Changed in This Pass
- `backend/app/agents/validation.py`
- `backend/app/agent/prompts.py`
- `backend/app/agent/graph.py`
- `backend/app/agents/decision_agent.py`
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
- `python -m pytest backend/tests/test_rag_and_mongo.py -v --tb=short`: **11 passed, 0 failed** (`0.15s`) — includes 3 new regression tests and 10-record JSONL schema validation.
- `python -m pytest backend/tests/test_mandatory_cases.py -v --tb=short`: **8 passed, 0 failed** (`0.78s`).
- `python -m pytest backend/tests/test_scheduling_and_api.py -v --tb=short`: **11 passed, 0 failed** (`1.36s`).
- `node --test frontend/tests/conversationState.test.mjs frontend/tests/voicePlayback.test.mjs`: **18 passed, 0 failed** (`334.14ms`).
- `npm --prefix frontend run build`: **succeeded** (`439ms`).
- `data/mongodb_sample_document.json` validation: **OK** (`1=confirm`, `2=cancel`, `3=reschedule`).
- `git diff --check`: **clean** (exit code 0).

## Remaining External Service Limitations (Unverified Live)
- **Live Gemini API** (`GEMINI_API_KEY` not set): live `ChatGoogleGenerativeAI` structured extraction, FAQ generation, semantic embeddings (`RAG_USE_SEMANTIC=true`), and `/api/simulation/audio` speech transcription remain unverified.
- **Live PostgreSQL** (`DATABASE_URL` not set): currently uses logged SQLite dev fallback (`data/sevasetu_dev.db`); PostgreSQL partial unique index (`uq_active_slot_booking`) and `SELECT ... FOR UPDATE` row locking require a live PostgreSQL instance to verify.
- **Live MongoDB** (`MONGODB_URI` not set): reports `configured()==False`; tests use `InMemoryMongoRepository`.
- **Live LangSmith** (`LANGSMITH_API_KEY` not set): `scripts/demo_langsmith_traces.py` runs offline only and does not upload remote traces without credentials.
