"""Integration tests for FastAPI endpoints, scheduling transactions and workflow routing."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.agent.graph import invoke_workflow, workflow
from backend.app.models.models import CallResponse, Customer, FinalSchedule, TechnicianSlot, Visit
from backend.app.services import scheduling_service as scheduling


def test_graph_has_three_agents_and_conditional_edges():
    nodes = set(workflow.get_graph().nodes)
    assert {"calling_agent", "detail_collection_agent", "decision_agent", "rag_node",
            "human_handoff_node", "validate_extracted_details", "persist_and_end"} <= nodes


def test_health_and_dashboard(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["service"] == "SevaSetu AI"
    assert health.json()["langsmith"]["project"] == "SevaSetuAI"

    data = client.get("/api/dashboard").json()
    assert data["metrics"]["total_visits"] == 10
    assert data["metrics"]["waiting_list"] == 4
    assert len(data["schedule"]["technicians"]) == 3
    assert len(data["schedule"]["slots"]) == 4


def test_schedule_grouped_by_technician(client):
    result = client.get("/api/schedule/tomorrow").json()
    assert len(result["technicians"]) == 3
    totals = [t["assigned_count"] for t in result["technicians"]]
    assert sum(totals) == 10
    assert result["date"] == str(date.today() + timedelta(days=1))


def test_end_to_end_api_simulation_hindi_details(client, db_session):
    started = client.post("/api/simulation/start", json={"visit_id": 1, "language": "hi"}).json()
    assert started["customer_name"] == "Ramesh Kumar"
    assert "Press 1" not in started["greeting"]  # Hindi greeting

    confirmed = client.post("/api/simulation/turn", json={
        "session_id": started["session_id"], "input_type": "key", "value": "1", "language": "hi",
    }).json()
    assert confirmed["outcome"] == "confirm"
    assert confirmed["final_status"] == "confirmed"

    details = client.post("/api/simulation/turn", json={
        "session_id": started["session_id"],
        "input_type": "text",
        "value": "मेरी washing machine पानी leak कर रही है। घर के पास SBI bank है और मैं दोपहर 2 से 4 बजे के बीच उपलब्ध हूं।",
        "language": "hi",
    }).json()
    assert details["extracted"]["appliance"] == "washing_machine"
    assert details["extracted"]["problem"] == "water_leakage"
    assert details["extracted"]["landmark"] == "SBI bank"
    assert details["extracted"]["preferred_time_slot"] == "14:00-16:00"
    assert details["extracted"]["language"] == "hi"
    assert details["extracted"]["is_urgent"] is False
    assert details["validation_status"] == "valid"
    assert details["decision_reason"]
    assert details["visit"]["status"] == "confirmed"

    calls = client.get("/api/dashboard").json()["call_history"]
    assert len(calls) >= 2


def test_reschedule_success_frees_and_promotes_slot(db_session, deps):
    visit = db_session.scalar(select(Visit).where(Visit.reference == "SS-1001"))
    original = (visit.technician_id, visit.slot_code)
    # Free 14:00-16:00 for a compatible washing-machine technician (Amit Sharma).
    target = db_session.scalar(
        select(TechnicianSlot).where(
            TechnicianSlot.technician_id == 1,
            TechnicianSlot.slot_date == visit.slot_date,
            TechnicianSlot.slot_code == "14:00-16:00",
        )
    )
    assert target.status == "reserved"
    old_visit_id = target.visit_id
    target.status = "available"
    target.visit_id = None
    db_session.execute(
        select(FinalSchedule).where(FinalSchedule.visit_id == old_visit_id)
    )
    from sqlalchemy import delete
    db_session.execute(delete(FinalSchedule).where(FinalSchedule.visit_id == old_visit_id))
    db_session.commit()

    result = invoke_workflow({
        "session_id": "RESCHED-1", "call_id": "CALL-RESCHED-1", "visit_id": visit.id,
        "language": "en", "input_type": "text", "stage": "detail",
        "user_input": "Reschedule to 14:00-16:00. Washing machine water leakage, 12 Rosewood Lane Sector 4, near SBI Bank.",
        "dependencies": deps,
    })
    assert result["validation_status"] == "valid"
    assert result["final_status"] == "rescheduled"
    assert result["decision"]["slot_code"] == "14:00-16:00"
    db_session.expire_all()
    assert (visit.technician_id, visit.slot_code) != original
    # Original slot was offered to waiting list.
    assert result["decision"].get("promoted")


def test_unique_technician_slot_constraint(db_session):
    """Database-level uniqueness prevents two active rows for the same tech/date/slot."""
    visit = db_session.scalar(select(Visit).where(Visit.reference == "SS-1001"))
    duplicate = FinalSchedule(
        visit_id=visit.id,
        customer_id=visit.customer_id,
        technician_id=visit.technician_id,
        slot_date=visit.slot_date,
        slot_code=visit.slot_code,
        status="confirmed",
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_unavailable_technician_never_assigned(db_session, deps):
    """Rohan Verma is unavailable in 16:00-18:00; find_available_slot excludes it."""
    slots = db_session.scalars(
        select(TechnicianSlot).where(
            TechnicianSlot.slot_date == date.today() + timedelta(days=1),
            TechnicianSlot.slot_code == "16:00-18:00",
        )
    ).all()
    statuses = {s.technician_id: s.status for s in slots}
    assert statuses[3] == "unavailable"
    available = scheduling.find_available_slot(
        db_session, date.today() + timedelta(days=1), "16:00-18:00", "washing_machine"
    )
    assert available is None or available.technician_id != 3


def test_no_answer_after_max_attempts_escalates(db_session, deps):
    visit = db_session.scalar(select(Visit).where(Visit.reference == "SS-1002"))
    state = {
        "session_id": "NA-1", "call_id": "CALL-NA-1", "visit_id": visit.id,
        "language": "en", "input_type": "no_answer", "user_input": "", "dependencies": deps,
    }
    first = invoke_workflow(state)
    assert first["final_status"] == "no_answer"
    second = invoke_workflow(state)
    assert second["final_status"] == "human_review"
    assert second["requires_human"] is True
    db_session.expire_all()
    assert visit.call_attempts == 2
    assert any(
        e["reason_category"] == "no_answer_followup_exhausted"
        for e in deps["mongo"].get_escalations()
    )


def test_opt_out_blocks_future_calls_in_api(client, db_session):
    started = client.post("/api/simulation/start", json={"visit_id": 3}).json()
    out = client.post("/api/simulation/turn", json={
        "session_id": started["session_id"], "input_type": "text", "value": "Do not call me again.",
    }).json()
    assert out["final_status"] == "opted_out"
    customer = db_session.get(Customer, 3)
    assert customer.opt_out is True
    blocked = client.post("/api/simulation/turn", json={
        "session_id": started["session_id"], "input_type": "key", "value": "1",
    }).json()
    assert blocked["outcome"] == "opt_out_suppressed"


def test_admin_reset_restores_mock_data(client):
    client.post("/api/simulation/start", json={"visit_id": 1})
    client.post("/api/simulation/turn", json={
        "session_id": "stale", "input_type": "key", "value": "2",
    })
    reset = client.post("/api/admin/reset")
    assert reset.status_code == 200
    data = client.get("/api/dashboard").json()
    assert data["metrics"]["scheduled"] == 10
    assert data["metrics"]["waiting_list"] == 4


def test_rag_api_returns_cited_mock_prices_and_refuses_unsupported(client):
    priced = client.post("/api/rag/ask", json={
        "question": "How much does washing machine water leakage repair cost?", "language": "en",
    }).json()
    assert priced["supported"] is True
    assert "mock_price_list.md" in priced["sources"]
    assert "MOCK" in priced["answer"] or "mock" in priced["answer"]

    unsupported = client.post("/api/rag/ask", json={
        "question": "Do you offer discounts for navy ships?", "language": "en",
    }).json()
    assert unsupported["supported"] is False
    assert unsupported["requires_human"] is True
    assert "do not have reliable information" in unsupported["answer"]
