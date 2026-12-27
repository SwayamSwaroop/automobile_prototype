
"""
SQLAlchemy model for WhatsApp Gateway routing.

Uses the existing Base and rag_core schema.
"""

from sqlalchemy import Column, Text, DateTime, func

from apps.settings.databases.base_class import Base


class GatewayRoute(Base):
    __tablename__ = "gateway_routes"

    wa_id = Column(
        Text,
        primary_key=True,
    )

    platform = Column(
        Text,
        nullable=False,
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
