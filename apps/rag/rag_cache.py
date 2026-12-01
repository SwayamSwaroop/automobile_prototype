"""
Semantic query cache for the RAG module (Phase 2 — for speed).

What this does
--------------
Looks up whether a question very similar to the incoming one has already been
answered, and stores freshly generated answers for future reuse. Similarity is
measured on the question embedding using pgvector cosine distance.

Why it exists
-------------
Full retrieval + Gemini generation costs time and money. Factory workers often
ask the same things ("what's the pressure limit on line 3?"), so returning a
previously generated answer for a near-identical question makes the assistant
feel instant and reduces API usage. The documents remain the source of truth —
this cache only ever replays answers that were themselves grounded in documents.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.rag.rag_models import RagQueryCache
from apps.settings.config import settings

logger = logging.getLogger("rag.cache")


async def find_cached_answer(
    *,
    db: AsyncSession,
    question_embedding: list[float],
) -> Optional[str]:
    """Return a cached answer if a stored question is similar enough, else None.

    "Similar enough" means cosine similarity at or above the configured
    threshold. On a hit, the entry's ``hit_count`` is incremented so we can see
    which answers are reused most.
    """

    if not settings.rag_cache_enabled:
        return None

    distance = RagQueryCache.question_embedding.cosine_distance(
        question_embedding
    ).label("distance")

    statement = (
        select(RagQueryCache, distance)
        .where(RagQueryCache.is_active.is_(True))
        .order_by(distance)
        .limit(1)
    )

    result = await db.execute(statement)
    row = result.first()

    if row is None:
        return None

    cache_entry, distance_value = row

    if distance_value is None:
        return None

    similarity = 1.0 - float(distance_value)

    if similarity < settings.rag_cache_similarity_threshold:
        return None

    cache_entry.hit_count += 1
    await db.flush()

    logger.info(
        "Semantic cache hit | similarity=%.4f cache_id=%s",
        similarity,
        cache_entry.cache_id,
    )

    return cache_entry.answer


async def store_cached_answer(
    *,
    db: AsyncSession,
    question: str,
    question_embedding: list[float],
    answer: str,
) -> None:
    """Persist a question/answer pair so future similar questions can reuse it."""

    if not settings.rag_cache_enabled:
        return

    cache_entry = RagQueryCache(
        question=question,
        question_embedding=question_embedding,
        answer=answer,
        hit_count=0,
    )

    db.add(cache_entry)
    await db.flush()
