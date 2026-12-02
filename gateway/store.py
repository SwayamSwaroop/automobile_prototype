
import logging
import os
from contextlib import closing

import psycopg2

logger = logging.getLogger("gateway.store")

DATABASE_URL = os.environ["GATEWAY_DATABASE_URL"]
SESSION_HOURS = 24


def connect():
    return psycopg2.connect(
        dsn=DATABASE_URL,
        connect_timeout=5,
    )


def init_db():
    """Create the routing table if it does not exist."""
    with closing(connect()) as conn:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS rag_core.gateway_routes (
                        wa_id TEXT PRIMARY KEY,
                        platform TEXT NOT NULL,
                        updated_at TIMESTAMPTZ
                            NOT NULL DEFAULT NOW()
                    )
                    """
                )

    logger.info("Gateway PostgreSQL table ready")


def get_platform(wa_id: str) -> str | None:
    """Get customer's active project selection."""
    if not wa_id:
        return None

    with closing(connect()) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT platform
                FROM rag_core.gateway_routes
                WHERE wa_id = %s
                  AND updated_at >
                    NOW() - INTERVAL '24 hours'
                """,
                (wa_id,),
            )
            row = cursor.fetchone()

    return row[0] if row else None


def set_platform(wa_id: str, platform: str) -> None:
    """Save or update the selected project."""
    if platform not in {"hotel", "auto"}:
        raise ValueError("Invalid platform")

    with closing(connect()) as conn:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO rag_core.gateway_routes
                        (wa_id, platform, updated_at)
                    VALUES (%s, %s, NOW())
                    ON CONFLICT (wa_id)
                    DO UPDATE SET
                        platform = EXCLUDED.platform,
                        updated_at = NOW()
                    """,
                    (wa_id, platform),
                )


def clear_platform(wa_id: str) -> None:
    """Clear the customer's current selection."""
    with closing(connect()) as conn:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM rag_core.gateway_routes
                    WHERE wa_id = %s
                    """,
                    (wa_id,),
                )


init_db()
