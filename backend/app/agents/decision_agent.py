"""Agent 3: Decision and Scheduling Agent (deterministic operational logic).

Uses application rules and transaction-safe PostgreSQL updates rather than
model-generated scheduling decisions. Every decision records a one-line reason.
"""

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.agent.prompts import (
    HUMAN_HANDOFF_MESSAGE,
    HUMAN_HANDOFF_MESSAGE_HI,
    URGENT_HANDOFF_MESSAGE,
    URGENT_HANDOFF_MESSAGE_HI,
    localized,
)
from backend.app.agent.state import SevaSetuState
from backend.app.core.config import FOLLOW_UP_MAX_ATTEMPTS
from backend.app.models.models import Customer, FinalSchedule, Technician, Visit
from backend.app.services import scheduling_service as scheduling

LOGGER = logging.getLogger("sevasetu.agents.decision")


def _visit(db: Session, state: SevaSetuState) -> Visit:
    visit = db.get(Visit, int(state["visit_id"]))
    if visit is None:
        raise ValueError(f"Visit {state.get('visit_id')} not found.")
    return visit


def _customer(db: Session, visit: Visit) -> Customer:
    customer = db.get(Customer, visit.customer_id)
    if customer is None:
        raise ValueError(f"Customer {visit.customer_id} not found.")
    return customer


def _escape_human(state: SevaSetuState, reason: str) -> SevaSetuState:
    language = state.get("language", "en")
    state["final_status"] = "human_review"
    state["requires_human"] = True
    state["decision_reason"] = reason
    state["call_outcome"] = "human_handoff"
    state["decision"] = {"status": "human_review", "reason": reason}
    if state.get("is_urgent"):
        state["agent_message"] = localized(
            URGENT_HANDOFF_MESSAGE, URGENT_HANDOFF_MESSAGE_HI, language
        )
    elif not state.get("agent_message"):
        state["agent_message"] = localized(
            HUMAN_HANDOFF_MESSAGE, HUMAN_HANDOFF_MESSAGE_HI, language
        )
    transcript = list(state.get("transcript") or [])
    if state["agent_message"] and (
        not transcript or transcript[-1].get("content") != state["agent_message"]
    ):
        transcript.append({"role": "agent", "content": state["agent_message"]})
    state["transcript"] = transcript
    return state


def decision_agent_node(state: SevaSetuState) -> SevaSetuState:
    deps = state.get("dependencies") or {}
    db: Session = deps["db"]
    mongo = deps.get("mongo")
    language = state.get("language", "en")
    outcome = state.get("call_outcome", "")
    visit = _visit(db, state)
    customer = _customer(db, visit)

    # Safety net: urgent or unclear cases never reach routine scheduling.
    if state.get("is_urgent") or (state.get("requires_human") and outcome != "human_handoff"):
        reason = state.get("escalation_reason") or "urgent_safety" if state.get("is_urgent") else (
            state.get("escalation_reason") or "requires_human_review"
        )
        return _escalate_with_persistence(state, db, mongo, visit, customer, reason)

    if outcome == "human_handoff":
        reason = state.get("decision_reason") or "Escalated to human coordinator; no automatic slot assignment."
        visit.status = "human_review"
        visit.requires_human = True
        visit.is_urgent = bool(state.get("is_urgent"))
        visit.decision_reason = reason[:300]
        db.commit()
        state["final_status"] = visit.status
        state["decision_reason"] = reason
        state["decision"] = {"status": "human_review", "reason": reason}
        return _escape_human(state, reason)

    if outcome in {"no_answer", "invalid_key", "opt_out", "opt_out_suppressed"}:
        visit.call_attempts = int(visit.call_attempts) + (1 if outcome == "no_answer" else 0)
        if outcome == "no_answer":
            if visit.call_attempts < FOLLOW_UP_MAX_ATTEMPTS:
                visit.status = "no_answer"
                visit.follow_up_due = True
                reason = (
                    f"No answer on attempt {visit.call_attempts}/{FOLLOW_UP_MAX_ATTEMPTS}; "
                    "visit retained for one follow-up call, no confirmation made."
                )
            else:
                visit.status = "human_review"
                visit.follow_up_due = False
                visit.requires_human = True
                reason = (
                    f"No answer after {visit.call_attempts} attempts; "
                    "follow-up policy exhausted and escalated to human."
                )
                mongo and mongo.save_escalation(
                    call_id=state.get("call_id", ""),
                    visit_id=visit.id,
                    customer_id=customer.id,
                    reason_category="no_answer_followup_exhausted",
                    reason=reason,
                    details={"call_attempts": visit.call_attempts},
                )
                state["requires_human"] = True
        elif outcome == "invalid_key":
            visit.status = "invalid_response"
            reason = "Invalid keypad response recorded; appointment not confirmed."
        else:
            # Opt-out suppresses calls but never silently cancels an existing booking.
            if not customer.opt_out:
                customer.opt_out = True
                customer.opt_out_reason = "Customer requested no further calls"
                customer.opt_out_at = datetime.now(timezone.utc).replace(tzinfo=None)
            reason = "Opt-out persisted and future calls suppressed; existing appointment left unchanged."
        visit.decision_reason = reason[:300]
        db.commit()
        state["final_status"] = "opted_out" if outcome in {"opt_out", "opt_out_suppressed"} else visit.status
        state["decision_reason"] = reason
        state["decision"] = {"status": state["final_status"], "reason": reason}
        return state

    if outcome in {"cancel", "correction_cancel"}:
        reason = (
            "Customer reversed an earlier confirmation and cancelled; slot released and "
            "waiting list checked." if outcome == "correction_cancel"
            else "Customer cancelled via keypad; slot released and waiting list checked."
        )
        result = scheduling.cancel_visit_transaction(db, visit, reason)
        state["final_status"] = "cancelled"
        state["decision_reason"] = reason
        state["decision"] = result
        promoted = result.get("promoted") or []
        if promoted:
            first = promoted[0]
            extra = (
                f" {first['slot_code']} was offered to waiting-list customer "
                f"{first['customer_name']}."
            )
        else:
            extra = " No compatible waiting-list customer could take the slot immediately."
        if outcome == "correction_cancel":
            prefix = localized(
                "Your earlier confirmation has been invalidated and the appointment cancelled.",
                "आपकी पिछली पुष्टि अमान्य कर दी गई है और अपॉइंटमेंट रद्द कर दिया गया है।",
                language,
            )
        else:
            prefix = localized(
                "Your appointment has been cancelled and the slot released.",
                "आपका अपॉइंटमेंट रद्द कर दिया गया है और स्लॉट मुक्त कर दिया गया है।",
                language,
            )
        state["agent_message"] = prefix + extra
        transcript = list(state.get("transcript") or [])
        if transcript and transcript[-1].get("role") == "agent":
            transcript[-1]["content"] = state["agent_message"]
        else:
            transcript.append({"role": "agent", "content": state["agent_message"]})
        state["transcript"] = transcript
        return state

    # Pure keypad confirmation: confirm the existing reserved slot, then ask for details.
    if outcome == "confirm" and state.get("input_type") == "key":
        result = scheduling.confirm_or_reschedule_transaction(
            db,
            visit,
            intent="confirm",
            preferred_slot=visit.slot_code,
            appliance=visit.appliance_type or "unknown",
            reason="Customer pressed 1 to confirm existing reserved slot for tomorrow.",
        )
        if result["status"] == "confirmed":
            tech = db.get(Technician, visit.technician_id)
            confirm_line = localized(
                f"Your visit {visit.reference} is confirmed with {tech.name if tech else 'a technician'} "
                f"tomorrow ({visit.slot_code}). ",
                f"आपकी विज़िट {visit.reference} कल {visit.slot_code} के लिए "
                f"{tech.name if tech else 'तकनीशियन'} के साथ पुष्टि हो गई है। ",
                language,
            )
            state["agent_message"] = confirm_line + (state.get("agent_message") or "")
            state["final_status"] = "confirmed"
            state["decision_reason"] = "Customer pressed 1; existing reserved slot confirmed."
            state["decision"] = {**result, "reason": state["decision_reason"]}
            transcript = list(state.get("transcript") or [])
            if transcript and transcript[-1].get("role") == "agent":
                transcript[-1]["content"] = state["agent_message"]
            state["transcript"] = transcript
            return state
        # Fall through to conflict handling when the reserved slot is no longer usable.
        state["validation_status"] = "valid"

    # Confirm / reschedule / details collected paths.
    if state.get("validation_status") != "valid":
        reason = "Required repair details are incomplete; no schedule assignment made."
        visit.decision_reason = reason
        db.commit()
        state["final_status"] = visit.status
        state["decision_reason"] = reason
        state["decision"] = {"status": "needs_details", "reason": reason}
        return state

    extraction = state.get("extracted") or {}
    appliance = extraction.get("appliance") or visit.appliance_type or "unknown"
    preferred_slot = extraction.get("preferred_time_slot")
    effective_intent = state.get("call_intent") or outcome
    intent = (
        "reschedule"
        if effective_intent in {"reschedule", "correction_reschedule"}
        or state.get("final_status") == "rescheduled"
        else "confirm"
    )
    tech_name = db.get(Technician, visit.technician_id).name if visit.technician_id else None
    reason = (
        f"{intent.title()} request: {appliance} / {extraction.get('problem', 'unknown')}; "
        f"requested {preferred_slot or 'existing slot'}; "
        f"assigned by deterministic compatibility rules."
    )

    # Persist extracted details on the visit without changing its slot yet.
    visit.appliance_type = appliance
    visit.problem = extraction.get("problem") or visit.problem
    visit.address = extraction.get("address") or visit.address
    visit.landmark = extraction.get("landmark") or visit.landmark
    visit.preferred_time_slot = preferred_slot
    visit.language = state.get("language", visit.language)
    visit.is_urgent = bool(state.get("is_urgent"))
    visit.requires_human = bool(state.get("requires_human"))
    db.flush()

    result = scheduling.confirm_or_reschedule_transaction(
        db,
        visit,
        intent=intent,
        preferred_slot=preferred_slot,
        appliance=appliance,
        reason=reason[:300],
    )
    if result["status"] == "conflict":
        conflict_reason = result["reason"][:300]
        alternatives = result.get("alternatives") or []
        if alternatives:
            options = ", ".join(alternatives)
            message = localized(
                f"That time slot is unavailable or full. Available alternatives: {options}. "
                "No existing booking was double-booked; a human coordinator can also assist.",
                f"वह समय स्लॉट उपलब्ध नहीं है या भरा हुआ है। विकल्प: {options}। "
                "किसी भी बुकिंग का दोहरा आवंटन नहीं किया गया; मानव समन्वयक भी सहायता कर सकते हैं।",
                language,
            )
        else:
            message = localized(
                "That time slot is full and no compatible alternative is open. "
                "Your case has been escalated to a human coordinator.",
                "वह समय स्लॉट भरा हुआ है और कोई उपयुक्त विकल्प उपलब्ध नहीं है। "
                "आपका मामला मानव समन्वयक को भेज दिया गया है।",
                language,
            )
        visit.status = "human_review"
        visit.requires_human = True
        visit.decision_reason = conflict_reason
        db.commit()
        mongo and mongo.save_escalation(
            call_id=state.get("call_id", ""),
            visit_id=visit.id,
            customer_id=customer.id,
            reason_category="slot_conflict",
            reason=conflict_reason,
            details={"requested_slot": preferred_slot, "alternatives": alternatives},
        )
        state["final_status"] = "human_review"
        state["requires_human"] = True
        state["is_urgent"] = False
        state["decision_reason"] = conflict_reason
        state["agent_message"] = message
        state["decision"] = {**result, "reason": conflict_reason}
        transcript = list(state.get("transcript") or [])
        if transcript and transcript[-1].get("role") == "agent":
            transcript[-1]["content"] = message
        else:
            transcript.append({"role": "agent", "content": message})
        state["transcript"] = transcript
        return state

    assigned_tech = db.get(Technician, result["technician_id"]) if result.get("technician_id") else (
        db.get(Technician, visit.technician_id) if visit.technician_id else None
    )
    if intent == "reschedule" and assigned_tech:
        final_status = "rescheduled"
        visit.status = final_status
        db.execute(
            update(FinalSchedule)
            .where(FinalSchedule.visit_id == visit.id)
            .values(status=final_status, decision_reason=reason[:300])
        )
        db.commit()
    else:
        final_status = "confirmed"
    tech_name = assigned_tech.name if assigned_tech else "a technician"
    slot_code = result.get("slot_code") or visit.slot_code
    success_message = localized(
        f"Confirmed: {visit.reference} with {tech_name} tomorrow, {slot_code}.",
        f"पुष्टि हुई: {visit.reference}, कल {slot_code}, तकनीशियन {tech_name}।",
        language,
    )
    promoted = result.get("promoted") or []
    if promoted:
        success_message += f" Released slot assigned to waiting-list customer {promoted[0]['customer_name']}."
    state["final_status"] = final_status
    state["decision_reason"] = reason
    state["agent_message"] = success_message
    state["decision"] = {**result, "reason": reason, "technician": tech_name}
    transcript = list(state.get("transcript") or [])
    if transcript and transcript[-1].get("role") == "agent":
        transcript[-1]["content"] = success_message
    else:
        transcript.append({"role": "agent", "content": success_message})
    state["transcript"] = transcript
    LOGGER.info("Decision agent visit_id=%s status=%s slot=%s", visit.id, final_status, slot_code)
    return state


def _escalate_with_persistence(
    state: SevaSetuState,
    db: Session,
    mongo: Any,
    visit: Visit,
    customer: Customer,
    reason_category: str,
) -> SevaSetuState:
    reason = f"Urgent safety or unclear request ({reason_category}); escalated immediately to human review without auto-scheduling."
    visit.status = "human_review"
    visit.is_urgent = bool(state.get("is_urgent") or reason_category == "urgent_safety")
    visit.requires_human = True
    visit.decision_reason = reason[:300]
    db.commit()
    mongo and mongo.save_escalation(
        call_id=state.get("call_id", ""),
        visit_id=visit.id,
        customer_id=customer.id,
        reason_category=reason_category,
        reason=reason,
        details={"extracted": state.get("extracted")},
    )
    return _escape_human(state, reason)
