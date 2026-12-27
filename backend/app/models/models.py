"""PostgreSQL operational schema for SevaSetu AI."""

from datetime import date, datetime
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.db import Base


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    preferred_language: Mapped[str] = mapped_column(String(5), default="en")
    opt_out: Mapped[bool] = mapped_column(Boolean, default=False)
    opt_out_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    opt_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    visits: Mapped[list["Visit"]] = relationship(back_populates="customer")
    waiting_entries: Mapped[list["WaitingListEntry"]] = relationship(back_populates="customer")


class Technician(Base):
    __tablename__ = "technicians"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    skills: Mapped[str] = mapped_column(String(300))
    phone: Mapped[str] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    max_visits_per_day: Mapped[int] = mapped_column(Integer, default=4)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    visits: Mapped[list["Visit"]] = relationship(back_populates="technician")


class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"), nullable=True)
    slot_date: Mapped[date] = mapped_column(Date, index=True)
    slot_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="scheduled")
    appliance_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    problem: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(160), nullable=True)
    preferred_time_slot: Mapped[str | None] = mapped_column(String(16), nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="en")
    is_urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_human: Mapped[bool] = mapped_column(Boolean, default=False)
    decision_reason: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(24), default="initial_booking")
    call_attempts: Mapped[int] = mapped_column(Integer, default=0)
    follow_up_due: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    customer: Mapped["Customer"] = relationship(back_populates="visits")
    technician: Mapped["Technician | None"] = relationship(back_populates="visits")
    call_responses: Mapped[list["CallResponse"]] = relationship(back_populates="visit")
    final_schedule: Mapped["FinalSchedule | None"] = relationship(
        back_populates="visit", uselist=False
    )

    __table_args__ = (
        Index("ix_visits_date_status", "slot_date", "status"),
        Index("ix_visits_tech_date", "technician_id", "slot_date"),
    )


class TechnicianSlot(Base):
    """One slot row per technician/date/time window.

    The UNIQUE constraint plus row-level locking in scheduling_service enforces
    slot uniqueness at the database level as well as the application level.
    """

    __tablename__ = "technician_slots"

    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"))
    slot_date: Mapped[date] = mapped_column(Date)
    slot_code: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(20), default="available")
    # available | reserved | unavailable | blocked
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "technician_id", "slot_date", "slot_code", name="uq_technician_slot"
        ),
        Index("ix_technician_slots_date_status", "slot_date", "status"),
        Index(
            "uq_active_slot_booking",
            "technician_id",
            "slot_date",
            "slot_code",
            unique=True,
            postgresql_where=text("status = 'reserved'"),
        ),
    )


class WaitingListEntry(Base):
    __tablename__ = "waiting_list"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    appliance_type: Mapped[str] = mapped_column(String(40))
    problem: Mapped[str] = mapped_column(String(80))
    preferred_time_slot: Mapped[str | None] = mapped_column(String(16), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(160), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=5)
    status: Mapped[str] = mapped_column(String(20), default="waiting")
    # waiting | offered | assigned | declined | human_review
    assigned_visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    customer: Mapped["Customer"] = relationship(back_populates="waiting_entries")

    __table_args__ = (Index("ix_waiting_list_status_priority", "status", "priority"),)


class CallResponse(Base):
    """Persistent record of every call interaction, including invalid/no-answer."""

    __tablename__ = "call_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[str] = mapped_column(String(40), index=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    stage: Mapped[str] = mapped_column(String(30))
    input_type: Mapped[str] = mapped_column(String(20))
    user_input: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(String(40))
    key_pressed: Mapped[str | None] = mapped_column(String(4), nullable=True)
    agent_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    visit: Mapped["Visit"] = relationship(back_populates="call_responses")

    __table_args__ = (Index("ix_call_responses_visit_created", "visit_id", "created_at"),)


class FinalSchedule(Base):
    """Materialized tomorrow schedule, updated inside scheduling transactions."""

    __tablename__ = "final_schedule"

    id: Mapped[int] = mapped_column(primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id"), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"))
    slot_date: Mapped[date] = mapped_column(Date, index=True)
    slot_code: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(30), default="confirmed")
    decision_reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    visit: Mapped["Visit"] = relationship(back_populates="final_schedule")

    __table_args__ = (Index("ix_final_schedule_date_tech", "slot_date", "technician_id"),)
