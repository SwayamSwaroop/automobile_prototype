"""Voice-specific PostgreSQL records using the existing application Base.

The shared Base.metadata provides rag_core; no duplicate Base or table schemas.
"""

from enum import StrEnum
from datetime import datetime, date, time
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    JSON,
    func,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column
from apps.settings.databases.base_class import Base
from apps.dealers.dealer_models import VoiceDealer
from apps.customers.customer_models import VoiceCustomer, VoiceVehicle


# Existing v8 domain types retained for backwards compatibility.
class CallRequestState(StrEnum):
    IN_PROGRESS = "in_progress"
    QUEUED = "queued"
    UNKNOWN = "unknown"
    REJECTED = "rejected"


class CallbackState(StrEnum):
    REQUESTED = "requested"


class VoiceCall(Base):
    __tablename__ = "call"
    __table_args__ = (Index("ix_voice_call_dealer_updated", "dealer_id", "updated_at"),)
    execution_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customer.customer_id")
    )
    call_direction: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown"
    )
    caller_number: Mapped[str | None] = mapped_column(String(20))
    recipient_number: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    transcript: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    extracted_fields: Mapped[dict | None] = mapped_column(JSON)
    tool_call_logs: Mapped[list | None] = mapped_column(JSON)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_cost: Mapped[float | None] = mapped_column(Numeric(12, 5))
    review_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class VoiceBookingRequest(Base):
    """Conversation-derived interest is NOT a booking, even if the agent said booked."""

    __tablename__ = "booking_request"
    __table_args__ = (
        UniqueConstraint("dealer_id", "execution_id", name="uq_voice_request_per_call"),
    )
    request_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    execution_id: Mapped[str] = mapped_column(
        String(80), ForeignKey("call.execution_id"), nullable=False
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customer.customer_id")
    )
    vehicle_registration: Mapped[str | None] = mapped_column(String(24))
    vehicle_model: Mapped[str | None] = mapped_column(String(120))
    preferred_date: Mapped[str | None] = mapped_column(String(40))
    preferred_time: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(
        String(32), default="needs_review", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class VoiceSlot(Base):
    __tablename__ = "slot"
    __table_args__ = (
        UniqueConstraint(
            "dealer_id",
            "service_date",
            "start_time",
            "service_type",
            name="uq_voice_slot",
        ),
    )
    slot_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    service_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    service_type: Mapped[str] = mapped_column(String(120), nullable=False)
    is_reserved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class VoiceAppointment(Base):
    __tablename__ = "appointment"
    __table_args__ = (
        UniqueConstraint(
            "dealer_id", "request_key", name="uq_voice_appointment_request_key"
        ),
        UniqueConstraint("slot_id", name="uq_voice_appointment_slot_id"),
    )
    appointment_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customer.customer_id"), nullable=False
    )
    vehicle_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vehicle.vehicle_id")
    )
    slot_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("slot.slot_id"), nullable=False
    )
    request_key: Mapped[str] = mapped_column(String(80), nullable=False)
    execution_id: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(
        String(30), default="demo_reserved", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class VoiceCallMessage(Base):
    """One ordered spoken turn from an authoritative Bolna transcript.

    Imported after a call (not a live recording). Re-sync updates the same rows.
    Inherits the EXISTING Base and its rag_core metadata; no schema override.
    """

    __tablename__ = "call_message"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "sequence_no", name="uq_voice_call_message_sequence"
        ),
        Index("ix_voice_call_message_execution", "execution_id"),
    )
    message_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    execution_id: Mapped[str] = mapped_column(
        String(80), ForeignKey("call.execution_id", ondelete="CASCADE"), nullable=False
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(20), nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    domain_route: Mapped[str | None] = mapped_column(String(40))
    review_flag: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
