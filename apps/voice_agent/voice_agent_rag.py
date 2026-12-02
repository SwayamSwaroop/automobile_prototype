"""In-process integration with user's existing RagService; NO new vector DB/LLM."""

import logging
from collections.abc import AsyncIterator

from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apps.rag.rag_services import RagService
from apps.settings.config import settings

logger = logging.getLogger("voice_agent.rag")


def ready_rag(request: Request) -> RagService:
    service = getattr(request.app.state, "rag_service", None)
    if not isinstance(service, RagService) or not service.is_ready:
        raise HTTPException(503, "Existing dealership RAG is unavailable")
    if settings.rag_cache_enabled:
        # Existing shared cache is not scoped by document/module or tenant.
        # Never allow a prior answer from another domain to leak into a call.
        raise HTTPException(
            503, "Disable RAG_CACHE_ENABLED until cache scoping is fixed"
        )
    if not settings.voice_rag_module_name.strip():
        raise HTTPException(503, "VOICE_RAG_MODULE_NAME must be configured")
    return service


async def answer_question(service: RagService, db: AsyncSession, question: str):
    return await service.answer(
        db=db,
        question=question,
        module_name=settings.voice_rag_module_name,
        top_k=settings.rag_top_k,
    )


async def stream_question(
    service: RagService, db: AsyncSession, question: str
) -> AsyncIterator[str]:
    async for sentence in service.answer_stream(
        db=db,
        question=question,
        module_name=settings.voice_rag_module_name,
        top_k=settings.rag_top_k,
    ):
        if sentence:
            yield sentence
