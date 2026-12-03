
"""
Tables whatsapp:v2

Revision ID: 99600fa2938e
Revises: c24cd4bbf61d
Create Date: 2026-12-03 10:22:58.526616
"""

from typing import Sequence, Union


# Alembic revision identifiers
revision: str = "99600fa2938e"
down_revision: Union[str, None] = "c24cd4bbf61d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # No schema changes required.
    # gateway_routes already exists in PostgreSQL.
    pass


def downgrade() -> None:
    # Nothing to reverse.
    pass
