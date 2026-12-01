"""
Vector retrieval for the RAG module.

What this does
--------------
Given a question's embedding, finds the most relevant document chunks using
pgvector cosine distance, and converts them into typed ``RetrievedChunk`` /
``Citation`` objects for the rest of the pipeline.

Why it exists
-------------
This is the "retrieval" in Retrieval-Augmented Generation: it narrows the entire
knowledge base down to the handful of chunks most likely to contain the answer,
which are then handed to Gemini as grounding context. Keeping the SQL/vector
query isolated here makes it easy to tune (top-k, filters, indexing) later.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.rag.rag_models import RagChunk
from apps.rag.rag_schemas import Citation, RetrievedChunk

logger = logging.getLogger("rag.retriever")


async def retrieve_relevant_chunks(
    *,
    db: AsyncSession,
    query_embedding: list[float],
    top_k: int,
    module_name: Optional[str] = None,
) -> list[RetrievedChunk]:
    """Return the ``top_k`` active chunks nearest to the query embedding.

    Cosine distance is turned into a cosine similarity in [0, 1] (``1 - distance``)
    so higher always means "more relevant", which is friendlier for callers and
    logging. An optional ``module_name`` restricts the search to one group.
    """

    distance = RagChunk.embedding.cosine_distance(query_embedding).label("distance")

    statement = (
        select(RagChunk, distance)
        .where(RagChunk.is_active.is_(True))
        .order_by(distance)
        .limit(top_k)
    )

    if module_name:
        statement = statement.where(RagChunk.module_name == module_name)

    result = await db.execute(statement)
    rows = result.all()

    retrieved: list[RetrievedChunk] = []

    for chunk, distance_value in rows:
        similarity = None
        if distance_value is not None:
            similarity = 1.0 - float(distance_value)

        metadata = chunk.chunk_metadata or {}

        retrieved.append(
            RetrievedChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                module_name=chunk.module_name,
                chunk_index=chunk.chunk_index,
                chunk_title=chunk.chunk_title,
                chunk_text=chunk.chunk_text,
                source_name=metadata.get("source_name"),
                similarity=similarity,
            )
        )

    return retrieved


def build_citations(chunks: list[RetrievedChunk]) -> list[Citation]:
    """Convert retrieved chunks into compact citations for the UI."""

    return [
        Citation(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            source_name=chunk.source_name,
            chunk_index=chunk.chunk_index,
            chunk_title=chunk.chunk_title,
            similarity=chunk.similarity,
        )
        for chunk in chunks
    ]
