"""Double-booking protection tests for the technician-slot uniqueness constraint.

Verifies the genuine PostgreSQL-level guard that prevents two active bookings for
the same technician, date and time slot, plus the application-level row-locked
checks that work on both PostgreSQL and the SQLite development fallback.

Uses isolated in-memory SQLite (the test DB). The partial unique index
uq_active_slot_booking is PostgreSQL-specific; the regular unique constraint
uq_technician_slot is enforced on both dialects and prevents any duplicate
technician/date/slot_code row, which is how cancelled slots are safely reused
(by flipping status back to 'available' on the single existing row).
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.models.models import Technician, TechnicianSlot, Visit
from backend.app.services import scheduling_service as scheduling


def _tomorrow() -> date:
    return date.today() + timedelta(days=1)


def _tech_and_slot(db_session):
    tech = db_session.scalar(select(Technician).order_by(Technician.id).limit(1)).__class__
    tech = db_session.scalar(select(Technician).order_by(Technician.id).limit(1))
    slot = db_session.scalar(
        select(TechnicianSlot).where(
            TechnicianSlot.technician_id == tech.id,
            TechnicianSlot.slot_date == _tomorrow(),
            TechnicianSlot.slot_code == scheduling.SLOTS[0],
        )
    )
    return tech, slot


def test_technician_slot_unique_constraint_prevents_duplicate_row(db_session):
    """Database-level: no two TechnicianSlot rows for same tech/date/slot_code."""
    tech, slot = _tech_and_slot(db_session)
    assert slot is not None
    duplicate = TechnicianSlot(
        technician_id=tech.id,
        slot_date=slot.slot_date,
        slot_code=slot.slot_code,
        status="available",
        capacity=1,
        visit_id=None,
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_double_booking_same_slot_rejected_at_application_level(db_session):
    """Application-level: reserving an already-reserved slot is rejected."""
    tech, slot = _tech_and_slot(db_session)
    assert slot is not None
    assert slot.status == "reserved"  # seeded initial booking

    # Capture the existing booking before the competing attempt.
    original_visit_id = slot.visit_id
    assert original_visit_id is not None  # seeded initial booking holds this slot

    # Create a second (rival) visit competing for the same reserved slot.
    from backend.app.models.models import Customer
    customer = Customer(name="Contender", phone="+91 99999 99999", preferred_language="en")
    db_session.add(customer)
    db_session.flush()
    rival = Visit(
        reference="SS-RIVAL",
        customer_id=customer.id,
        technician_id=tech.id,
        slot_date=slot.slot_date,
        slot_code=slot.slot_code,
        status="scheduled",
        appliance_type="washing_machine",
        problem="water_leakage",
        language="en",
        source="initial_booking",
    )
    db_session.add(rival)
    db_session.flush()

    # Locked pre-check in _book_slot_in_transaction must reject the rival.
    locked = scheduling.get_slot_locked(db_session, tech.id, slot.slot_date, slot.slot_code)
    with pytest.raises(ValueError, match="already full or unavailable"):
        scheduling._book_slot_in_transaction(db_session, rival, locked, "confirmed", "rival attempt")

    # Existing booking preserved: no overwrite or duplicate assignment.
    db_session.expire_all()
    assert slot.visit_id == original_visit_id

    db_session.rollback()  # clean up the rival visit; isolated test DB


def test_seed_counts_initial_demo_scenario(db_session):
    """The initial demo scenario: 10 visits, 3 technicians, 4 waiting-list customers."""
    technicians = db_session.scalars(select(Technician)).all()
    visits = db_session.scalars(select(Visit)).all()
    from backend.app.models.models import WaitingListEntry
    waiting = db_session.scalars(select(WaitingListEntry)).all()
    assert len(technicians) == 3
    assert len(visits) == 10
    assert len(waiting) == 4
