"""Local development routes for Bolna voice-agent and RAG integration.

No custom bearer auth. NEVER expose the entire application publicly.
"""

import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.voice_agent.voice_agent_bolna import BolnaClient, BolnaProviderError
from apps.voice_agent.voice_agent_conversation_timers import (
    fetch_current_agent,
    summarize_timers,
    apply_desired_timers,
)
from apps.shared.dev_only import local_only
from apps.voice_agent.voice_agent_diagnostics import summarize_execution
from apps.voice_agent.voice_agent_rag import ready_rag, answer_question
from apps.voice_agent.voice_agent_domain import evaluate
from apps.voice_agent.voice_agent_schemas import (
    OutboundCallRequest,
    CallResult,
    RagQuestion,
    RagToolResponse,
    CallbackRequest,
)
from apps.voice_agent.voice_agent_services import place_test_call
from apps.voice_agent.voice_agent_store import record_callback, record_webhook

logger = logging.getLogger("voice_agent.routes")
router = APIRouter(prefix="/voice-agent", tags=["Voice Agent"])


@router.get("/health", summary="Voice API liveness (no auth)")
async def voice_health():
    # Health does not disclose whether credentials, private phone numbers, or customer data exist.
    return {
        "status": "ok",
        "service": "voice-agent",
        "note": "This does not confirm Bolna/Vobiz or RAG readiness",
    }


@router.get("/diagnostics", summary="Read-only local readiness checks")
async def voice_diagnostics(request: Request):
    rag = getattr(request.app.state, "rag_service", None)
    return {
        "rag_ready": bool(rag and rag.is_ready),
        "rag_cache_safe": not settings.rag_cache_enabled,
        "rag_module": settings.voice_rag_module_name,
        "bolna_key_configured": bool(settings.bolna_api_key_value),
        "bolna_agent_configured": bool(
            settings.bolna_agent_id
            and not settings.bolna_agent_id.startswith("REPLACE_")
        ),
        "outbound_enabled": settings.voice_outbound_enabled,
        "allowed_test_number_count": len(settings.permitted_test_numbers),
        "callback_requests_enabled": settings.voice_callback_requests_enabled,
        "prototype_booking_enabled": settings.voice_prototype_booking_enabled,
        "note": "Vobiz and inbound telephone number provisioning are configured outside this backend.",
    }


@router.get(
    "/calls/preflight",
    summary="Local outbound call configuration checks (no provider dial)",
)
async def outbound_call_preflight():
    """No network call or charge; does not verify Vobiz activation or KYC."""
    enabled = settings.voice_outbound_enabled
    has_test_number = bool(settings.permitted_test_numbers)
    has_agent = bool(
        settings.bolna_agent_id and not settings.bolna_agent_id.startswith("REPLACE_")
    )
    has_api_key = bool(settings.bolna_api_key_value)
    return {
        "ready_to_request_call": bool(
            enabled and has_test_number and has_agent and has_api_key
        ),
        "outbound_enabled": enabled,
        "allowed_test_number_count": len(settings.permitted_test_numbers),
        "bolna_key_configured": has_api_key,
        "bolna_agent_id_configured": has_agent,
        "caller_id_configured": bool(settings.bolna_caller_id),
        "caller_id_note": "An empty BOLNA_CALLER_ID is allowed by this local API, but a valid outbound caller route/number must exist inside Bolna or Vobiz.",
        "vobiz_connection_verified": False,
        "provider_note": "Vobiz connection, KYC and number permissions must be checked in Bolna/Vobiz consoles; this endpoint does not check them.",
        "next_steps": [
            "Keep call access restricted to your own verified test number.",
            "Confirm Vobiz provider connected and outbound caller number in Bolna.",
            "Check GET /voice-agent/provider/account; then POST /voice-agent/calls/outbound.",
        ],
    }


@router.get("/provider/account", summary="Verify Bolna API authentication read-only")
async def bolna_account():
    try:
        return await BolnaClient().get_account_status()
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


async def _scoped_response(
    payload: RagQuestion, request: Request, db: AsyncSession
) -> RagToolResponse:
    decision = evaluate(payload.question)
    if not decision.requires_rag:
        return RagToolResponse(
            status=decision.route,
            route=decision.route,
            answer=decision.message or "Please clarify your dealership question.",
            grounded=False,
        )
    try:
        service = ready_rag(request)
        result = await answer_question(service, db, payload.question)
        from apps.rag.rag_constants import response_message

        no_data = response_message("no_data", result.language)
        if not result.retrieved_chunk_count or result.answer.strip() == no_data:
            return RagToolResponse(
                status="unavailable",
                route="knowledge",
                answer="I do not have verified dealership information for this question. I can request a staff follow-up.",
                grounded=False,
            )
        return RagToolResponse(
            status="answered",
            route="knowledge",
            answer=result.answer,
            grounded=True,
            retrieved_chunk_count=result.retrieved_chunk_count,
        )
    except Exception:
        logger.exception("Scoped dealership RAG lookup failed")
        return RagToolResponse(
            status="unavailable",
            route="knowledge",
            answer="I cannot verify that dealership information right now. Please ask the team for assistance.",
            grounded=False,
        )


@router.post(
    "/domain/preview", summary="Test automotive scope without spending Gemini tokens"
)
async def preview_domain(payload: RagQuestion):
    decision = evaluate(payload.question)
    return {
        "route": decision.route,
        "requires_rag": decision.requires_rag,
        "sample_answer": decision.message,
    }


@router.post(
    "/tools/rag-answer",
    response_model=RagToolResponse,
    summary="Bolna tool: domain gate + safe dealership knowledge retrieval",
)
async def rag_answer_tool(
    payload: RagQuestion, request: Request, db: AsyncSession = Depends(get_db)
):
    return await _scoped_response(payload, request, db)


@router.post("/rag/preview", response_model=RagToolResponse)
async def rag_preview(
    payload: RagQuestion, request: Request, db: AsyncSession = Depends(get_db)
):
    return await _scoped_response(payload, request, db)


@router.post(
    "/calls/outbound",
    response_model=CallResult,
    status_code=202,
    summary="Submit an outbound request; 202 does NOT mean the phone rang",
)
async def outbound_test_call(payload: OutboundCallRequest):
    return await place_test_call(payload)


@router.get(
    "/provider/agent", summary="Check saved Bolna agent exists (does not place a call)"
)
async def bolna_agent():
    try:
        return await BolnaClient().get_agent_summary()
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get(
    "/calls/{execution_id}/diagnose",
    summary="Diagnose why a submitted call did not ring (read-only)",
)
async def execution_diagnosis(execution_id: UUID):
    try:
        data = await BolnaClient().get_execution(execution_id)
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return summarize_execution(data, str(execution_id))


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
        return {
            "status": "unavailable",
            "message": "Our service team must arrange this manually. No booking was made.",
        }
    if not payload.confirmed_by_caller:
        return {
            "status": "not_confirmed",
            "message": "Ask the caller to confirm before storing their callback request.",
        }
    key, fresh = await record_callback(
        payload.call_sid,
        payload.customer_phone,
        payload.customer_name,
        payload.service_type,
        payload.preferred_date,
    )
    return {
        "status": "callback_requested",
        "request_id": key,
        "new_request": fresh,
        "message": "Callback request recorded. This is not a confirmed service appointment.",
    }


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


class _ConfirmTimerUpdate(BaseModel):
    confirm: bool = False


@router.get(
    "/provider/conversation-timers",
    dependencies=[Depends(local_only)],
    summary="Read live Bolna max call duration and silence timers",
)
async def provider_conversation_timers():
    """Only fetches agent config; does not place a call or change Bolna."""
    try:
        return summarize_timers(await fetch_current_agent())
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post(
    "/provider/conversation-timers/apply",
    dependencies=[Depends(local_only)],
    summary="Opt-in apply env timers to saved Bolna agent (explicit confirmation)",
)
async def update_provider_conversation_timers(payload: _ConfirmTimerUpdate):
    if not payload.confirm:
        raise HTTPException(
            409,
            "Set confirm=true after reviewing desired settings and backing up your Bolna agent",
        )
    if (
        settings.voice_silence_check_after_seconds
        >= settings.voice_silence_hangup_after_seconds
    ):
        raise HTTPException(422, "Silence check-in must precede silence hangup")
    if (
        settings.voice_silence_hangup_after_seconds
        >= settings.voice_max_call_duration_seconds
    ):
        raise HTTPException(
            422, "Silence timeout must be shorter than maximum call duration"
        )
    try:
        return await apply_desired_timers()
    except BolnaProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
