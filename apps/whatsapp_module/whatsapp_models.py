"""WhatsApp message logs and delivery events for the automobile prototype."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from apps.settings.databases.base_class import Base

DIRECTIONS = ("inbound", "outbound")
DELIVERY_STATUSES = ("sent", "delivered", "read", "failed")


class WhatsAppMessageInfo(Base):
    __tablename__ = "whatsapp_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # NULL only for outbound sends that Meta rejected (no id issued)
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_status: Mapped[str | None] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32))
    error_title: Mapped[str | None] = mapped_column(String(255))
    event_at: Mapped[datetime] = mapped_column(DateTime, index=True, nullable=False)


class WhatsAppStatusEventInfo(Base):
    __tablename__ = "whatsapp_status_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wa_message_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    recipient_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(32))
    error_title: Mapped[str | None] = mapped_column(String(255))
    # pricing.category / pricing.pricing_model: what Meta billed this message as
    pricing_category: Mapped[str | None] = mapped_column(String(32))
    pricing_model: Mapped[str | None] = mapped_column(String(32))
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    event_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
