"""Snapshot indexing, scoped vector retrieval and persistent chat turns."""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from apps.business_chatbot import business_chatbot_ai as ai
from apps.business_chatbot.business_chatbot_auth import Principal
from apps.business_chatbot.business_chatbot_models import BusinessChatSession, BusinessChatTurn, BusinessKnowledgeChunk
from apps.business_chatbot.business_chatbot_schemas import AskRequest, KnowledgeSnapshot, ChatSessionData, ChatTurnData
from apps.settings.config import settings
from apps.shared.exceptions import NotFoundError, AppError, ConflictError


async def replace_snapshot(db: AsyncSession, principal: Principal, snapshot: KnowledgeSnapshot, *, demo_only: bool = False) -> dict:
    # Embed before replacing old rows; a failed provider request leaves existing data intact.
    texts = [f"{item.title}\n{item.content}" for item in snapshot.items]
    vectors = await ai.embed(texts)
    # Serialize simultaneous imports for this dealership. The router owns the transaction.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": f"business-chatbot:{principal.dealer_id}"})
    if demo_only:
        existing = await db.scalar(select(BusinessKnowledgeChunk.id).where(BusinessKnowledgeChunk.dealer_id == principal.dealer_id, BusinessKnowledgeChunk.dataset_type != "DEMO").limit(1))
        if existing is not None:
            raise ConflictError("Demo indexing cannot overwrite a non-demo snapshot")
    await db.execute(delete(BusinessKnowledgeChunk).where(BusinessKnowledgeChunk.dealer_id == principal.dealer_id))
    db.add_all([BusinessKnowledgeChunk(dealer_id=principal.dealer_id, source_key=item.source_key, title=item.title, content=item.content, as_of=snapshot.as_of, dataset_type=snapshot.dataset_type, embedding_model=settings.gemini_embedding_model, embedding=vector) for item, vector in zip(snapshot.items, vectors, strict=True)])
    await db.flush()
    return {"dealer_id": principal.dealer_id, "as_of": snapshot.as_of, "dataset_type": snapshot.dataset_type, "indexed_chunks": len(texts)}


def owner_scope(principal: Principal):
    return (BusinessChatSession.dealer_id == principal.dealer_id, BusinessChatSession.user_id == principal.user_id)


async def get_session(db: AsyncSession, principal: Principal, session_id: UUID, *, lock: bool = False) -> BusinessChatSession:
    stmt = select(BusinessChatSession).where(*owner_scope(principal), BusinessChatSession.id == session_id)
    if lock:
        stmt = stmt.with_for_update()
    session = await db.scalar(stmt)
    if session is None:
        raise NotFoundError("Chat session not found")
    return session


async def list_sessions(db: AsyncSession, principal: Principal, limit: int, offset: int) -> dict:
    stmt = select(BusinessChatSession).where(*owner_scope(principal)).order_by(BusinessChatSession.updated_at.desc(), BusinessChatSession.id.desc()).offset(offset).limit(limit + 1)
    rows = list((await db.scalars(stmt)).all())
    return {"items": [ChatSessionData.model_validate(row) for row in rows[:limit]], "next_offset": offset + limit if len(rows) > limit else None}


async def get_history(db: AsyncSession, principal: Principal, session_id: UUID, limit: int, after_sequence: int) -> dict:
    session = await get_session(db, principal, session_id)
    stmt = select(BusinessChatTurn).where(BusinessChatTurn.session_id == session.id, BusinessChatTurn.sequence > after_sequence).order_by(BusinessChatTurn.sequence).limit(limit + 1)
    rows = list((await db.scalars(stmt)).all())
    return {"session": ChatSessionData.model_validate(session), "items": [ChatTurnData.model_validate(row) for row in rows[:limit]], "next_after_sequence": rows[limit - 1].sequence if len(rows) > limit else None}


async def retrieve(db: AsyncSession, principal: Principal, vector: list[float]) -> list[dict]:
    distance = BusinessKnowledgeChunk.embedding.cosine_distance(vector).label("distance")
    stmt = select(BusinessKnowledgeChunk.id, BusinessKnowledgeChunk.source_key, BusinessKnowledgeChunk.title, BusinessKnowledgeChunk.content, BusinessKnowledgeChunk.as_of, BusinessKnowledgeChunk.dataset_type, distance).where(BusinessKnowledgeChunk.dealer_id == principal.dealer_id, BusinessKnowledgeChunk.embedding_model == settings.gemini_embedding_model).order_by(distance, BusinessKnowledgeChunk.source_key).limit(settings.rag_top_k)
    rows = (await db.execute(stmt)).all()
    return [{"chunk_id": str(r.id), "source_key": r.source_key, "title": r.title, "content": r.content, "as_of": r.as_of.isoformat(), "dataset_type": r.dataset_type, "similarity": round(1.0 - float(r.distance), 4)} for r in rows]


async def ask(db: AsyncSession, principal: Principal, payload: AskRequest) -> ChatTurnData:
    # Lock existing sessions so two simultaneous turns cannot reorder history.
    if payload.session_id is None:
        session = BusinessChatSession(dealer_id=principal.dealer_id, user_id=principal.user_id, title=payload.question[:120])
        db.add(session)
        await db.flush()
    else:
        session = await get_session(db, principal, payload.session_id, lock=True)
    stmt = select(BusinessChatTurn).where(BusinessChatTurn.session_id == session.id).order_by(BusinessChatTurn.sequence.desc()).limit(2)
    recent = list((await db.scalars(stmt)).all())
    sequence = recent[0].sequence + 1 if recent else 1
    history = [{"question": turn.question[:600], "answer": turn.answer[:900]} for turn in reversed(recent)]
    query = payload.question
    # Include a bounded previous question for short follow-ups in any supported language.
    if recent and len(query) <= 100:
        query = f"Current question: {query}\nPrevious question: {recent[0].question[:450]}"
    available = await db.scalar(select(BusinessKnowledgeChunk.id).where(BusinessKnowledgeChunk.dealer_id == principal.dealer_id, BusinessKnowledgeChunk.embedding_model == settings.gemini_embedding_model).limit(1))
    if available is None:
        raise AppError("No compatible knowledge snapshot. Index the dealership data first.", status_code=409, code="CHATBOT_KNOWLEDGE_REQUIRED")
    vector = (await ai.embed([query], query=True))[0]
    sources = await retrieve(db, principal, vector)
    if not sources:
        raise AppError("No compatible knowledge snapshot. Index the dealership data first.", status_code=409, code="CHATBOT_KNOWLEDGE_REQUIRED")
    # Metadata is persisted but only useful grounding text goes to Gemini.
    grounding = [{k: s[k] for k in ("source_key", "title", "content", "as_of", "dataset_type")} for s in sources]
    answer, usage = await ai.generate(question=payload.question, language=payload.language, history=history, sources=grounding)
    citations = [{k: v for k, v in source.items() if k != "content"} for source in sources]
    turn = BusinessChatTurn(session_id=session.id, sequence=sequence, question=payload.question, answer=answer, language=payload.language, sources=citations, token_usage=usage, model=settings.gemini_chat_model)
    db.add(turn)
    session.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(turn)
    return ChatTurnData.model_validate(turn)
