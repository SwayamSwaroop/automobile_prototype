
"""Create WhatsApp message and status tables.

Revision ID: d432ef50ab76
Revises: 0001_initial
Create Date: 2026-12-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Alembic revision identifiers
revision: str = "d432ef50ab76"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -----------------------------------------
    # WhatsApp messages
    # -----------------------------------------
    op.create_table(
        "whatsapp_messages",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "wa_message_id",
            sa.String(length=128),
            nullable=True,
        ),
        sa.Column(
            "direction",
            sa.String(length=16),
            nullable=False,
        ),
        sa.Column(
            "customer_phone",
            sa.String(length=32),
            nullable=False,
        ),
        sa.Column(
            "message_type",
            sa.String(length=32),
            nullable=False,
        ),
        sa.Column(
            "body",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "payload_json",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "delivery_status",
            sa.String(length=16),
            nullable=True,
        ),
        sa.Column(
            "error_code",
            sa.String(length=32),
            nullable=True,
        ),
        sa.Column(
            "error_title",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "event_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="rag_core",
    )

    op.create_index(
        "ix_rag_core_whatsapp_messages_customer_phone",
        "whatsapp_messages",
        ["customer_phone"],
        unique=False,
        schema="rag_core",
    )

    op.create_index(
        "ix_rag_core_whatsapp_messages_event_at",
        "whatsapp_messages",
        ["event_at"],
        unique=False,
        schema="rag_core",
    )

    op.create_index(
        "ix_rag_core_whatsapp_messages_wa_message_id",
        "whatsapp_messages",
        ["wa_message_id"],
        unique=True,
        schema="rag_core",
    )

    # -----------------------------------------
    # WhatsApp status events
    # -----------------------------------------
    op.create_table(
        "whatsapp_status_events",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "wa_message_id",
            sa.String(length=128),
            nullable=False,
        ),
        sa.Column(
            "recipient_phone",
            sa.String(length=32),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
        ),
        sa.Column(
            "error_code",
            sa.String(length=32),
            nullable=True,
        ),
        sa.Column(
            "error_title",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "pricing_category",
            sa.String(length=32),
            nullable=True,
        ),
        sa.Column(
            "pricing_model",
            sa.String(length=32),
            nullable=True,
        ),
        sa.Column(
            "payload_json",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "event_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="rag_core",
    )

    op.create_index(
        "ix_rag_core_whatsapp_status_events_wa_message_id",
        "whatsapp_status_events",
        ["wa_message_id"],
        unique=False,
        schema="rag_core",
    )


def downgrade() -> None:
    # Remove WhatsApp status events
    op.drop_index(
        "ix_rag_core_whatsapp_status_events_wa_message_id",
        table_name="whatsapp_status_events",
        schema="rag_core",
    )

    op.drop_table(
        "whatsapp_status_events",
        schema="rag_core",
    )

    # Remove WhatsApp messages
    op.drop_index(
        "ix_rag_core_whatsapp_messages_wa_message_id",
        table_name="whatsapp_messages",
        schema="rag_core",
    )

    op.drop_index(
        "ix_rag_core_whatsapp_messages_event_at",
        table_name="whatsapp_messages",
        schema="rag_core",
    )

    op.drop_index(
        "ix_rag_core_whatsapp_messages_customer_phone",
        table_name="whatsapp_messages",
        schema="rag_core",
    )

    op.drop_table(
        "whatsapp_messages",
        schema="rag_core",
    )
