
"""Service reminder and booking models for Motorix."""

from datetime import date, datetime, time

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.settings.databases.base_class import Base


class ServiceReminder(Base):
    __tablename__ = "service_reminders"

    __table_args__ = (
        UniqueConstraint(
            "dealer_id",
            "request_key",
            name="uq_service_reminder_dealer_request",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )

    dealer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("dealer.dealer_id"),
        nullable=False,
    )

    customer_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("customer.customer_id"),
        nullable=False,
    )

    vehicle_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vehicle.vehicle_id"),
        nullable=False,
    )

    customer_phone: Mapped[str] = mapped_column(
        String(32), nullable=False
    )

    request_key: Mapped[str] = mapped_column(
        String(128), nullable=False
    )

    template_name: Mapped[str] = mapped_column(
        String(128), nullable=False
    )

    wa_message_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
        server_default="pending",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ServiceBookingSession(Base):
    __tablename__ = "service_booking_sessions"

    __table_args__ = (
        UniqueConstraint(
            "dealer_id",
            "customer_phone",
            name="uq_booking_session_dealer_phone",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )

    dealer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("dealer.dealer_id"),
        nullable=False,
    )

    customer_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("customer.customer_id"),
        nullable=False,
    )

    vehicle_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vehicle.vehicle_id"),
        nullable=False,
    )

    reminder_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("service_reminders.id"),
        nullable=False,
    )

    customer_phone: Mapped[str] = mapped_column(
        String(32), nullable=False
    )

    step: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="awaiting_response",
    )

    preferred_date: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )

    preferred_time: Mapped[time | None] = mapped_column(
        Time(timezone=False), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ServiceBookingRequest(Base):
    __tablename__ = "service_booking_requests"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )

    dealer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("dealer.dealer_id"),
        nullable=False,
    )

    customer_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("customer.customer_id"),
        nullable=False,
    )

    vehicle_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vehicle.vehicle_id"),
        nullable=False,
    )

    reminder_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("service_reminders.id"),
        nullable=False,
    )

    customer_phone: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )

    # Vehicle details are stored as snapshots
    # so historical bookings remain accurate.
    vehicle_model: Mapped[str] = mapped_column(
        String(120), nullable=False
    )

    registration_number: Mapped[str] = mapped_column(
        String(24), nullable=False
    )

    preferred_date: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    preferred_time: Mapped[time] = mapped_column(
        Time(timezone=False), nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending_confirmation",
        server_default="pending_confirmation",
    )

    source_message_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
