"""v9 PostgreSQL operational data, staff review and controlled Bolna actions.

Admin / dashboard routes intentionally respond ONLY on loopback in local
DEVELOPMENT. There is no custom Swagger bearer token, per the prototype choice.
Never expose these endpoints or `/docs` publicly.
"""

from __future__ import annotations
import hmac
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    candidate = payload.get("execution_id") or payload.get("id")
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
