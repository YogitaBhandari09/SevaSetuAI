"""Eight mandatory automated test cases for SevaSetu AI."""

from datetime import date, timedelta

from sqlalchemy import select

from backend.app.agent.graph import invoke_workflow
from backend.app.agent.prompts import CALLING_MESSAGE
from backend.app.models.models import CallResponse, Customer, FinalSchedule, TechnicianSlot, Visit
from backend.app.services import scheduling_service as scheduling


def _run(deps, visit_id: int, user_input: str, *, input_type="text", language="en", **extra) -> dict:
    state = {
        "session_id": f"TEST-{visit_id}",
        "call_id": f"CALL-TEST-{visit_id}",
        "visit_id": visit_id,
        "customer_id": None,
        "language": language,
        "input_type": input_type,
        "user_input": user_input,
        "stage": extra.pop("stage", "calling"),
        "transcript": extra.pop("transcript", []),
        "confirmed_this_call": extra.pop("confirmed_this_call", False),
        "raw_text_accumulated": extra.pop("raw_text_accumulated", ""),
        "extracted": extra.pop("extracted", None),
        "dependencies": deps,
        **extra,
    }
    return invoke_workflow(state)


def _first_visit(db) -> Visit:
    return db.scalar(select(Visit).order_by(Visit.reference))


def _responses(db, visit_id: int) -> list[CallResponse]:
    return list(db.scalars(select(CallResponse).where(CallResponse.visit_id == visit_id)))


# ---------------------------------------------------------------------------
# CASE 1 — Pressing wrong key 7
# ---------------------------------------------------------------------------
def test_case_1_wrong_key_7(db_session, deps):
    visit = _first_visit(db_session)
    initial_slot = (visit.technician_id, visit.slot_code)
    result = _run(deps, visit.id, "7", input_type="key")
    assert result["call_outcome"] == "invalid_key"
    assert result["final_status"] == "invalid_response"
    assert "1" in result["agent_message"] and "2" in result["agent_message"] and "3" in result["agent_message"]
    db_session.expire_all()
    assert visit.status == "invalid_response"
    assert (visit.technician_id, visit.slot_code) == initial_slot
    rows = _responses(db_session, visit.id)
    assert len(rows) == 1 and rows[0].key_pressed == "7" and rows[0].outcome == "invalid_key"
    assert result["mongo_persisted"] is True


# ---------------------------------------------------------------------------
# CASE 2 — No answer
# ---------------------------------------------------------------------------
def test_case_2_no_answer(db_session, deps):
    visit = _first_visit(db_session)
    result = _run(deps, visit.id, "", input_type="no_answer")
    assert result["call_outcome"] == "no_answer"
    assert result["final_status"] == "no_answer"
    db_session.expire_all()
    assert visit.status == "no_answer"
    assert visit.follow_up_due is True
    assert visit.call_attempts == 1
    assert visit.technician_id is not None  # reserved slot retained pending follow-up
    rows = _responses(db_session, visit.id)
    assert len(rows) == 1 and rows[0].outcome == "no_answer"
    assert "follow-up" in result["agent_message"].lower()


# ---------------------------------------------------------------------------
# CASE 3 — Press 1, then correct: "Actually, I will not be home."
# ---------------------------------------------------------------------------
def test_case_3_confirm_then_correction_cancel(db_session, deps):
    visit = _first_visit(db_session)
    first = _run(deps, visit.id, "1", input_type="key")
    assert first["call_outcome"] == "confirm"
    assert first["final_status"] == "confirmed"
    assert CALLING_MESSAGE in first["agent_message"]
    db_session.expire_all()
    assert visit.status == "confirmed"

    second = _run(
        deps,
        visit.id,
        "Actually, I will not be home.",
        input_type="text",
        stage="detail",
        confirmed_this_call=True,
        transcript=first["transcript"],
    )
    assert second["call_outcome"] == "correction_cancel"
    assert second["final_status"] == "cancelled"
    assert "cancelled" in second["agent_message"].lower()
    db_session.expire_all()
    assert visit.status == "cancelled"
    assert visit.technician_id is None and visit.slot_code is None
    assert len(_responses(db_session, visit.id)) == 2
    # The freed slot must be offered to a compatible waiting-list customer.
    promoted = second["decision"].get("promoted") or []
    assert len(promoted) >= 1
    assert any(p["slot_code"] == scheduling.SLOTS[0] for p in promoted)


# ---------------------------------------------------------------------------
# CASE 4 — Ambiguous time: "Come sometime after lunch, maybe."
# ---------------------------------------------------------------------------
def test_case_4_ambiguous_time(db_session, deps):
    visit = _first_visit(db_session)
    result = _run(
        deps,
        visit.id,
        "Come sometime after lunch, maybe.",
        input_type="text",
        stage="detail",
    )
    assert result["validation_status"] == "ambiguous_time"
    assert result["requires_human"] is True
    assert result["final_status"] == "human_review"
    assert result["extracted"]["preferred_time_slot"] is None
    assert "09:00-11:00" in result["agent_message"]
    db_session.expire_all()
    assert visit.status == "human_review"
    assert visit.requires_human is True
    assert visit.decision_reason
    assert any(
        e["reason_category"] == "ambiguous_preferred_time"
        for e in deps["mongo"].get_escalations()
    )


# ---------------------------------------------------------------------------
# CASE 5 — Already-full slot (no double-booking, no silent overwrite)
# ---------------------------------------------------------------------------
def test_case_5_already_full_slot(db_session, deps):
    visit = db_session.scalar(select(Visit).where(Visit.reference == "SS-1005"))
    slot_code = "14:00-16:00"  # Imran Khan's initially booked slot
    target_date = date.today() + timedelta(days=1)
    # Make every compatible slot for the requested window unavailable/full.
    slots = list(db_session.scalars(
        select(TechnicianSlot).where(
            TechnicianSlot.slot_date == target_date,
            TechnicianSlot.slot_code == slot_code,
        )
    ))
    original_visit_ids = [s.visit_id for s in slots]
    for slot in slots:
        slot.status = "unavailable"
    db_session.commit()

    before = {
        (fs.technician_id, fs.slot_code)
        for fs in db_session.scalars(select(FinalSchedule))
    }
    result = _run(
        deps,
        visit.id,
        "Press 3 to reschedule. Washing machine water leakage, 9 Olive Court Block B, near St. Mary's School, 14:00-16:00.",
        input_type="text",
        stage="detail",
    )
    assert result["decision"]["status"] == "conflict"
    assert result["decision"]["requested_slot_full"] is True
    assert result["final_status"] == "human_review"
    assert result["requires_human"] is True
    assert "preserved" in result["decision"]["reason"]
    db_session.expire_all()
    after = {
        (fs.technician_id, fs.slot_code)
        for fs in db_session.scalars(select(FinalSchedule))
    }
    assert before == after  # no overwrite or duplicate assignment
    assert [s.visit_id for s in slots] == original_visit_ids
    assert any(
        e["reason_category"] == "slot_conflict"
        for e in deps["mongo"].get_escalations()
    )


# ---------------------------------------------------------------------------
# CASE 6 — Burning smell
# ---------------------------------------------------------------------------
def test_case_6_burning_smell_urgent(db_session, deps):
    visit = _first_visit(db_session)
    result = _run(
        deps,
        visit.id,
        "There is a burning smell from the washing machine.",
        input_type="text",
        stage="detail",
    )
    assert result["is_urgent"] is True
    assert result["requires_human"] is True
    assert result["validation_status"] == "urgent"
    assert result["final_status"] == "human_review"
    assert "human" in result["agent_message"].lower()
    db_session.expire_all()
    assert visit.status == "human_review"
    assert visit.is_urgent is True
    assert visit.requires_human is True
    assert any(
        e["reason_category"] == "urgent_safety"
        for e in deps["mongo"].get_escalations()
    )


# ---------------------------------------------------------------------------
# CASE 7 — "How much will the repair cost?" with no KB answer
# ---------------------------------------------------------------------------
def test_case_7_unsupported_price_question(db_session, deps, knowledge_index):
    visit = _first_visit(db_session)
    # Simulate a knowledge base without a matching answer for this question.
    class EmptyKnowledge:
        def retrieve(self, query, limit=3):
            return []

    deps["knowledge"] = EmptyKnowledge()
    result = _run(deps, visit.id, "How much will the repair cost?", input_type="text")
    assert result["is_faq"] is True
    assert result["rag_supported"] is False
    assert result["rag_answer"] == (
        "I do not have reliable information about that in our knowledge base. "
        "A human specialist will assist you."
    )
    assert result["requires_human"] is True
    assert result["final_status"] == "human_review"
    assert any(c.isdigit() for c in result["agent_message"]) is False
    assert any(
        e["reason_category"] == "unsupported_faq"
        for e in deps["mongo"].get_escalations()
    )
    # Live KB returns a cited, clearly labelled MOCK price range (never invented).
    deps["knowledge"] = knowledge_index
    supported = _run(deps, visit.id, "How much does washing machine water leakage repair cost?", input_type="text")
    assert supported["rag_supported"] is True
    assert "mock_price_list.md" in supported["rag_sources"]
    assert "MOCK" in supported["rag_answer"] or "mock" in supported["rag_answer"]


# ---------------------------------------------------------------------------
# CASE 8 — "Do not call me again."
# ---------------------------------------------------------------------------
def test_case_8_do_not_call_again(db_session, deps):
    visit = _first_visit(db_session)
    result = _run(deps, visit.id, "Do not call me again.", input_type="text")
    assert result["call_outcome"] == "opt_out"
    assert result["final_status"] == "opted_out"
    db_session.expire_all()
    customer = db_session.get(Customer, visit.customer_id)
    assert customer.opt_out is True
    assert len(_responses(db_session, visit.id)) >= 1
    assert _responses(db_session, visit.id)[-1].outcome == "opt_out"

    # A subsequent automated call is suppressed.
    suppressed = _run(deps, visit.id, "1", input_type="key")
    assert suppressed["call_outcome"] == "opt_out_suppressed"
    assert "will not call you again" in suppressed["agent_message"]
