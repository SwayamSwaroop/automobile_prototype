"""
HTTP API for the RAG module.

What this does
--------------
Exposes the RAG capability over HTTP so it can be exercised on its own, entirely
independently of the voice pipeline:

- ``GET  /rag/health``            : readiness of the RAG service.
- ``POST /rag/documents/upload``  : ingest and index one document.
- ``POST /rag/query``             : ask a question, get the full answer + citations.
- ``POST /rag/query/stream``      : ask a question, stream the answer as sentences.

Why it exists
-------------
These endpoints let us build and validate the whole RAG flow (ingest → retrieve →
grounded answer → streaming) independently of the voice layer. In production the
voice layer calls ``RagService`` in-process; this router is the same capability
made reachable over HTTP for testing and admin use.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from apps.rag.rag_schemas import ApiResponse, QueryRequest
from apps.rag.rag_services import RagService
from apps.rag.rag_text import detect_language
from apps.settings.config import settings
from apps.settings.databases.postgres_db_connection import get_db

logger = logging.getLogger("rag.router")

router = APIRouter(prefix="/rag", tags=["RAG"])


def get_rag_service(request: Request) -> RagService:
    """Return the application's RagService, or 503 if it is unavailable."""

    service = getattr(request.app.state, "rag_service", None)

    if not isinstance(service, RagService) or not service.is_ready:
        raise HTTPException(
            status_code=503,
            detail="RAG service is not ready. Check the database and GEMINI_API_KEY.",
        )

    return service


@router.get("/health")
async def rag_health(request: Request) -> JSONResponse:
    """Report whether the RAG service is ready to answer questions."""

    service = getattr(request.app.state, "rag_service", None)
    is_ready = isinstance(service, RagService) and service.is_ready
    status_code = 200 if is_ready else 503

    return JSONResponse(
        status_code=status_code,
        content={
            "message": "RAG service is ready" if is_ready else "RAG service is unavailable",
            "code": "RAG_READY" if is_ready else "RAG_UNAVAILABLE",
            "data": {
                "rag_ready": is_ready,
                "embedding_model": settings.gemini_embedding_model,
                "chat_model": settings.gemini_chat_model,
                "embedding_dimension": settings.rag_embedding_dimension,
            },
        },
    )


@router.post("/documents/upload")
async def upload_document(
    module_name: Optional[str] = Form(default=None),
    file: UploadFile = File(...),
    service: RagService = Depends(get_rag_service),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Ingest and index one document (PDF, DOCX, XLSX, CSV, TXT/MD)."""

    try:
        result = await service.ingest_document(
            db=db,
            file=file,
            module_name=module_name,
        )
    except ValueError as exc:
        # Validation problems (bad type, empty document) are client errors.
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Document upload failed.")
        raise HTTPException(status_code=500, detail="Failed to ingest the document.")

    return JSONResponse(
        status_code=201,
        content=ApiResponse(
            message="Document ingested and indexed successfully",
            code="RAG_DOCUMENT_INDEXED",
            data=result.model_dump(),
        ).model_dump(),
    )


@router.post("/query")
async def ask_question(
    payload: QueryRequest,
    service: RagService = Depends(get_rag_service),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Answer a question and return the full answer plus citations."""

    try:
        answer = await service.answer(
            db=db,
            question=payload.question,
            module_name=payload.module_name,
            top_k=payload.top_k,
        )
    except Exception:
        logger.exception("Query failed.")
        raise HTTPException(status_code=500, detail="Failed to generate an answer.")

    return JSONResponse(
        status_code=200,
        content=ApiResponse(
            message="Answer generated successfully",
            code="RAG_ANSWER_GENERATED",
            data=answer.model_dump(),
        ).model_dump(),
    )


@router.post("/query/stream")
async def ask_question_stream(
    payload: QueryRequest,
    service: RagService = Depends(get_rag_service),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Answer a question, streaming the reply as Server-Sent Events.

    Each event is one complete sentence — the same unit the voice layer will feed
    to Piper. This endpoint mirrors what the in-process streaming call produces.
    """

    async def event_source():
        # First frame announces the detected language so the voice layer can
        # select the matching Piper voice before the sentences arrive.
        yield f"event: language\ndata: {detect_language(payload.question)}\n\n"
        try:
            async for sentence in service.answer_stream(
                db=db,
                question=payload.question,
                module_name=payload.module_name,
                top_k=payload.top_k,
            ):
                # SSE frame: one sentence per event.
                yield f"data: {sentence}\n\n"
        except Exception:
            logger.exception("Streaming query failed.")
            yield "event: error\ndata: Failed to generate an answer.\n\n"

    return StreamingResponse(event_source(), media_type="text/event-stream")
