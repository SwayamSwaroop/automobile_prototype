"""Optional HTTP endpoints for testing a local appointment calendar."""

from fastapi import APIRouter, HTTPException

from apps.voice_agent.voice_agent_booking import (
    create_slot,
    list_bookings,
    list_slots,
    reserve_slot,
)
from apps.voice_agent.voice_agent_schemas import (
    PrototypeBookingRequest,
    PrototypeSlotCreate,
    PrototypeSlotQuery,
)

router = APIRouter(
    prefix="/voice-agent/prototype", tags=["Voice Agent Prototype Booking"]
)


@router.post("/slots", summary="Add a verified test slot")
async def add_slot(payload: PrototypeSlotCreate):
    try:
        return await create_slot(
            payload.service_date, payload.start_time, payload.service_type
        )
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(403, detail=str(exc)) from exc


@router.post("/slots/search", summary="Search test slots")
async def search_slots(payload: PrototypeSlotQuery):
    try:
        return await list_slots(payload.service_date, payload.service_type)
    except RuntimeError as exc:
        raise HTTPException(403, detail=str(exc)) from exc


@router.post("/book", summary="Confirm a prototype reservation")
async def book_slot(payload: PrototypeBookingRequest):
    if not payload.confirmed_by_caller:
        return {
            "status": "not_confirmed",
            "message": "Ask caller to confirm before booking",
        }
    try:
        return await reserve_slot(
            payload.call_sid,
            payload.slot_id,
            payload.customer_phone,
            payload.customer_name,
        )
    except RuntimeError as exc:
        raise HTTPException(403, detail=str(exc)) from exc


@router.get("/bookings", summary="View prototype reservations")
async def prototype_bookings():
    try:
        return await list_bookings()
    except RuntimeError as exc:
        raise HTTPException(403, detail=str(exc)) from exc
