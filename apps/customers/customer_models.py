"""Customer and vehicle models using the application's existing Base.

The existing Base.metadata defines the rag_core schema. No per-table schema override.
"""

from datetime import datetime, date
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column
from apps.settings.databases.base_class import Base


class VoiceCustomer(Base):
    __tablename__ = "customer"
    __table_args__ = (
        UniqueConstraint(
            "dealer_id", "mobile_number", name="uq_voice_customer_dealer_mobile"
        ),
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    mobile_number: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(160))
    loyalty_points: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class VoiceVehicle(Base):
    __tablename__ = "vehicle"
    __table_args__ = (
        UniqueConstraint(
            "dealer_id", "registration", name="uq_voice_vehicle_dealer_registration"
        ),
    )
    vehicle_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    dealer_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("dealer.dealer_id"), nullable=False
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customer.customer_id")
    )
    registration: Mapped[str | None] = mapped_column(String(24), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120))
    last_visit: Mapped[date | None] = mapped_column(Date, nullable=True)
    warranty_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default="unknown"
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
