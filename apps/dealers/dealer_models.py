"""Dealership records shared by CRM and voice call orchestration."""

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column
from apps.settings.databases.base_class import Base


class VoiceDealer(Base):
    __tablename__ = "dealer"
    dealer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    caller_number: Mapped[str | None] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
