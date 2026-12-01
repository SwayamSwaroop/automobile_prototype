"""
Pydantic schemas for the RAG module.

What this does
--------------
Defines the request/response shapes for the HTTP API and the small internal
data-transfer objects passed between services (a retrieved chunk and a finished
answer).

Why it exists
-------------
Explicit schemas validate incoming requests, document the API in the generated
OpenAPI docs, and give the internal code typed, self-describing objects instead
of loose dictionaries.
"""

from typing import Any, Optional

from pydantic import BaseModel, Field

# ----------------------------------------------------------------------
# Internal data-transfer objects (not exposed directly as API bodies)
# ----------------------------------------------------------------------


class RetrievedChunk(BaseModel):
    """A single document chunk returned by similarity search."""

    chunk_id: int
    document_id: int
    module_name: Optional[str] = None
    chunk_index: int
    chunk_title: Optional[str] = None
    chunk_text: str
    source_name: Optional[str] = None
    # Cosine similarity in [0, 1]; higher means more relevant.
    similarity: Optional[float] = None


class Citation(BaseModel):
    """A compact reference to a chunk that supported an answer (for the UI)."""

    chunk_id: int
    document_id: int
    source_name: Optional[str] = None
    chunk_index: int
    chunk_title: Optional[str] = None
    similarity: Optional[float] = None


class RagAnswer(BaseModel):
    """A completed (non-streaming) answer plus its supporting citations."""

    question: str
    answer: str
    # Detected question language ("hi" / "hinglish" / "en"). Lets the voice layer
    # pick the matching Piper voice.
    language: str
    served_from_cache: bool
    retrieved_chunk_count: int
    citations: list[Citation] = Field(default_factory=list)


# ----------------------------------------------------------------------
# HTTP request bodies
# ----------------------------------------------------------------------


class QueryRequest(BaseModel):
    """Body for asking a question (streaming and non-streaming endpoints)."""

    question: str = Field(..., min_length=2)
    module_name: Optional[str] = Field(
        default=None,
        description="Restrict retrieval to one logical document group.",
    )
    top_k: Optional[int] = Field(
        default=None,
        ge=1,
        le=50,
        description="How many chunks to retrieve (defaults to the configured value).",
    )


# ----------------------------------------------------------------------
# HTTP response bodies
# ----------------------------------------------------------------------


class DocumentUploadData(BaseModel):
    """Result of ingesting one document."""

    document_id: int
    source_name: str
    source_type: str
    module_name: Optional[str] = None
    total_chunks: int
    status: str


class ApiResponse(BaseModel):
    """Standard envelope: a message, a machine-readable code, and a data payload."""

    message: str
    code: str
    data: Any = None
