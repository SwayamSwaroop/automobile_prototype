"""Persist authoritative Bolna execution data in PostgreSQL (one deal at a time).

Transcript/post-call extraction is evidence of the conversation, NOT evidence of
an operational booking. Caller identity and extracted fields need verification.
"""

from __future__ import annotations
from uuid import UUID
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from apps.voice_agent.voice_agent_models import (
    VoiceDealer,
    VoiceCall,
    VoiceCustomer,
    VoiceVehicle,
    VoiceBookingRequest,
    VoiceCallMessage,
)
from apps.voice_agent.voice_agent_call_messages import parse_turns, annotate_turns
from apps.voice_agent.voice_agent_data_helpers import (
    flatten_extractions,
    first_text,
    registration,
    validated_phone,
    is_booking_interest,
)

FINAL_STATUSES = {
    "completed",
    "failed",
    "busy",
    "no-answer",
    "cancelled",
    "canceled",
    "call-disconnected",
}


class DealerNotFound(ValueError):
    pass


async def require_dealer_for_agent(db: AsyncSession, agent_id: str) -> VoiceDealer:
    dealer = await db.scalar(
        select(VoiceDealer).where(
            VoiceDealer.agent_id == agent_id, VoiceDealer.is_active.is_(True)
        )
    )
    if not dealer:
        raise DealerNotFound(
            "No active dealer mapping for this Bolna agent. Run local dealer setup first."
        )
    return dealer


async def sync_execution(db: AsyncSession, execution: dict) -> dict:
    """Idempotent server-side read of Bolna's GET /executions/{id} response."""
    execution_id = str(execution.get("id") or execution.get("execution_id") or "")
    agent_id = str(execution.get("agent_id") or "")
    if not execution_id or not agent_id:
        raise ValueError("Bolna execution lacks id or agent_id")
    UUID(execution_id)  # reject malformed/untrusted webhook identifiers
    dealer = await require_dealer_for_agent(db, agent_id)
    telephony = execution.get("telephony_data") or {}
    if not isinstance(telephony, dict):
        telephony = {}
    direction = (
        telephony.get("call_type")
        if telephony.get("call_type") in {"outbound", "inbound"}
        else "unknown"
    )
    to_num = validated_phone(telephony.get("to_number") or execution.get("user_number"))
    from_num = validated_phone(
        telephony.get("from_number") or execution.get("agent_number")
    )
    customer_number = (
        to_num
        if direction == "outbound"
        else (
            from_num
            if direction == "inbound"
            else validated_phone(execution.get("user_number"))
        )
    )
    extraction_payload = (
        execution.get("extracted_data") or execution.get("custom_extractions") or {}
    )
    extracted = flatten_extractions(extraction_payload)
    contact_from_speech = validated_phone(
        first_text(extracted, "contact_number", "customer_phone", "phone_number")
    )
    # Do not replace the observed phone with a possibly misheard spoken phone.
    customer_name = first_text(extracted, "customer_name", "name")
    raw_transcript = execution.get("transcript")
    # Explicit fallback for documented integration wrappers; do not guess text
    # from call summaries or tool logs.
    if raw_transcript is None:
        raw_transcript = execution.get("conversation_transcript")
    transcript, parsed_turns = parse_turns(raw_transcript)
    messages, possible_scope_violations = annotate_turns(parsed_turns)
    summary = execution.get("summary")
    summary = summary[:10_000] if isinstance(summary, str) else None
    status = str(execution.get("status") or "unknown")[:40]
    existing = await db.get(VoiceCall, execution_id)
    customer = None
    if customer_number:
        customer = await db.scalar(
            select(VoiceCustomer).where(
                VoiceCustomer.dealer_id == dealer.dealer_id,
                VoiceCustomer.mobile_number == customer_number,
            )
        )
        if not customer:
            customer = VoiceCustomer(
                dealer_id=dealer.dealer_id, mobile_number=customer_number
            )
            db.add(customer)
            await db.flush()
        # Phone-call extraction is unverified; never overwrite staff-curated CRM data.
        if customer_name and not customer.customer_name:
            customer.customer_name = customer_name[:160]
    # Capture parsed registration as UNVERIFIED vehicle information for staff.
    # Never silently mark a plate verified solely because STT extracted it.
    extracted_plate = registration(
        first_text(
            extracted, "vehicle_registration", "vehicle_number", "registration_number"
        )
    )
    if extracted_plate and customer:
        vehicle = await db.scalar(
            select(VoiceVehicle).where(
                VoiceVehicle.dealer_id == dealer.dealer_id,
                VoiceVehicle.registration == extracted_plate,
            )
        )
        if not vehicle:
            vehicle = VoiceVehicle(
                dealer_id=dealer.dealer_id,
                customer_id=customer.customer_id,
                registration=extracted_plate,
                is_verified=False,
            )
            db.add(vehicle)
        if vehicle.customer_id is None:
            vehicle.customer_id = customer.customer_id
        if not vehicle.model:
            vehicle.model = first_text(extracted, "vehicle_model", "model")
    call = existing or VoiceCall(execution_id=execution_id, dealer_id=dealer.dealer_id)
    # Explicitly reject accidental re-assignment across dealers.
    if call.dealer_id != dealer.dealer_id:
        raise ValueError("Cross-dealer execution mismatch")
    call.customer_id = customer.customer_id if customer else None
    call.call_direction = direction
    call.caller_number = from_num
    call.recipient_number = to_num
    call.status = status
    call.transcript = transcript if transcript is not None else call.transcript
    call.summary = summary if summary is not None else call.summary
    call.extracted_fields = extracted if extracted else (call.extracted_fields or None)
    logs = execution.get("tool_call_logs")
    if isinstance(logs, list):
        call.tool_call_logs = logs[
            :100
        ]  # for diagnostic review; redact PII at UI boundary
    call.duration_seconds = max(0, int(execution.get("conversation_duration") or 0))
    call.total_cost = max(0, float(execution.get("total_cost") or 0))
    call.review_required = (
        True  # human checks name, registration and any claim of booking
    )
    if not existing:
        db.add(call)
    await db.flush()
    # A full post-call execution snapshot is authoritative. Replace per-turn
    # rows in the SAME transaction to keep repeated syncs idempotent.
    # A provider response without a transcript must NOT erase a past transcript.
    if transcript is not None and messages:
        await db.execute(
            delete(VoiceCallMessage).where(
                VoiceCallMessage.execution_id == execution_id
            )
        )
        db.add_all(
            [VoiceCallMessage(execution_id=execution_id, **row) for row in messages]
        )
    request = await db.scalar(
        select(VoiceBookingRequest).where(
            VoiceBookingRequest.dealer_id == dealer.dealer_id,
            VoiceBookingRequest.execution_id == execution_id,
        )
    )
    if is_booking_interest(
        extracted,
        transcript,
        user_turns=[t["message_text"] for t in parsed_turns if t["speaker"] == "user"],
    ):
        request = request or VoiceBookingRequest(
            dealer_id=dealer.dealer_id,
            execution_id=execution_id,
            customer_id=customer.customer_id if customer else None,
        )
        request.customer_id = customer.customer_id if customer else request.customer_id
        request.vehicle_registration = (
            registration(
                first_text(
                    extracted,
                    "vehicle_registration",
                    "vehicle_number",
                    "registration_number",
                )
            )
            or request.vehicle_registration
        )
        request.vehicle_model = (
            first_text(extracted, "vehicle_model", "model") or request.vehicle_model
        )
        request.preferred_date = (
            first_text(extracted, "preferred_service_date", "preferred_date")
            or request.preferred_date
        )
        request.preferred_time = (
            first_text(extracted, "preferred_time", "service_time")
            or request.preferred_time
        )
        if request.request_id is None:
            db.add(request)
    await db.commit()
    warning = None
    if not transcript:
        warning = (
            "Bolna returned no transcript. If the call just ended, "
            "wait for status completed and sync again; otherwise inspect the Bolna execution."
        )
    elif not messages:
        warning = (
            "A transcript was returned and saved to rag_core.call, but no "
            "speaker-labelled turns could be parsed. Check the provider transcript format."
        )
    return {
        "execution_id": execution_id,
        "dealer_id": dealer.dealer_id,
        "call_status": status,
        "transcript_saved": bool(call.transcript),
        "extracted_keys": sorted(extracted.keys()),
        "customer_saved": bool(customer),
        "observed_phone_verified_by_provider": False,
        "spoken_phone_differs_from_observed": bool(
            contact_from_speech and contact_from_speech != customer_number
        ),
        "booking_request_for_review": bool(request),
        "appointment_confirmed": False,
        "message_count": len(messages),
        "transcript_characters": len(transcript or ""),
        "transcript_format": type(raw_transcript).__name__,
        "storage_warning": warning,
        "possible_off_topic_replies": possible_scope_violations,
        "messages_imported": bool(transcript is not None and messages),
        "note": "No appointment is confirmed by post-call extraction. Use the booking tool and verify its result.",
    }
