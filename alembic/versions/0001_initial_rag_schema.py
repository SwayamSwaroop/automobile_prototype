"""Initial RAG schema: pgvector extension, rag_core schema, and tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-07-30

What this migration does
------------------------
1. Enables the pgvector extension (needed for the embedding columns).
2. Creates the dedicated ``rag_core`` schema.
3. Creates the four RAG tables: documents, chunks, semantic query cache, and
   the query log.

Setup only needs Postgres running (with the pgvector package installed) and an
empty database created; ``alembic upgrade head`` does the rest.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from apps.settings.config import settings

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Schema and embedding width. The dimension must match the value the embedding
# client requests from Gemini (Settings.rag_embedding_dimension).
SCHEMA = "rag_core"
EMBEDDING_DIMENSION = settings.rag_embedding_dimension


def upgrade() -> None:
    # Extension and schema must exist before any table uses the vector type.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    op.create_table(
        "rag_document",
        sa.Column("document_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("module_name", sa.String(length=100), nullable=True),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("file_mime_type", sa.String(length=150), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="INDEXING",
        ),
        sa.Column("total_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        schema=SCHEMA,
    )

    op.create_table(
        "rag_chunk",
        sa.Column("chunk_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("module_name", sa.String(length=100), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_title", sa.String(length=255), nullable=True),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column("token_estimate", sa.Integer(), nullable=True),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSION), nullable=False),
        sa.Column("chunk_metadata", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rag_chunk_document_id",
        "rag_chunk",
        ["document_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rag_chunk_module_name",
        "rag_chunk",
        ["module_name"],
        schema=SCHEMA,
    )

    op.create_table(
        "rag_query_cache",
        sa.Column("cache_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("question_embedding", Vector(EMBEDDING_DIMENSION), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        schema=SCHEMA,
    )

    op.create_table(
        "rag_query_log",
        sa.Column("query_log_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column(
            "served_from_cache",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("retrieved_chunk_count", sa.Integer(), nullable=True),
        sa.Column("response_time_ms", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="SUCCESS",
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("rag_query_log", schema=SCHEMA)
    op.drop_table("rag_query_cache", schema=SCHEMA)
    op.drop_index("ix_rag_chunk_module_name", table_name="rag_chunk", schema=SCHEMA)
    op.drop_index("ix_rag_chunk_document_id", table_name="rag_chunk", schema=SCHEMA)
    op.drop_table("rag_chunk", schema=SCHEMA)
    op.drop_table("rag_document", schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
