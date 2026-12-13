"""v9 PostgreSQL operational data, staff review and controlled Bolna actions.

Admin / dashboard routes intentionally respond ONLY on loopback in local
DEVELOPMENT. There is no custom Swagger bearer token, per the prototype choice.
Never expose these endpoints or `/docs` publicly.
"""

from __future__ import annotations
import hmac
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.voice_agent.voice_agent_bolna import BolnaClient, BolnaProviderError
from apps.voice_agent.voice_agent_data_services import sync_execution, DealerNotFound
from apps.voice_agent.voice_agent_booking_actions import (
    add_slot,
    search_slots,
    reserve_demo,
    approve_booking,
    no_verified_slot_response,
)
from apps.voice_agent.voice_agent_models import (
    VoiceDealer,
    VoiceCall,
    VoiceBookingRequest,
    VoiceAppointment,
    VoiceSlot,
    VoiceCustomer,
    VoiceVehicle,
    VoiceCallMessage,
)
from apps.voice_agent.voice_agent_schemas import (
    DealerSetupRequest,
    DealerSlotRequest,
    DealerSlotsSearch,
    DealerBookSlot,
    DealerApproveBooking,
)

router = APIRouter(prefix="/voice-agent/data", tags=["Voice Agent Data & Bookings"])
tool_router = APIRouter(
    prefix="/voice-agent/actions", tags=["Voice Agent Booking Tools"]
)


def local_only(request: Request) -> None:
    """Local testing boundary; NOT production authentication or a proxy solution."""
    if (
        settings.environment not in {"development", "dev"}
        or not request.client
        or request.client.host not in {"127.0.0.1", "::1", "testclient"}
    ):
        raise HTTPException(
            403, "Demo data/admin routes require local development access"
        )


async def _do_sync(execution_id: UUID, db: AsyncSession):
    try:
        execution = await BolnaClient().get_execution(execution_id)
        return await sync_execution(db, execution)
    except BolnaProviderError as exc:
        await db.rollback()
        raise HTTPException(
            502, "Bolna execution fetch failed; retry after checking provider status"
        ) from exc
    except (DealerNotFound, ValueError) as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            500,
            "PostgreSQL write failed. Check rag_core.call_message migration, model imports and dealer mapping in server logs.",
        ) from exc


@router.post(
    "/dealer",
    summary="Create/update one local demo dealer",
    dependencies=[Depends(local_only)],
)
async def seed_dealer(payload: DealerSetupRequest, db: AsyncSession = Depends(get_db)):
    if not settings.bolna_agent_id:
        raise HTTPException(409, "BOLNA_AGENT_ID required")
    dealer = await db.get(VoiceDealer, settings.voice_default_dealer_id)
    if not dealer:
        dealer = VoiceDealer(
            dealer_id=settings.voice_default_dealer_id,
            agent_id=settings.bolna_agent_id,
            name=payload.dealer_name.strip(),
        )
        db.add(dealer)
    else:
        dealer.name = payload.dealer_name.strip()
        dealer.agent_id = settings.bolna_agent_id
    dealer.caller_number = payload.caller_number
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Agent already mapped to another dealer") from exc
    return {
        "dealer_id": dealer.dealer_id,
        "agent_id": dealer.agent_id,
        "status": "ready",
    }


@router.post(
    "/calls/{execution_id}/sync",
    summary="Fetch Bolna transcript/extractions and save to PostgreSQL",
    dependencies=[Depends(local_only)],
)
async def sync_call(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    return await _do_sync(execution_id, db)


@router.get(
    "/calls/{execution_id}/storage-status",
    dependencies=[Depends(local_only)],
    summary="Read-only PostgreSQL transcript/message storage status",
)
async def call_storage_status(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    key = str(execution_id)
    call = await db.get(VoiceCall, key)
    if not call:
        return {
            "execution_id": key,
            "call_in_postgres": False,
            "messages_in_postgres": 0,
            "next_action": "POST /voice-agent/data/calls/{execution_id}/sync (replace execution_id)",
        }
    count = (
        await db.scalar(
            select(func.count(VoiceCallMessage.message_id)).where(
                VoiceCallMessage.execution_id == key
            )
        )
        or 0
    )
    return {
        "execution_id": key,
        "call_in_postgres": True,
        "call_status": call.status,
        "transcript_characters": len(call.transcript or ""),
        "messages_in_postgres": count,
        "next_action": (
            "Already imported"
            if count
            else "Re-run POST /voice-agent/data/calls/{execution_id}/sync and inspect its storage_warning"
        ),
    }


@router.post(
    "/calls/{execution_id}/sync-and-check",
    dependencies=[Depends(local_only)],
    summary="Fetch Bolna, persist its transcript, then verify PostgreSQL message rows",
)
async def sync_and_check(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    result = await _do_sync(execution_id, db)
    actual_count = (
        await db.scalar(
            select(func.count(VoiceCallMessage.message_id)).where(
                VoiceCallMessage.execution_id == str(execution_id)
            )
        )
        or 0
    )
    call = await db.get(VoiceCall, str(execution_id))
    return {
        **result,
        "verified_db_message_count": actual_count,
        "verified_db_transcript_characters": len(call.transcript or "") if call else 0,
        "saved_correctly": bool(
            call and actual_count == result["message_count"] and actual_count > 0
        ),
        "next_action": (
            "GET /voice-agent/data/calls/{execution_id}/messages"
            if actual_count
            else "Check storage_warning, Bolna status and raw transcript; no messages parsed"
        ),
    }


@router.get(
    "/calls",
    summary="Dealer dashboard call history (local only)",
    dependencies=[Depends(local_only)],
)
async def list_calls(db: AsyncSession = Depends(get_db)):
    calls = (
        await db.scalars(
            select(VoiceCall)
            .where(VoiceCall.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceCall.updated_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "execution_id": c.execution_id,
            "status": c.status,
            "direction": c.call_direction,
            "duration_seconds": c.duration_seconds,
            "review_required": c.review_required,
            "has_transcript": bool(c.transcript),
            "customer_id": c.customer_id,
        }
        for c in calls
    ]


@router.get(
    "/calls/{execution_id}",
    summary="Review transcript for one call (local only)",
    dependencies=[Depends(local_only)],
)
async def call_details(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    call = await db.get(VoiceCall, str(execution_id))
    if not call or call.dealer_id != settings.voice_default_dealer_id:
        raise HTTPException(404, "Call not found")
    return {
        "execution_id": call.execution_id,
        "status": call.status,
        "transcript": call.transcript,
        "summary": call.summary,
        "extracted_fields": call.extracted_fields,
        "tool_calls": call.tool_call_logs,
        "review_required": call.review_required,
    }


@router.get(
    "/calls/{execution_id}/messages",
    summary="Show each customer/AI turn stored in rag_core.call_message",
    dependencies=[Depends(local_only)],
)
async def call_messages(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    call = await db.get(VoiceCall, str(execution_id))
    if call is None or call.dealer_id != settings.voice_default_dealer_id:
        raise HTTPException(
            404, "Call not synced; POST /voice-agent/data/calls/{id}/sync first"
        )
    rows = (
        await db.scalars(
            select(VoiceCallMessage)
            .where(VoiceCallMessage.execution_id == str(execution_id))
            .order_by(VoiceCallMessage.sequence_no)
        )
    ).all()
    return {
        "execution_id": str(execution_id),
        "messages_count": len(rows),
        "messages": [
            {
                "sequence_no": x.sequence_no,
                "speaker": x.speaker,
                "message_text": x.message_text,
                "domain_route": x.domain_route,
                "review_flag": x.review_flag,
            }
            for x in rows
        ],
        "note": "Post-call transcript data; scope flags are review hints, not proof of live blocking.",
    }


@router.get(
    "/slots",
    summary="List actual operator-entered PostgreSQL slots",
    dependencies=[Depends(local_only)],
)
async def list_verified_demo_slots(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.scalars(
            select(VoiceSlot)
            .where(VoiceSlot.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceSlot.service_date, VoiceSlot.start_time)
            .limit(200)
        )
    ).all()
    return [
        {
            "slot_id": s.slot_id,
            "service_date": s.service_date.isoformat(),
            "start_time": s.start_time.isoformat(timespec="minutes"),
            "service_type": s.service_type,
            "is_reserved": s.is_reserved,
        }
        for s in rows
    ]


@router.get(
    "/calls/{execution_id}/booking-evidence",
    summary="Compare spoken booking request with actual PostgreSQL appointment",
    dependencies=[Depends(local_only)],
)
async def booking_evidence(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    call = await db.get(VoiceCall, str(execution_id))
    if call is None or call.dealer_id != settings.voice_default_dealer_id:
        raise HTTPException(404, "Call not synced")
    request = await db.scalar(
        select(VoiceBookingRequest).where(
            VoiceBookingRequest.execution_id == str(execution_id),
            VoiceBookingRequest.dealer_id == call.dealer_id,
        )
    )
    appointments = (
        await db.scalars(
            select(VoiceAppointment).where(
                VoiceAppointment.execution_id == str(execution_id),
                VoiceAppointment.dealer_id == call.dealer_id,
            )
        )
    ).all()
    return {
        "execution_id": str(execution_id),
        "booking_request": (
            None
            if request is None
            else {
                "request_id": request.request_id,
                "status": request.status,
                "preferred_date": request.preferred_date,
                "preferred_time": request.preferred_time,
                "vehicle_registration": request.vehicle_registration,
            }
        ),
        "appointments": [
            {
                "appointment_id": a.appointment_id,
                "slot_id": a.slot_id,
                "status": a.status,
            }
            for a in appointments
        ],
        "booking_confirmed": any(a.status == "dealer_confirmed" for a in appointments),
        "note": "Spoken booking statements are not proof. Only a verified appointment is confirmed.",
    }


@router.get(
    "/customers",
    summary="Local dealer customer list (no public access)",
    dependencies=[Depends(local_only)],
)
async def customers(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.scalars(
            select(VoiceCustomer)
            .where(VoiceCustomer.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceCustomer.customer_id.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "customer_id": c.customer_id,
            "customer_name": c.customer_name,
            "phone_last4": c.mobile_number[-4:],
        }
        for c in rows
    ]


@router.get(
    "/vehicles",
    summary="Local dealer vehicle records pending verification",
    dependencies=[Depends(local_only)],
)
async def vehicles(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.scalars(
            select(VoiceVehicle)
            .where(VoiceVehicle.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceVehicle.vehicle_id.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "vehicle_id": v.vehicle_id,
            "registration": v.registration,
            "model": v.model,
            "customer_id": v.customer_id,
            "is_verified": v.is_verified,
        }
        for v in rows
    ]


@router.post(
    "/calls/{execution_id}/mark-reviewed",
    summary="Staff: mark call data reviewed",
    dependencies=[Depends(local_only)],
)
async def mark_reviewed(execution_id: UUID, db: AsyncSession = Depends(get_db)):
    call = await db.get(VoiceCall, str(execution_id))
    if not call or call.dealer_id != settings.voice_default_dealer_id:
        raise HTTPException(404, "Call not found")
    call.review_required = False
    await db.commit()
    return {
        "execution_id": str(execution_id),
        "review_required": False,
        "note": "Reviewing a call does NOT confirm any appointment.",
    }


@router.get(
    "/booking-requests",
    summary="Unverified requests found in conversations",
    dependencies=[Depends(local_only)],
)
async def booking_requests(db: AsyncSession = Depends(get_db)):
    requests = (
        await db.scalars(
            select(VoiceBookingRequest)
            .where(VoiceBookingRequest.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceBookingRequest.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "request_id": r.request_id,
            "execution_id": r.execution_id,
            "status": r.status,
            "registration": r.vehicle_registration,
            "model": r.vehicle_model,
            "preferred_date": r.preferred_date,
            "preferred_time": r.preferred_time,
        }
        for r in requests
    ]


@router.post(
    "/slots",
    summary="Add an operator-verified test slot",
    dependencies=[Depends(local_only)],
)
async def staff_add_slot(
    payload: DealerSlotRequest, db: AsyncSession = Depends(get_db)
):
    try:
        return await add_slot(
            db, payload.service_date, payload.start_time, payload.service_type
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@tool_router.post(
    "/slots/search", summary="Bolna tool: read available PostgreSQL demo slots"
)
async def agent_search_slots(
    payload: DealerSlotsSearch, db: AsyncSession = Depends(get_db)
):
    if not settings.voice_data_booking_tools_enabled:
        return no_verified_slot_response(reason="calendar_not_connected")
    try:
        return await search_slots(db, payload.service_date, payload.service_type)
    except ValueError as exc:
        return {"status": "unavailable", "message": str(exc)}


@tool_router.post(
    "/slots/reserve", summary="Bolna tool: reserve test slot only after caller confirms"
)
async def agent_reserve_slot(
    payload: DealerBookSlot, db: AsyncSession = Depends(get_db)
):
    if not settings.voice_data_booking_tools_enabled:
        return {"status": "unavailable", "message": "Booking tools disabled"}
    return await reserve_demo(db, **payload.model_dump())


@router.get(
    "/appointments",
    summary="List test/confirmed reservations for dashboard",
    dependencies=[Depends(local_only)],
)
async def appointments(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.scalars(
            select(VoiceAppointment)
            .where(VoiceAppointment.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceAppointment.created_at.desc())
            .limit(100)
        )
    ).all()
    output = []
    for a in rows:
        slot = await db.get(VoiceSlot, a.slot_id)
        customer = await db.get(VoiceCustomer, a.customer_id)
        vehicle = await db.get(VoiceVehicle, a.vehicle_id) if a.vehicle_id else None
        output.append(
            {
                "appointment_id": a.appointment_id,
                "status": a.status,
                "customer_name": customer.customer_name if customer else None,
                "registration": vehicle.registration if vehicle else None,
                "vehicle_model": vehicle.model if vehicle else None,
                "phone_last4": customer.mobile_number[-4:] if customer else None,
                "date": slot.service_date.isoformat() if slot else None,
                "time": slot.start_time.isoformat(timespec="minutes") if slot else None,
                "service_type": slot.service_type if slot else None,
            }
        )
    return output


@router.post(
    "/appointments/{appointment_id}/approve",
    summary="Staff: verify actual workshop slot before customer confirmation",
    dependencies=[Depends(local_only)],
)
async def staff_approve(
    appointment_id: int,
    payload: DealerApproveBooking,
    db: AsyncSession = Depends(get_db),
):
    if not payload.dealer_verified_actual_slot:
        raise HTTPException(
            409, "Staff must check the real dealership calendar before confirming"
        )
    try:
        return await approve_booking(db, appointment_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post(
    "/webhooks/bolna/{webhook_token}",
    summary="Provider webhook: fetch authoritative call result (requires secret path)",
)
async def provider_webhook(
    webhook_token: str, request: Request, db: AsyncSession = Depends(get_db)
):
    # Distinct from Swagger auth; do NOT set a short/placeholder secret.
    configured = settings.voice_postcall_webhook_secret_value
    if (
        not configured
        or len(configured) < 32
        or not hmac.compare_digest(webhook_token, configured)
    ):
        raise HTTPException(404, "Not found")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, "Expected JSON object")
    nested = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    wrapped = (
        payload.get("execution") if isinstance(payload.get("execution"), dict) else {}
    )
    candidate = (
        payload.get("execution_id")
        or payload.get("id")
        or nested.get("execution_id")
        or nested.get("id")
        or wrapped.get("execution_id")
        or wrapped.get("id")
    )
    try:
        execution_id = UUID(str(candidate))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "Invalid execution ID") from exc
    # Caller-supplied webhook contents are NEVER accepted as booking details.
    # Fetch the execution directly from Bolna using our private API key.
    result = await _do_sync(execution_id, db)
    return {
        "received": True,
        "execution_id": result["execution_id"],
        "transcript_saved": result["transcript_saved"],
    }


@router.get(
    "/handoff/booking-requests",
    dependencies=[Depends(local_only)],
    summary="Read pending/unconfirmed service enquiries with full contacts for internal systems",
)
async def handoff_booking_requests(db: AsyncSession = Depends(get_db), limit: int = 50):
    """Internal CRM export only. This does NOT send WhatsApp messages."""
    if not 1 <= limit <= 250:
        raise HTTPException(422, "limit must be 1..250")
    requests = (
        await db.scalars(
            select(VoiceBookingRequest)
            .where(VoiceBookingRequest.dealer_id == settings.voice_default_dealer_id)
            .order_by(VoiceBookingRequest.created_at.desc())
            .limit(limit)
        )
    ).all()
    results = []
    for r in requests:
        customer = await db.get(VoiceCustomer, r.customer_id) if r.customer_id else None
        call = await db.get(VoiceCall, r.execution_id)
        # Call number is a fallback only when customer isn't linked. Do NOT
        # derive a customer phone from a dealership's outbound caller ID.
        observed = None
        if call:
            observed = (
                call.recipient_number
                if call.call_direction == "outbound"
                else call.caller_number if call.call_direction == "inbound" else None
            )
        phone = customer.mobile_number if customer else observed
        confirmed_appointment = await db.scalar(
            select(VoiceAppointment.appointment_id)
            .where(
                VoiceAppointment.dealer_id == r.dealer_id,
                VoiceAppointment.execution_id == r.execution_id,
                VoiceAppointment.status == "dealer_confirmed",
            )
            .limit(1)
        )
        results.append(
            {
                "request_id": r.request_id,
                "execution_id": r.execution_id,
                "dealer_id": r.dealer_id,
                "customer_id": r.customer_id,
                "customer_name": customer.customer_name if customer else None,
                "customer_phone": phone,
                "contact_available": bool(phone),
                "vehicle_registration": r.vehicle_registration,
                "vehicle_model": r.vehicle_model,
                "preferred_date": r.preferred_date,
                "preferred_time": r.preferred_time,
                "service_type": (
                    (call.extracted_fields or {}).get("service_type")
                    if call and isinstance(call.extracted_fields, dict)
                    else None
                ),
                "status": r.status,
                "confirmed_appointment": confirmed_appointment is not None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {
        "count": len(results),
        "items": results,
        "note": "Service enquiries are NOT booked appointments. Verify customer contact, service availability and messaging consent separately.",
    }


@router.get(
    "/handoff/appointments",
    dependencies=[Depends(local_only)],
    summary="Read staff-confirmed appointments for another internal module",
)
async def handoff_appointments(
    db: AsyncSession = Depends(get_db), confirmed_only: bool = True, limit: int = 50
):
    """Internal read-only data contract for WhatsApp/CRM; no sending, no outbox."""
    if not 1 <= limit <= 250:
        raise HTTPException(422, "limit must be 1..250")
    query = select(VoiceAppointment).where(
        VoiceAppointment.dealer_id == settings.voice_default_dealer_id
    )
    if confirmed_only:
        query = query.where(VoiceAppointment.status == "dealer_confirmed")
    appointments = (
        await db.scalars(
            query.order_by(VoiceAppointment.created_at.desc()).limit(limit)
        )
    ).all()
    results = []
    for a in appointments:
        customer = await db.get(VoiceCustomer, a.customer_id)
        slot = await db.get(VoiceSlot, a.slot_id)
        vehicle = await db.get(VoiceVehicle, a.vehicle_id) if a.vehicle_id else None
        results.append(
            {
                "appointment_id": a.appointment_id,
                "dealer_id": a.dealer_id,
                "execution_id": a.execution_id,
                "customer_id": a.customer_id,
                "customer_name": customer.customer_name if customer else None,
                "customer_phone": customer.mobile_number if customer else None,
                "vehicle_id": a.vehicle_id,
                "vehicle_model": vehicle.model if vehicle else None,
                "vehicle_registration": vehicle.registration if vehicle else None,
                "service_date": slot.service_date.isoformat() if slot else None,
                "start_time": (
                    slot.start_time.isoformat(timespec="minutes") if slot else None
                ),
                "service_type": slot.service_type if slot else None,
                "timezone": "Asia/Kolkata",
                "status": a.status,
                "confirmation_verified": a.status == "dealer_confirmed",
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
        )
    return {
        "count": len(results),
        "items": results,
        "note": "Default only returns dealer_confirmed rows. Sending/consent is managed by your separate messaging module.",
    }


@router.get(
    "/storage/overview",
    dependencies=[Depends(local_only)],
    summary="Show whether calls, transcript messages and bookings exist in PostgreSQL",
)
async def storage_overview(db: AsyncSession = Depends(get_db)):
    dealer_id = settings.voice_default_dealer_id
    calls = select(VoiceCall.execution_id).where(VoiceCall.dealer_id == dealer_id)
    calls_count = (
        await db.scalar(
            select(func.count())
            .select_from(VoiceCall)
            .where(VoiceCall.dealer_id == dealer_id)
        )
        or 0
    )
    message_count = (
        await db.scalar(
            select(func.count())
            .select_from(VoiceCallMessage)
            .where(VoiceCallMessage.execution_id.in_(calls))
        )
        or 0
    )
    pending_count = (
        await db.scalar(
            select(func.count())
            .select_from(VoiceBookingRequest)
            .where(VoiceBookingRequest.dealer_id == dealer_id)
        )
        or 0
    )
    slot_count = (
        await db.scalar(
            select(func.count())
            .select_from(VoiceSlot)
            .where(VoiceSlot.dealer_id == dealer_id)
        )
        or 0
    )
    confirmed_count = (
        await db.scalar(
            select(func.count())
            .select_from(VoiceAppointment)
            .where(
                VoiceAppointment.dealer_id == dealer_id,
                VoiceAppointment.status == "dealer_confirmed",
            )
        )
        or 0
    )
    last = await db.scalar(
        select(VoiceCall)
        .where(VoiceCall.dealer_id == dealer_id)
        .order_by(VoiceCall.updated_at.desc())
        .limit(1)
    )
    configured_webhook = settings.voice_postcall_webhook_secret_value or ""
    return {
        "dealer_id": dealer_id,
        "calls": calls_count,
        "call_messages": message_count,
        "booking_requests": pending_count,
        "entered_slots": slot_count,
        "confirmed_appointments": confirmed_count,
        "latest_execution_id": last.execution_id if last else None,
        "postcall_webhook_secret_configured": len(configured_webhook) >= 32,
        "provider_webhook_registered": "unknown; verify the agent's webhook URL in Bolna dashboard",
        "note": "Bolna call history is external. This only counts records already synced into the current PostgreSQL database.",
    }


class BackfillCallsRequest(BaseModel):
    execution_ids: list[UUID] = Field(min_length=1, max_length=20)


@router.post(
    "/calls/backfill",
    dependencies=[Depends(local_only)],
    summary="Import up to 20 existing Bolna executions into PostgreSQL (idempotent)",
)
async def backfill_previous_calls(
    payload: BackfillCallsRequest, db: AsyncSession = Depends(get_db)
):
    """Useful for call history BEFORE webhook was configured; no calls placed."""
    results = []
    for execution_id in dict.fromkeys(payload.execution_ids):
        try:
            saved = await _do_sync(execution_id, db)
            results.append(
                {
                    "execution_id": str(execution_id),
                    "status": "saved",
                    "messages_imported": saved["message_count"],
                    "booking_request_for_review": saved["booking_request_for_review"],
                    "storage_warning": saved["storage_warning"],
                }
            )
        except HTTPException as exc:
            results.append(
                {
                    "execution_id": str(execution_id),
                    "status": "error",
                    "http_status": exc.status_code,
                    "message": str(exc.detail),
                }
            )
    return {
        "requested": len(results),
        "saved": sum(x["status"] == "saved" for x in results),
        "results": results,
        "note": "Backfill fetches provider call records, does not make calls or invent bookings. Inbound and outbound executions are supported.",
    }
