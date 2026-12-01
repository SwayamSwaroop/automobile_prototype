"""
SQLAlchemy ORM models for the RAG module.

What this does
--------------
Defines the four database tables the module owns:

- ``RagDocument``    : one row per ingested source file.
- ``RagChunk``       : one row per text chunk, with its pgvector embedding.
- ``RagQueryCache``  : answered questions kept for the semantic speed cache.
- ``RagQueryLog``    : a lightweight audit trail of questions asked.

Why it exists
-------------
These tables are the "memory" of the assistant. Documents are split into chunks,
each chunk is embedded into a vector, and retrieval finds the chunks nearest to a
question. The cache and log tables support fast repeat answers and basic
observability without adding heavy analytics.

All models inherit the shared ``Base`` (schema ``rag_core``) and carry no
tenant/auth columns — this is a single-tenant factory deployment.
"""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    JSON,
    func,
)
from pgvector.sqlalchemy import Vector

from apps.settings.config import settings
from apps.settings.databases.base_class import Base

# Vector width for every embedding column. Must equal the dimension requested
# from Gemini (see Settings.rag_embedding_dimension) and the migration.
EMBEDDING_DIMENSION = settings.rag_embedding_dimension


class RagDocument(Base):
    """One ingested source file (PDF, DOCX, XLSX, CSV, TXT/MD)."""

    __tablename__ = "rag_document"

    document_id = Column(Integer, primary_key=True, autoincrement=True)

    # Original filename and detected type (e.g. "PDF", "XLSX").
    source_name = Column(String(255), nullable=False)
    source_type = Column(String(20), nullable=False)

    # Optional logical grouping (e.g. "machines", "inventory", "rules").
    module_name = Column(String(100), nullable=True)

    # Where the uploaded file was saved, plus basic file metadata.
    file_path = Column(Text, nullable=True)
    file_mime_type = Column(String(150), nullable=True)
    file_size_bytes = Column(Integer, nullable=True)

    # Indexing lifecycle: INDEXING -> INDEXED / FAILED.
    status = Column(String(20), nullable=False, default="INDEXING")
    total_chunks = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)

    is_active = Column(Boolean, nullable=False, default=True)

    created_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(DateTime, nullable=True, onupdate=func.now())


class RagChunk(Base):
    """A single text chunk of a document, with its embedding vector."""

    __tablename__ = "rag_chunk"

    chunk_id = Column(Integer, primary_key=True, autoincrement=True)

    # The document this chunk belongs to.
    document_id = Column(Integer, nullable=False, index=True)
    module_name = Column(String(100), nullable=True, index=True)

    # Position within the document and a short human-readable title.
    chunk_index = Column(Integer, nullable=False)
    chunk_title = Column(String(255), nullable=True)
    chunk_text = Column(Text, nullable=False)
    token_estimate = Column(Integer, nullable=True)

    # The pgvector embedding used for similarity search.
    embedding = Column(Vector(EMBEDDING_DIMENSION), nullable=False)

    # Free-form metadata (source name, file path, embedding model, etc.).
    chunk_metadata = Column(JSON, nullable=True)

    is_active = Column(Boolean, nullable=False, default=True)

    created_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )


class RagQueryCache(Base):
    """A previously answered question, reused when a near-identical one arrives."""

    __tablename__ = "rag_query_cache"

    cache_id = Column(Integer, primary_key=True, autoincrement=True)

    # The original question and its embedding (searched for near-duplicates).
    question = Column(Text, nullable=False)
    question_embedding = Column(Vector(EMBEDDING_DIMENSION), nullable=False)

    # The answer that was generated for it, ready to replay.
    answer = Column(Text, nullable=False)

    # How many times this cached answer has been served.
    hit_count = Column(Integer, nullable=False, default=0)

    is_active = Column(Boolean, nullable=False, default=True)

    created_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(DateTime, nullable=True, onupdate=func.now())


class RagQueryLog(Base):
    """Lightweight record of a question, for auditing and debugging."""

    __tablename__ = "rag_query_log"

    query_log_id = Column(Integer, primary_key=True, autoincrement=True)

    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=True)

    # Whether the answer came from the semantic cache (True) or full RAG (False).
    served_from_cache = Column(Boolean, nullable=False, default=False)

    retrieved_chunk_count = Column(Integer, nullable=True)
    response_time_ms = Column(Integer, nullable=True)

    status = Column(String(20), nullable=False, default="SUCCESS")
    error_message = Column(Text, nullable=True)

    created_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
