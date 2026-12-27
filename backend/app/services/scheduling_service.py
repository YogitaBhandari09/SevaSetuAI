"""Deterministic, transaction-safe scheduling and demo seed data for SevaSetu AI.

All operational decisions (slot assignment, conflict detection, waiting-list
promotion) are made here with Python logic and PostgreSQL row locks, never by
an LLM prompt.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import SLOTS
from backend.app.models.models import (
    CallResponse,
    Customer,
    FinalSchedule,
    Technician,
    TechnicianSlot,
    Visit,
    WaitingListEntry,
)

LOGGER = logging.getLogger("sevasetu.scheduling")


def tomorrow() -> date:
    return date.today() + timedelta(days=1)


ACTIVE_SCHEDULE_STATUSES = ("scheduled", "confirmed", "human_review")


def _tech_skills(technician: Technician) -> set[str]:
    return {skill.strip() for skill in technician.skills.split(",") if skill.strip()}


# ---------------------------------------------------------------------------
# Demo seed: 3 technicians, 10 initial visits, 4 waiting-list customers
# ---------------------------------------------------------------------------

TECHNICIANS = [
    ("Amit Sharma", "washing_machine,refrigerator,dishwasher", "+91 90000 10001"),
    ("Priya Nair", "air_conditioner,microwave,television", "+91 90000 10002"),
    ("Rohan Verma", "washing_machine,refrigerator,air_conditioner,microwave", "+91 90000 10003"),
]

# (reference, name, phone, language, appliance, problem, address, landmark,
#  tech index 0-based, slot index in SLOTS)
INITIAL_VISITS = [
    ("SS-1001", "Ramesh Kumar", "+91 98100 10001", "hi", "washing_machine", "water_leakage",
     "12 Rosewood Lane, Sector 4", "Near SBI Bank", 0, 0),
    ("SS-1002", "Sunita Devi", "+91 98100 10002", "hi", "refrigerator", "not_cooling",
     "7 Maple Street, Green Park", "Opposite City Hospital", 0, 1),
    ("SS-1003", "Arjun Mehta", "+91 98100 10003", "en", "air_conditioner", "not_cooling",
     "22 Lakeview Apartments", "Behind Central Mall", 1, 0),
    ("SS-1004", "Kavita Joshi", "+91 98100 10004", "hi", "microwave", "not_heating",
     "45 Sunrise Colony", "Near Metro Pillar 12", 1, 1),
    ("SS-1005", "Imran Khan", "+91 98100 10005", "en", "washing_machine", "drum_not_spinning",
     "9 Olive Court, Block B", "Next to St. Mary's School", 0, 2),
    ("SS-1006", "Neha Patel", "+91 98100 10006", "en", "refrigerator", "water_leakage",
     "18 Cedar Road, Navrang", "Near Post Office", 0, 3),
    ("SS-1007", "Vikram Rao", "+91 98100 10007", "hi", "air_conditioner", "water_dripping",
     "31 Gulmohar Heights, Flat 2B", "Beside Community Centre", 1, 2),
    ("SS-1008", "Ananya Iyer", "+91 98100 10008", "en", "microwave", "display_error",
     "5 Orchid Enclave", "Opposite Railway Station", 1, 3),
    ("SS-1009", "Deepak Shah", "+91 98100 10009", "hi", "washing_machine", "not_starting",
     "27 Sandalwood Nagar", "Near Petrol Pump", 2, 0),
    ("SS-1010", "Meera Nair", "+91 98100 10010", "en", "refrigerator", "noisy_operation",
     "14 Jasmine Villa", "Behind Temple Square", 2, 1),
]

# (name, phone, language, appliance, problem, preferred_slot, address, landmark, priority)
WAITING_CUSTOMERS = [
    ("Pooja Sharma", "+91 98200 20001", "hi", "washing_machine", "not_spinning",
     "14:00-16:00", "3 Lotus Residency", "Near Axis Bank", 1),
    ("Rajesh Verma", "+91 98200 20002", "en", "air_conditioner", "not_cooling",
     "14:00-16:00", "61 Hilltop Road", "Opposite Park", 2),
    ("Fatima Ali", "+91 98200 20003", "hi", "microwave", "door_not_closing",
     "16:00-18:00", "10 Banyan Lane", "Near Market Gate", 3),
    ("Suresh Yadav", "+91 98200 20004", "en", "refrigerator", "not_cooling",
     "09:00-11:00", "8 Ashoka Nagar", "Beside Milk Booth", 4),
]


def seed_demo_data(db: Session, *, force: bool = False, target_date: date | None = None) -> dict[str, int]:
    """Seed mock data. Safe to call repeatedly; `force` resets demo data only."""
    if force:
        db.execute(delete(FinalSchedule))
        db.execute(delete(CallResponse))
        db.execute(delete(TechnicianSlot))
        db.execute(delete(WaitingListEntry))
        db.execute(delete(Visit))
        db.execute(delete(Customer))
        db.execute(delete(Technician))
        db.commit()

    if db.scalar(select(Technician).limit(1)):
        return {"technicians": len(db.scalars(select(Technician)).all()), "created": 0}

    slot_date = target_date or tomorrow()
    technicians = []
    for name, skills, phone in TECHNICIANS:
        tech = Technician(name=name, skills=skills, phone=phone, active=True, max_visits_per_day=4)
        db.add(tech)
        technicians.append(tech)
    db.flush()

    # Create all 12 technician slots first.
    slot_map: dict[tuple[int, str], TechnicianSlot] = {}
    for tech in technicians:
        for slot_code in SLOTS:
            slot = TechnicianSlot(
                technician_id=tech.id,
                slot_date=slot_date,
                slot_code=slot_code,
                status="available",
                capacity=1,
            )
            db.add(slot)
            slot_map[(tech.id, slot_code)] = slot
    db.flush()

    for ref, name, phone, lang, appliance, problem, address, landmark, tech_idx, slot_idx in INITIAL_VISITS:
        customer = Customer(name=name, phone=phone, preferred_language=lang)
        db.add(customer)
        db.flush()
        tech = technicians[tech_idx]
        slot_code = SLOTS[slot_idx]
        visit = Visit(
            reference=ref,
            customer_id=customer.id,
            technician_id=tech.id,
            slot_date=slot_date,
            slot_code=slot_code,
            status="scheduled",
            appliance_type=appliance,
            problem=problem,
            address=address,
            landmark=landmark,
            language=lang,
            source="initial_booking",
            decision_reason=f"Initial booking assigned to {tech.name} ({slot_code}) pending confirmation.",
        )
        db.add(visit)
        db.flush()
        slot = slot_map[(tech.id, slot_code)]
        slot.status = "reserved"
        slot.visit_id = visit.id
        db.add(
            FinalSchedule(
                visit_id=visit.id,
                customer_id=customer.id,
                technician_id=tech.id,
                slot_date=slot_date,
                slot_code=slot_code,
                status="scheduled",
                decision_reason=visit.decision_reason,
            )
        )

    # One technician is unavailable in the final slot (never assign to them).
    slot_map[(technicians[2].id, SLOTS[3])].status = "unavailable"

    for name, phone, lang, appliance, problem, preferred, address, landmark, priority in WAITING_CUSTOMERS:
        customer = Customer(name=name, phone=phone, preferred_language=lang)
        db.add(customer)
        db.flush()
        db.add(
            WaitingListEntry(
                customer_id=customer.id,
                appliance_type=appliance,
                problem=problem,
                preferred_time_slot=preferred,
                address=address,
                landmark=landmark,
                priority=priority,
                status="waiting",
                notes="Waiting for a suitable cancelled or rescheduled slot.",
            )
        )
    db.commit()
    return {
        "technicians": len(technicians),
        "visits": len(INITIAL_VISITS),
        "waiting_list": len(WAITING_CUSTOMERS),
        "slots": len(technicians) * len(SLOTS),
        "created": 1,
    }


# ---------------------------------------------------------------------------
# Slot lookup and transactional booking helpers
# ---------------------------------------------------------------------------

def get_slot_locked(
    db: Session, technician_id: int, slot_date: date, slot_code: str
) -> TechnicianSlot | None:
    return db.scalar(
        select(TechnicianSlot)
        .where(
            TechnicianSlot.technician_id == technician_id,
            TechnicianSlot.slot_date == slot_date,
            TechnicianSlot.slot_code == slot_code,
        )
        .with_for_update()
    )


def find_available_slot(
    db: Session,
    slot_date: date,
    preferred_slot: str | None,
    appliance: str,
    *,
    preferred_technician_id: int | None = None,
) -> TechnicianSlot | None:
    """Find a free, skill-compatible, active-technician slot (row-locked).

    `preferred_slot` must be an exact known slot code; vague values do not match.
    """
    if preferred_slot not in SLOTS:
        return None
    query = (
        select(TechnicianSlot)
        .join(Technician, TechnicianSlot.technician_id == Technician.id)
        .where(
            TechnicianSlot.slot_date == slot_date,
            TechnicianSlot.slot_code == preferred_slot,
            TechnicianSlot.status == "available",
            TechnicianSlot.visit_id.is_(None),
            Technician.active.is_(True),
        )
        .order_by(TechnicianSlot.id)
        .with_for_update(of=TechnicianSlot)
    )
    if preferred_technician_id is not None:
        query = query.order_by(
            (TechnicianSlot.technician_id == preferred_technician_id).desc()
        )
    for slot in db.scalars(query).all():
        tech = db.get(Technician, slot.technician_id)
        if tech and appliance in _tech_skills(tech):
            return slot
    return None


def available_alternatives(
    db: Session, slot_date: date, appliance: str, limit: int = 4
) -> list[str]:
    rows = db.execute(
        select(TechnicianSlot.slot_code)
        .join(Technician, TechnicianSlot.technician_id == Technician.id)
        .where(
            TechnicianSlot.slot_date == slot_date,
            TechnicianSlot.status == "available",
            TechnicianSlot.visit_id.is_(None),
            Technician.active.is_(True),
        )
        .distinct()
        .order_by(TechnicianSlot.slot_code)
    ).scalars().all()
    compatible = []
    for code in rows:
        techs = db.scalars(
            select(Technician).where(
                Technician.active.is_(True),
                Technician.id.in_(
                    select(TechnicianSlot.technician_id).where(
                        TechnicianSlot.slot_date == slot_date,
                        TechnicianSlot.slot_code == code,
                        TechnicianSlot.status == "available",
                        TechnicianSlot.visit_id.is_(None),
                    )
                ),
            )
        ).all()
        if any(appliance in _tech_skills(tech) for tech in techs):
            compatible.append(code)
    return compatible[:limit]


def slot_capacity_status(db: Session, slot_date: date, slot_code: str) -> dict[str, Any]:
    slots = db.scalars(
        select(TechnicianSlot).where(
            TechnicianSlot.slot_date == slot_date,
            TechnicianSlot.slot_code == slot_code,
        )
    ).all()
    free = [
        s for s in slots
        if s.status == "available" and s.visit_id is None
        and (db.get(Technician, s.technician_id) or Technician(active=False)).active
    ]
    return {
        "slot_code": slot_code,
        "total_capacity": len(slots),
        "free_capacity": len(free),
        "is_full": len(free) == 0,
    }


def _upsert_final_schedule(
    db: Session, visit: Visit, technician_id: int, status: str, reason: str
) -> None:
    row = db.scalar(select(FinalSchedule).where(FinalSchedule.visit_id == visit.id))
    if row is None:
        db.add(
            FinalSchedule(
                visit_id=visit.id,
                customer_id=visit.customer_id,
                technician_id=technician_id,
                slot_date=visit.slot_date,
                slot_code=visit.slot_code or "",
                status=status,
                decision_reason=reason,
            )
        )
    else:
        row.technician_id = technician_id
        row.slot_date = visit.slot_date
        row.slot_code = visit.slot_code or ""
        row.status = status
        row.decision_reason = reason


def _release_slot_in_transaction(db: Session, visit: Visit, reason: str) -> TechnicianSlot | None:
    if visit.technician_id is None or not visit.slot_code:
        return None
    slot = get_slot_locked(db, visit.technician_id, visit.slot_date, visit.slot_code)
    if slot is not None and slot.visit_id == visit.id:
        slot.status = "available"
        slot.visit_id = None
    db.execute(delete(FinalSchedule).where(FinalSchedule.visit_id == visit.id))
    old = TechnicianSlot(
        technician_id=visit.technician_id,
        slot_date=visit.slot_date,
        slot_code=visit.slot_code,
    )
    visit.technician_id = None
    visit.slot_code = None
    visit.decision_reason = reason
    return old


def _book_slot_in_transaction(
    db: Session, visit: Visit, slot: TechnicianSlot, status: str, reason: str
) -> None:
    """Assign a locked free slot to a visit. Raises ValueError on any conflict."""
    locked = get_slot_locked(db, slot.technician_id, slot.slot_date, slot.slot_code)
    if locked is None:
        raise ValueError("Requested technician slot does not exist.")
    tech = db.get(Technician, locked.technician_id)
    if tech is None or not tech.active:
        raise ValueError("Technician is unavailable; cannot assign slot.")
    if locked.status != "available" or locked.visit_id is not None or locked.capacity < 1:
        raise ValueError("Requested slot is already full or unavailable.")
    existing_assignment = db.scalar(
        select(FinalSchedule).where(
            FinalSchedule.technician_id == locked.technician_id,
            FinalSchedule.slot_date == locked.slot_date,
            FinalSchedule.slot_code == locked.slot_code,
            FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
        )
    )
    if existing_assignment is not None and existing_assignment.visit_id != visit.id:
        raise ValueError("Technician already has an active booking in this slot.")
    locked.status = "reserved"
    locked.visit_id = visit.id
    visit.technician_id = locked.technician_id
    visit.slot_date = locked.slot_date
    visit.slot_code = locked.slot_code
    visit.status = status
    visit.decision_reason = reason
    _upsert_final_schedule(db, visit, locked.technician_id, status, reason)


def promote_from_waiting_list(
    db: Session,
    slot_date: date,
    *,
    preferred_technician_id: int | None = None,
    preferred_slot_code: str | None = None,
) -> list[dict[str, Any]]:
    """Fill freed slots from the waiting list, in priority order."""
    promoted: list[dict[str, Any]] = []
    entries = db.scalars(
        select(WaitingListEntry)
        .join(Customer)
        .where(
            WaitingListEntry.status == "waiting",
            Customer.opt_out.is_(False),
        )
        .order_by(WaitingListEntry.priority, WaitingListEntry.id)
    ).all()
    for entry in entries:
        slot = find_available_slot(
            db,
            slot_date,
            entry.preferred_time_slot,
            entry.appliance_type,
            preferred_technician_id=preferred_technician_id,
        )
        if slot is None and preferred_slot_code and preferred_slot_code in SLOTS:
            slot = find_available_slot(
                db,
                slot_date,
                preferred_slot_code,
                entry.appliance_type,
                preferred_technician_id=preferred_technician_id,
            )
        if slot is None:
            continue
        customer = db.get(Customer, entry.customer_id)
        reason = (
            f"Promoted waiting-list customer {customer.name} into freed slot "
            f"{slot.slot_code} with {db.get(Technician, slot.technician_id).name}."
        )
        new_visit = Visit(
            reference=f"SS-W{entry.id:03d}",
            customer_id=entry.customer_id,
            slot_date=slot_date,
            status="confirmed",
            appliance_type=entry.appliance_type,
            problem=entry.problem,
            address=entry.address,
            landmark=entry.landmark,
            language=customer.preferred_language,
            source="waiting_list",
            decision_reason=reason,
        )
        try:
            with db.begin_nested():
                db.add(new_visit)
                db.flush()
                _book_slot_in_transaction(db, new_visit, slot, "confirmed", reason)
        except ValueError as error:
            LOGGER.warning("Waiting-list promotion skipped: %s", error)
            continue
        entry.status = "assigned"
        entry.assigned_visit_id = new_visit.id
        entry.notes = reason
        promoted.append({
            "visit_reference": new_visit.reference,
            "customer_name": customer.name,
            "technician": db.get(Technician, slot.technician_id).name,
            "slot_code": slot.slot_code,
            "reason": reason,
        })
    return promoted


def cancel_visit_transaction(
    db: Session, visit: Visit, reason: str, *, promote_waiting: bool = True
) -> dict[str, Any]:
    """Cancel a visit, release its slot, and promote a waiting-list customer atomically."""
    try:
        old_slot = _release_slot_in_transaction(db, visit, reason)
        visit.status = "cancelled"
        visit.requires_human = bool(visit.requires_human)
        promoted = (
            promote_from_waiting_list(
                db,
                visit.slot_date,
                preferred_technician_id=old_slot.technician_id if old_slot else None,
                preferred_slot_code=old_slot.slot_code if old_slot else None,
            )
            if promote_waiting and old_slot else []
        )
        db.commit()
        return {
            "status": "cancelled",
            "released_slot": (
                {"technician_id": old_slot.technician_id, "slot_code": old_slot.slot_code}
                if old_slot else None
            ),
            "promoted": promoted,
            "reason": reason,
        }
    except IntegrityError as error:
        db.rollback()
        LOGGER.warning("Cancellation transaction conflict: %s", type(error).__name__)
        raise ValueError("Schedule conflict while cancelling; please retry.") from error


def confirm_or_reschedule_transaction(
    db: Session,
    visit: Visit,
    *,
    intent: str,
    preferred_slot: str | None,
    appliance: str,
    reason: str,
) -> dict[str, Any]:
    """Confirm or reschedule atomically without overwriting existing bookings.

    A new slot is secured before the old one is released. On conflict the
    existing appointment is left intact and alternatives are returned.
    """
    if visit.status == "cancelled":
        return {"status": "conflict", "reason": "Visit is cancelled.", "alternatives": []}

    same_slot_requested = (
        preferred_slot is None
        or preferred_slot == visit.slot_code
    )
    if intent == "confirm" and visit.status == "confirmed" and same_slot_requested:
        visit.decision_reason = reason
        db.commit()
        return {"status": "confirmed", "slot_code": visit.slot_code, "reason": reason}

    # Case: customer confirms and already has a reserved initial slot matching preference.
    if intent == "confirm" and visit.status in {"scheduled", "confirmed"} and (
        visit.slot_code and (preferred_slot is None or preferred_slot == visit.slot_code)
    ):
        existing = get_slot_locked(db, visit.technician_id, visit.slot_date, visit.slot_code)
        tech = db.get(Technician, visit.technician_id)
        if (
            existing is not None
            and existing.visit_id == visit.id
            and existing.status == "reserved"
            and tech is not None
            and tech.active
        ):
            visit.status = "confirmed"
            visit.decision_reason = reason
            _upsert_final_schedule(db, visit, visit.technician_id, "confirmed", reason)
            db.commit()
            return {"status": "confirmed", "slot_code": visit.slot_code, "reason": reason}

    if preferred_slot not in SLOTS:
        alternatives = available_alternatives(db, visit.slot_date, appliance)
        return {
            "status": "conflict",
            "reason": "Preferred time is missing or not an exact supported slot.",
            "alternatives": alternatives,
        }

    try:
        candidate = find_available_slot(db, visit.slot_date, preferred_slot, appliance)
        if candidate is None:
            capacity = slot_capacity_status(db, visit.slot_date, preferred_slot)
            alternatives = available_alternatives(db, visit.slot_date, appliance)
            conflict_reason = (
                f"Requested slot {preferred_slot} is "
                f"{'full' if capacity['is_full'] else 'unavailable for a compatible technician'}; "
                f"existing appointment preserved."
            )
            visit.status = "human_review"
            visit.requires_human = True
            visit.decision_reason = conflict_reason
            _upsert_final_schedule(
                db, visit, visit.technician_id, "human_review", conflict_reason
            ) if visit.technician_id else None
            db.commit()
            return {
                "status": "conflict",
                "reason": conflict_reason,
                "alternatives": alternatives,
                "requested_slot_full": capacity["is_full"],
            }

        old_slot = None
        if visit.technician_id is not None and visit.slot_code:
            old_slot = _release_slot_in_transaction(db, visit, "Releasing previous slot for reschedule.")
        _book_slot_in_transaction(db, visit, candidate, "confirmed", reason)
        promoted = (
            promote_from_waiting_list(
                db,
                visit.slot_date,
                preferred_technician_id=old_slot.technician_id if old_slot else None,
                preferred_slot_code=old_slot.slot_code if old_slot else None,
            )
            if old_slot else []
        )
        db.commit()
        return {
            "status": "confirmed",
            "slot_code": candidate.slot_code,
            "technician_id": candidate.technician_id,
            "reason": reason,
            "promoted": promoted,
        }
    except (IntegrityError, ValueError) as error:
        db.rollback()
        alternatives = available_alternatives(db, visit.slot_date, appliance)
        LOGGER.warning("Scheduling transaction failed: %s", type(error).__name__)
        return {
            "status": "conflict",
            "reason": f"Scheduling conflict: {error}",
            "alternatives": alternatives,
        }


def record_call_response(
    db: Session,
    *,
    call_id: str,
    visit: Visit,
    stage: str,
    input_type: str,
    user_input: str,
    outcome: str,
    key_pressed: str | None,
    agent_message: str,
) -> CallResponse:
    row = CallResponse(
        call_id=call_id,
        visit_id=visit.id,
        customer_id=visit.customer_id,
        stage=stage,
        input_type=input_type,
        user_input=user_input[:4000],
        outcome=outcome,
        key_pressed=key_pressed,
        agent_message=agent_message[:4000],
    )
    db.add(row)
    db.commit()
    return row


# ---------------------------------------------------------------------------
# Dashboard queries
# ---------------------------------------------------------------------------

def _visit_dict(db: Session, visit: Visit) -> dict[str, Any]:
    customer = db.get(Customer, visit.customer_id)
    technician = db.get(Technician, visit.technician_id) if visit.technician_id else None
    return {
        "id": visit.id,
        "reference": visit.reference,
        "customer_id": visit.customer_id,
        "customer_name": customer.name if customer else "",
        "phone": customer.phone if customer else "",
        "opt_out": bool(customer.opt_out) if customer else False,
        "language": visit.language,
        "technician_id": visit.technician_id,
        "technician_name": technician.name if technician else None,
        "slot_date": str(visit.slot_date),
        "slot_code": visit.slot_code,
        "status": visit.status,
        "appliance_type": visit.appliance_type,
        "problem": visit.problem,
        "address": visit.address,
        "landmark": visit.landmark,
        "preferred_time_slot": visit.preferred_time_slot,
        "is_urgent": visit.is_urgent,
        "requires_human": visit.requires_human,
        "decision_reason": visit.decision_reason,
        "source": visit.source,
        "call_attempts": visit.call_attempts,
        "follow_up_due": visit.follow_up_due,
    }


def schedule_grouped_by_technician(db: Session, slot_date: date | None = None) -> dict[str, Any]:
    day = slot_date or tomorrow()
    technicians = db.scalars(select(Technician).order_by(Technician.id)).all()
    visits = db.scalars(
        select(Visit)
        .where(Visit.slot_date == day, Visit.status.in_(ACTIVE_SCHEDULE_STATUSES))
        .order_by(Visit.slot_code, Visit.id)
    ).all()
    slots = db.scalars(
        select(TechnicianSlot).where(TechnicianSlot.slot_date == day)
    ).all()
    grouped = []
    for tech in technicians:
        tech_visits = [_visit_dict(db, v) for v in visits if v.technician_id == tech.id]
        tech_slots = [
            {"slot_code": s.slot_code, "status": s.status}
            for s in slots if s.technician_id == tech.id
        ]
        grouped.append({
            "technician_id": tech.id,
            "name": tech.name,
            "skills": [s.strip() for s in tech.skills.split(",") if s.strip()],
            "phone": tech.phone,
            "active": tech.active,
            "assigned_count": len(tech_visits),
            "max_visits_per_day": tech.max_visits_per_day,
            "slots": tech_slots,
            "visits": tech_visits,
        })
    return {"date": str(day), "slots": list(SLOTS), "technicians": grouped}


def dashboard_data(db: Session, slot_date: date | None = None) -> dict[str, Any]:
    day = slot_date or tomorrow()
    visits = db.scalars(select(Visit).order_by(Visit.reference)).all()
    visit_dicts = [_visit_dict(db, v) for v in visits]
    status_counts: dict[str, int] = {}
    for item in visit_dicts:
        status_counts[item["status"]] = status_counts.get(item["status"], 0) + 1

    waiting = db.scalars(
        select(WaitingListEntry).order_by(WaitingListEntry.priority, WaitingListEntry.id)
    ).all()
    waiting_dicts = []
    for entry in waiting:
        customer = db.get(Customer, entry.customer_id)
        waiting_dicts.append({
            "id": entry.id,
            "customer_id": entry.customer_id,
            "customer_name": customer.name if customer else "",
            "phone": customer.phone if customer else "",
            "language": customer.preferred_language if customer else "en",
            "appliance_type": entry.appliance_type,
            "problem": entry.problem,
            "preferred_time_slot": entry.preferred_time_slot,
            "priority": entry.priority,
            "status": entry.status,
            "notes": entry.notes,
        })

    responses = db.scalars(
        select(CallResponse).order_by(CallResponse.created_at.desc(), CallResponse.id.desc()).limit(100)
    ).all()
    history = [{
        "id": r.id,
        "call_id": r.call_id,
        "visit_id": r.visit_id,
        "customer_id": r.customer_id,
        "stage": r.stage,
        "input_type": r.input_type,
        "user_input": r.user_input,
        "outcome": r.outcome,
        "key_pressed": r.key_pressed,
        "agent_message": r.agent_message,
        "created_at": r.created_at.isoformat(),
    } for r in responses]

    escalations = [v for v in visit_dicts if v["requires_human"] or v["status"] == "human_review"]
    return {
        "date": str(day),
        "metrics": {
            "total_visits": len(visit_dicts),
            "confirmed": status_counts.get("confirmed", 0),
            "scheduled": status_counts.get("scheduled", 0),
            "cancelled": status_counts.get("cancelled", 0),
            "rescheduled": status_counts.get("rescheduled", 0),
            "no_answer": status_counts.get("no_answer", 0),
            "invalid_response": status_counts.get("invalid_response", 0),
            "pending_calls": status_counts.get("scheduled", 0) + status_counts.get("rescheduled", 0),
            "human_escalations": len(escalations),
            "waiting_list": len([w for w in waiting_dicts if w["status"] == "waiting"]),
        },
        "schedule": schedule_grouped_by_technician(db, day),
        "visits": visit_dicts,
        "waiting_list": waiting_dicts,
        "escalations": escalations,
        "call_history": history,
    }
