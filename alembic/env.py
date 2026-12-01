"""
Alembic migration environment for the RAG module.

What this does
--------------
Wires Alembic to the application's own settings and models: it loads the
synchronous database URL from ``Settings.sync_db_url`` (psycopg2 driver) and the
target schema from ``apps.settings.databases.base.target_metadata``.

Why it exists
-------------
Keeping the connection string and metadata in the application (not duplicated in
alembic.ini) means migrations always target the same database the app uses, and
running migrations stays the familiar ``alembic upgrade head``.
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Ensure the project root is importable when Alembic runs from the command line.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from apps.settings.config import settings  # noqa: E402
from apps.settings.databases.base import target_metadata  # noqa: E402

# Alembic Config object (reads alembic.ini for logging configuration).
config = context.config

# Inject the application's sync database URL so alembic.ini needs no secrets.
config.set_main_option("sqlalchemy.url", settings.sync_db_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def run_migrations_offline() -> None:
    """Run migrations without a live DB connection (emits SQL to stdout)."""

    # The alembic_version table lives in the default schema; the rag_core schema
    # itself is created by the first migration, so it cannot host that table yet.
    context.configure(
        url=settings.sync_db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database connection."""

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
