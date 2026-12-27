# SevaSetu AI — Verification & Test Results

Date: 2026-12-28

All tests were executed in separate, targeted commands using mocked/offline dependencies (no live Gemini, PostgreSQL, MongoDB, or LangSmith credentials required).

## Backend tests (`pytest`)

Each test file was run individually with visible output (`-v --tb=short`):

| File | Command | Collected | Passed | Failed | Runtime |
|---|---|---:|---:|---:|---:|
| `backend/tests/test_mandatory_cases.py` | `python -m pytest backend/tests/test_mandatory_cases.py -v --tb=short` | 8 | 8 | 0 | 0.73s |
| `backend/tests/test_rag_and_mongo.py` | `python -m pytest backend/tests/test_rag_and_mongo.py -v --tb=short` | 8 | 8 | 0 | 0.09s |
| `backend/tests/test_scheduling_and_api.py` | `python -m pytest backend/tests/test_scheduling_and_api.py -v --tb=short` | 11 | 11 | 0 | 1.07s |
| **Total** | | **27** | **27** | **0** | **1.89s** |

*(Each pytest process took ~12–14s total wall time due to Python/FastAPI/LangGraph/Chroma imports.)*

### Mandatory 8 scenarios verified
1. `test_case_1_wrong_key_7` — PASSED
2. `test_case_2_no_answer` — PASSED
3. `test_case_3_confirm_then_correction_cancel` — PASSED
4. `test_case_4_ambiguous_time` — PASSED
5. `test_case_5_already_full_slot` — PASSED
6. `test_case_6_burning_smell_urgent` — PASSED
7. `test_case_7_unsupported_price_question` — PASSED
8. `test_case_8_do_not_call_again` — PASSED

### Warning noted
- `DeprecationWarning` inside `fastapi/telemetry/_api.py` (`opentelemetry._logs` deprecated in favor of `opentelemetry.logs`). Non-blocking.

## Frontend unit tests (`node --test`)

Run separately from backend tests:

- Command: `npm --prefix frontend test` (`node --test tests/*.test.mjs`)
- Result: **39 passed, 0 failed, 0 skipped** in `328.72ms`

## Frontend production build

- Command: `npm --prefix frontend run build` (`tsc -b && vite build`)
- Result: **succeeded** in `1.07s` (`dist/` bundle generated cleanly)

## External services not live-tested
- Live Gemini API (`GEMINI_API_KEY` not set)
- Live PostgreSQL (`DATABASE_URL` not set; SQLite dev fallback and in-memory test DB used)
- Live MongoDB (`MONGODB_URI` not set; `InMemoryMongoRepository` used in tests)
- Live LangSmith (`LANGSMITH_API_KEY` not set)
