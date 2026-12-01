"""Local development routes for Bolna voice-agent and RAG integration.

No custom bearer auth. NEVER expose the entire application publicly.
"""
import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.voice_agent.voice_agent_bolna import BolnaClient, BolnaProviderError
from apps.voice_agent.voice_agent_rag import ready_rag, answer_question
from apps.voice_agent.voice_agent_schemas import (
    OutboundCallRequest, CallResult, RagQuestion, RagToolResponse, CallbackRequest,
)
from apps.voice_agent.voice_agent_services import place_test_call
from apps.voice_agent.voice_agent_store import record_callback, record_webhook

logger = logging.getLogger("voice_agent.routes")
router = APIRouter(prefix="/voice-agent", tags=["Voice Agent"])


@router.get("/health", summary="Voice API liveness (no auth)")
async def voice_health():
    # Health does not disclose whether credentials, private phone numbers, or customer data exist.
    return {"status": "ok", "service": "voice-agent", "note": "This does not confirm Bolna/Vobiz or RAG readiness"}


@router.get("/diagnostics", summary="Read-only local readiness checks")
async def voice_diagnostics(request: Request):
    rag = getattr(request.app.state, "rag_service", None)
    return {
        "rag_ready": bool(rag and rag.is_ready),
        "rag_cache_safe": not settings.rag_cache_enabled,
        "rag_module": settings.voice_rag_module_name,
        "bolna_key_configured": bool(settings.bolna_api_key_value),
        "bolna_agent_configured": bool(settings.bolna_agent_id and not settings.bolna_agent_id.startswith("REPLACE_")),
        "outbound_enabled": settings.voice_outbound_enabled,
        "allowed_test_number_count": len(settings.permitted_test_numbers),
        "callback_requests_enabled": settings.voice_callback_requests_enabled,
        "prototype_booking_enabled": settings.voice_prototype_booking_enabled,
        "note": "Vobiz and inbound telephone number provisioning are configured outside this backend.",
    }


@router.get("/provider/account", summary="Verify Bolna API authentication read-only")
async def bolna_account():
    try:
        return await BolnaClient().get_account_status()
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/tools/rag-answer", response_model=RagToolResponse)
async def rag_answer_tool(payload: RagQuestion, request: Request, db: AsyncSession = Depends(get_db)):
    service = ready_rag(request)
    try:
        result = await answer_question(service, db, payload.question)
        return RagToolResponse(status="answered", answer=result.answer, grounded=bool(result.retrieved_chunk_count),
                               retrieved_chunk_count=result.retrieved_chunk_count)
    except Exception:
        logger.exception("RAG tool failed")
        return RagToolResponse(status="unavailable", answer="I cannot verify that information right now. Please contact our dealership team.", grounded=False)


@router.post("/rag/preview", response_model=RagToolResponse)
async def rag_preview(payload: RagQuestion, request: Request, db: AsyncSession = Depends(get_db)):
    service = ready_rag(request)
    result = await answer_question(service, db, payload.question)
    return RagToolResponse(status="answered", answer=result.answer, grounded=bool(result.retrieved_chunk_count),
                           retrieved_chunk_count=result.retrieved_chunk_count)


@router.post("/calls/outbound", response_model=CallResult)
async def outbound_test_call(payload: OutboundCallRequest):
    return await place_test_call(payload)


@router.get("/calls/{execution_id}")
async def execution_status(execution_id: UUID):
    try:
        return await BolnaClient().get_execution(execution_id)
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/tools/callback-request")
async def callback_request(payload: CallbackRequest):
    """Records a service CALLBACK request, NEVER confirms a workshop appointment."""
    if not settings.voice_callback_requests_enabled:
        return {"status": "unavailable", "message": "Our service team must arrange this manually. No booking was made."}
    if not payload.confirmed_by_caller:
        return {"status": "not_confirmed", "message": "Ask the caller to confirm before storing their callback request."}
    key, fresh = await record_callback(
        payload.call_sid, payload.customer_phone, payload.customer_name,
        payload.service_type, payload.preferred_date,
    )
    return {"status": "callback_requested", "request_id": key, "new_request": fresh,
            "message": "Callback request recorded. This is not a confirmed service appointment."}


@router.post("/webhooks/bolna")
async def bolna_webhook(request: Request):
    """Development-only webhook status sink. Unauthenticated: NEVER expose publicly.

    Incoming events are not trusted for making bookings or customer actions.
    """
    raw = await request.body()
    if len(raw) > 200_000:
        raise HTTPException(413, "Payload too large")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Expected object")
    execution_id = str(payload.get("execution_id") or payload.get("id") or "")
    status = str(payload.get("status") or "")
    if not execution_id or not status or len(execution_id) > 128 or len(status) > 64:
        raise HTTPException(422, "Missing execution ID or status")
    fresh = await record_webhook(execution_id, status)
    return {"accepted": True, "new_status": fresh}
