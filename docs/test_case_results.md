# SevaSetu AI — Assignment Test Case Results

Date: 2026-12-28

Verification of the eight mandatory Shramii AI/ML Intern Assignment scenarios against the
**actual** LangGraph workflow, scheduling service, and PostgreSQL operational layer.
Tests run against isolated in-memory SQLite with mocked LLM and in-memory Mongo repository
— no live Gemini, PostgreSQL, MongoDB, or LangSmith integration results are claimed.

| # | Scenario | Expected behaviour | Actual result | Status | Verification reference |
|---|---|---|---|---|---|
| 1 | Customer presses 7 (wrong keypad input) | Calling Agent rejects invalid key, records `invalid_key`/`invalid_response`, preserves existing appointment, stores call response | Wrong key handled correctly; appointment preserved; 1 call response row with `key_pressed=7` | Pass | `backend/tests/test_mandatory_cases.py::test_case_1_wrong_key_7` |
| 2 | Customer does not answer | `no_answer` outcome, `follow_up_due=True`, `call_attempts=1`, visit retained for follow-up, call response recorded | No-answer recorded correctly; slot retained pending follow-up | Pass | `backend/tests/test_mandatory_cases.py::test_case_2_no_answer` |
| 3 | Press 1, then "Actually, I will not be home." | Confirm then correction-cancel; visit cancelled, slot released, freed slot promoted to waiting-list customer | Correction cancel works; visit cancelled; slot released; ≥1 waiting-list promotion | Pass | `backend/tests/test_mandatory_cases.py::test_case_3_confirm_then_correction_cancel` |
| 4 | "Come sometime after lunch, maybe." | Ambiguous preferred time → `validation_status=ambiguous_time`, `requires_human=True`, `final_status=human_review`, slot preserved as None, escalated | Ambiguous time detected and escalated to human review; no slot invented | Pass | `backend/tests/test_mandatory_cases.py::test_case_4_ambiguous_time` |
| 5 | Request for an already-full slot | Full slot cannot be double-booked; existing booking preserved; `slot_conflict` escalation; human review | Full-slot conflict detected; existing appointment preserved; no duplicate/overwrite | Pass | `backend/tests/test_mandatory_cases.py::test_case_5_already_full_slot` + `backend/tests/test_double_booking.py` |
| 6 | "Burning smell from the washing machine" | Urgent safety → `is_urgent=True`, `requires_human=True`, `validation_status=urgent`, `human_review`, escalation saved | Burning smell triggers urgent human escalation; not auto-scheduled | Pass | `backend/tests/test_mandatory_cases.py::test_case_6_burning_smell_urgent` |
| 7 | "How much will the repair cost?" with no KB answer | RAG unsupported → `requires_human=True`, `human_review`, no invented price, escalation saved; live KB returns cited MOCK price | Unsupported question refused and handed off; no invented figures | Pass | `backend/tests/test_mandatory_cases.py::test_case_7_unsupported_price_question` |
| 8 | "Do not call me again." | Opt-out recorded, `customer.opt_out=True`, future calls suppressed (`opt_out_suppressed`) | Opt-out recorded and respected for subsequent call | Pass | `backend/tests/test_mandatory_cases.py::test_case_8_do_not_call_again` |

## PostgreSQL double-booking protection (requirement 1)

| Check | Result | Verification reference |
|---|---|---|
| Genuine schema-level constraint preventing duplicate technician/date/slot bookings | Present in application schema (`backend/app/models/models.py`): `uq_technician_slot` unique constraint + `uq_active_slot_booking` partial unique index on `status='reserved'` | `backend/app/models/models.py`, `sql/demo_queries.sql` |
| Duplicate technician-slot booking rejected | Verified via `IntegrityError` on duplicate row insert and application-level `ValueError` on reserved-slot rebooking | `backend/tests/test_double_booking.py` |
| Cancelled slots remain reusable | Application flips status back to `available` on the single existing row (`_release_slot_in_transaction`) | `backend/app/services/scheduling_service.py` |
| Row-level locking + transaction handling intact | `with_for_update()` in `get_slot_locked`/`find_available_slot`; `IntegrityError` caught and rolled back | `backend/app/services/scheduling_service.py` |
| Seed scenario counts correct | 10 visits, 3 technicians, 4 waiting-list customers; seeding idempotent | `backend/tests/test_double_booking.py::test_seed_counts_initial_demo_scenario` |

## Scenario details

### Case 1 — Wrong keypad input (`7`)
`calling_agent_node` routes `key == "7"` to `invalid_key` / `invalid_response` with the keypad options message. The visit status is set to `invalid_response`; technician/slot assignment is untouched. A `CallResponse` row is persisted.

### Case 2 — No answer
`is_no_answer` matches `input_type="no_answer"`; outcome `no_answer`, `call_attempts` incremented to 1, `follow_up_due=True`. On a second no-answer (attempts ≥ `FOLLOW_UP_MAX_ATTEMPTS` = 2) the visit escalates to `human_review`.

### Case 3 — Confirm then correction cancel
Pressing `1` confirms and moves to `detail` stage with `confirmed_this_call=True`. The follow-up "Actually, I will not be home." matches `is_correction_cancel`, triggering `correction_cancel`, `final_status=cancelled`, slot release via `cancel_visit_transaction`, and waiting-list promotion (`promoted ≥ 1`).

### Case 4 — Ambiguous time
`normalize_slot` returns `None` for vague preferences ("after lunch", "maybe"). `validate_extraction` detects `is_vague_time`, returns `validation_status=ambiguous_time`, `requires_human=True`, `escalation_reason=ambiguous_preferred_time`, and `final_status=human_review`. No exact slot time is invented.

### Case 5 — Full slot / double-booking protection
`confirm_or_reschedule_transaction` + `_book_slot_in_transaction` reject a reserved/full slot with `ValueError("Requested slot is already full or unavailable.")`. The application-level check plus the PostgreSQL unique constraint/partial index prevent any duplicate active booking. Existing appointments are preserved on conflict.

### Case 6 — Burning smell
`URGENT_RE` matches "burning smell" → `is_urgent=True`. `validate_extraction` returns `validation_status=urgent`, `requires_human=True`, `escalation_reason=urgent_safety`. The visit escalates to `human_review` immediately and is never auto-scheduled; an escalation document is saved to MongoDB.

### Case 7 — Unsupported price question
`is_faq_question` matches cost/price queries. With an empty knowledge base, `rag_node` sets `rag_supported=False`, `requires_human=True`, `escalation_reason=unsupported_faq`, `final_status=human_review`, and returns a no-invented-price message. With the live KB, answers are cited and labelled MOCK.

### Case 8 — Do not call again
`is_opt_out` matches the opt-out phrase → `customer.opt_out=True` persisted. A subsequent call with `input_type="key"`, `value="1"` returns `opt_out_suppressed` without modifying the existing booking.

## Blocked items

- **Live MongoDB persistence**: MongoDB Atlas was previously unreachable due to a server-side TLS rejection (`tlsv1 alert internal error` on all shards). All Mongo assertions above use the in-memory `InMemoryMongoRepository` test double. Live MongoDB persistence is **not claimed**.
- **Live Gemini / LangSmith**: No credentials set in this environment; structured extraction uses the deterministic offline fallback in tests. Live results are **not claimed**.
