from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from apps.business_chatbot import business_chatbot_services as service
from apps.business_chatbot.business_chatbot_auth import Principal, get_principal, require_ingest
from apps.business_chatbot.business_chatbot_demo import DEMO_DEALER_ID, demo_snapshot
from apps.business_chatbot.business_chatbot_schemas import AskRequest, KnowledgeSnapshot
from apps.settings.databases.postgres_db_connection import get_db
from apps.shared.exceptions import ForbiddenError

router = APIRouter(prefix="/business-chatbot", tags=["DMS  Chatbot"])
DB = Annotated[AsyncSession, Depends(get_db)]
Owner = Annotated[Principal, Depends(get_principal)]
IngestOwner = Annotated[Principal, Depends(require_ingest)]


def ok(data, code: str = "OK") -> dict:
    return {"message": "success", "data": data, "code": code}


@router.post("/knowledge/demo", summary="Index Tushi Motors sample snapshot (replaces existing demo data)")
async def index_demo(db: DB, principal: IngestOwner):
    if principal.dealer_id != DEMO_DEALER_ID:
        raise ForbiddenError("Demo data is reserved for tushi-motors")
    async with db.begin():
        data = await service.replace_snapshot(db, principal, demo_snapshot(), demo_only=True)
    return ok(data, "CHATBOT_KNOWLEDGE_INDEXED")


@router.put("/knowledge", summary="Replace the authenticated dealership's complete snapshot")
async def index_knowledge(payload: KnowledgeSnapshot, db: DB, principal: IngestOwner):
    async with db.begin():
        data = await service.replace_snapshot(db, principal, payload)
    return ok(data, "CHATBOT_KNOWLEDGE_INDEXED")


@router.post("/ask", summary="Ask a business question and persist the answer")
async def ask(payload: AskRequest, db: DB, principal: Owner):
    async with db.begin():
        data = await service.ask(db, principal, payload)
    return ok(data, "CHATBOT_ANSWER_GENERATED")


@router.get("/sessions", summary="List the authenticated user's chat sessions")
async def sessions(db: DB, principal: Owner, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    async with db.begin():
        data = await service.list_sessions(db, principal, limit, offset)
    return ok(data)


@router.get("/sessions/{session_id}/messages", summary="Read saved question/answer turns in chronological order")
async def messages(session_id: UUID, db: DB, principal: Owner, limit: int = Query(50, ge=1, le=100), after_sequence: int = Query(0, ge=0)):
    async with db.begin():
        data = await service.get_history(db, principal, session_id, limit, after_sequence)
    return ok(data)
