# SevaSetu — Verification & Test Results

Date: 2026-12-28

These are the results of the latest local verification run for the uncommitted voice-pipeline and
product-UI changes. Backend tests use isolated in-memory SQLite, mocked LLM/audio providers, and
an in-memory Mongo repository; no live paid API calls were made by the test suite.

## Backend tests (`pytest`)

| Command | Scope | Result | Runtime |
|---|---|---|---:|
| `python -m pytest backend/tests/test_audio_api.py -q --tb=short` | Focused audio validation, transcription/audio endpoints, service fields, Gemini runtime status | **9 passed, 0 failed** | 30.73s |
| `python -m pytest backend/tests -q --tb=short` | Full backend suite (mandatory 8 cases, RAG/Mongo, scheduling/API, Gemini config, audio API) | **48 passed, 0 failed, 1 warning** | 66.10s |

- The single warning is a non-blocking `DeprecationWarning` from
  `fastapi/telemetry/_api.py` (`opentelemetry._logs` deprecated in favor of `opentelemetry.logs`).
- New focused tests cover:
  - MIME normalization (`audio/mp4;codecs=...` / `audio/x-m4a` → `audio/m4a`, `audio/x-wav` →
    `audio/wav`, WebM/Ogg/WAV) and stage-specific errors: `415` unsupported, `413` too large,
    `400` too short / invalid content.
  - `POST /api/simulation/transcribe` returning recognized text and preserving language, followed
    by `POST /api/simulation/turn` sending that exact text through the existing LangGraph
    workflow.
  - One-step `POST /api/simulation/audio` success and error mapping (`503` not configured, `504`
    timeout, `422` empty transcript, `503` temporary outage, `502` provider failure/unexpected
    exception, no leaked provider payload, `404` missing session).
  - Bounded upload rejection before transcription, health/dashboard truthful fields
    (`tables_ready`, `last_request`, `mongodb_reachable`, `gemini_last_request`), and Gemini
    runtime success/failure ordering.

## Frontend unit tests (`node --test`)

- Command: `npm --prefix frontend test`
- Result: **50 passed, 0 failed, 0 skipped** (`~157ms`).
- Added/updated tests cover:
  - Direct raw WebM upload without WAV conversion; Safari `audio/mp4`/`audio/x-m4a` upload
    without conversion; WAV fallback only for unknown browser MIME types; empty/too-short/
    oversized rejection before upload.
  - Recording MIME candidate selection and browser support checks (secure context,
    `getUserMedia`, `MediaRecorder`, success).
  - Structured backend audio error messages and `413`/`415`/`422` fallback messages.
  - API base resolution: explicit `VITE_API_URL`, no localhost fallback in production, Render
    URL fallback, local dev fallback.

## Frontend production build

- Command: `npm --prefix frontend run build` (`tsc -b && vite build`)
- Result: **succeeded** (`dist/` generated, 18 modules transformed, `vite v8.4.5`).
- Production bundle inspection after build:
  - Contains `https://sevasetu-ai-api.onrender.com` (documented Render API fallback).
  - Does **not** contain `127.0.0.1:8000` (no accidental localhost API fallback in production).
  - Contains the visible `Demo Mode` label and does **not** contain `INTERNSHIP`.

## Repository hygiene

- `git diff --check`: no whitespace errors (informational CRLF note only for an edited docs file).
- No commit, push, or deployment was performed.

## Earlier live probes (context, not re-run by the unit test suite)

Observed earlier in this working environment, before the uncommitted voice changes were complete:

- Local Windows Chromium CDP probe with a fake audio capture device: secure context true;
  `MediaRecorder.isTypeSupported("audio/webm;codecs=opus")` and `audio/mp4` true; raw WebM
  (32,924 bytes) converted to WAV (78,764 bytes) with valid `RIFF...WAVE` header; the old
  `POST /api/simulation/audio` WAV path returned HTTP `200` only after an internal Gemini
  `504` timeout and retry (~30s). A short 20s status poll previously made the UI look unfinished
  while the request was still pending.
- Live Gemini audio WAV probe: first transcription succeeded in 28.41s; a second call failed with
  `503 UNAVAILABLE` after 33.29s. This confirms audio transcription works but can be slow and
  intermittently unavailable, which is why distinct timeout/retry/outage handling is needed.
- Earlier deployed probes (before this pass): Vercel returned HTTP 200 with an older bundle;
  Render `/api/health` returned `postgresql_configured:true`, `sql_fallback_active:false`,
  `tables_ready:true`, `mongodb.configured:true`, `mongodb.reachable:false`,
  `gemini.configured:true`, `langsmith.tracing:false`, `rag.semantic:true`; CORS preflight from
  the Vercel origin returned 200. These are **not** verification of the current uncommitted
  frontend/backend changes.

## Requires a real run/deployment (not claimed here)

- Redeploying the current Vercel frontend and Render backend (and setting/confirming Vercel
  `VITE_API_URL` and Render `FRONTEND_URL`) before verifying the new UI and endpoints on the
  deployed sites.
- Live browser E2E for the new direct raw-upload voice flow on desktop Chrome/Edge/Firefox and
  especially Safari/iOS (MP4/AAC); Safari is not available on this Windows host.
- Live Gemini transcription against deployed Render for WebM/Ogg/M4A samples (including retry,
  timeout, and quota/outage behavior).
- Live MongoDB Atlas connectivity (currently blocked externally by the server-side TLS handshake
  rejection recorded in `docs/IMPLEMENTATION_STATUS.md`).
- New live LangSmith traces for a voice-transcribed turn and any demo video (none are fabricated
  or committed).
