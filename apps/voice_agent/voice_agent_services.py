"""Voice orchestration of control-side operations; Bolna owns realtime speech."""

import logging

from fastapi import HTTPException

from apps.settings.config import settings
from apps.voice_agent.voice_agent_bolna import BolnaClient, BolnaProviderError
from apps.voice_agent.voice_agent_schemas import OutboundCallRequest, CallResult
from apps.voice_agent.voice_agent_store import (
    DuplicateRequestError,
    reserve_outbound,
    update_outbound,
)

logger = logging.getLogger("voice_agent.services")


async def place_test_call(
    request: OutboundCallRequest, *, customer_context: dict[str, str] | None = None
) -> CallResult:
    if not settings.voice_outbound_enabled:
        raise HTTPException(
            403,
            "Outbound calling disabled: set VOICE_OUTBOUND_ENABLED=true in .env_dev and restart FastAPI",
        )
    if not request.consent_confirmed:
        raise HTTPException(422, "Confirmed consent is required")
    if request.recipient_phone_number not in settings.permitted_test_numbers:
        raise HTTPException(
            403,
            "Number not allowlisted: set VOICE_ALLOWED_TEST_NUMBERS=+91YOUR_OWN_NUMBER in .env_dev and restart FastAPI",
        )
    if not settings.bolna_api_key_value or not settings.bolna_agent_id:
        raise HTTPException(503, "Bolna credentials/agent ID not configured")
    request_id = str(request.request_id)
    # Keep the original v10 request fingerprint byte-for-byte compatible when
    # no CRM context is provided, so previously queued requests stay idempotent.
    request_fingerprint_body = request.model_dump(mode="json")
    if customer_context:
        request_fingerprint_body["customer_context"] = customer_context
    try:
        reservation = await reserve_outbound(request_id, request_fingerprint_body)
    except DuplicateRequestError as exc:
        raise HTTPException(409, str(exc)) from exc
    if reservation["repeated_request"]:
        return CallResult(request_id=request_id, **reservation)
    try:
        data = await BolnaClient().start_call(
            request, customer_context=customer_context
        )
        execution_id = str(data["execution_id"])
        status = str(data.get("status", "queued"))
        await update_outbound(request_id, status, execution_id)
        return CallResult(
            request_id=request_id, status=status, execution_id=execution_id
        )
    except BolnaProviderError as exc:
        # A request may have reached the provider before a timeout: no automatic retry.
        await update_outbound(request_id, "unknown")
        logger.warning(
            "Bolna outbound result unknown/rejected request_id=%s", request_id
        )
        raise HTTPException(502, str(exc)) from exc
    except Exception:
        await update_outbound(request_id, "unknown")
        logger.exception("Unexpected outbound error request_id=%s", request_id)
        raise HTTPException(
            502,
            "Unexpected outbound failure; inspect provider dashboard before retrying",
        )
