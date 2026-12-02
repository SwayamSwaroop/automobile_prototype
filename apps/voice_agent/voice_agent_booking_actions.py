"""Prototype transactional appointment workflow in PostgreSQL.

This calendar is manually populated, not a connected dealership DMS. Reservation
is a demo reservation until a human verifies it and approves the appointment.
"""

from __future__ import annotations
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from apps.voice_agent.voice_agent_models import (
    VoiceDealer,
    VoiceSlot,
    VoiceCustomer,
    VoiceVehicle,
    VoiceAppointment,
)
from apps.voice_agent.voice_agent_data_helpers import validated_phone, registration
from apps.settings.config import settings

IST = ZoneInfo("Asia/Kolkata")


def workshop_hours_context() -> dict:
    """Verified opening hours are NOT appointment slots; never assert availability."""
    result = {"hours_verified": False, "timezone": "Asia/Kolkata"}
    if not settings.voice_workshop_hours_verified:
        return result
    try:
        open_at = time.fromisoformat(settings.voice_workshop_open_time)
        close_at = time.fromisoformat(settings.voice_workshop_close_time)
        if open_at >= close_at:
            return result
    except (ValueError, TypeError):
        return result
    result.update(
        {
            "hours_verified": True,
            "workshop_open_time": open_at.isoformat(timespec="minutes"),
            "workshop_close_time": close_at.isoformat(timespec="minutes"),
        }
    )
    return result


def no_verified_slot_response(*, reason: str = "no_verified_slots") -> dict:
    hours = workshop_hours_context()
    message = (
        "No verified service slot is available in our current calendar. "
        "I can record your preferred date and time for staff to check; "
        "this does not confirm a booking."
    )
    if hours["hours_verified"]:
        message = (
            "Our workshop's verified operating hours are "
            f"{hours['workshop_open_time']} to {hours['workshop_close_time']} IST, "
            "but no actual appointment slot is confirmed. "
            "I can ask staff to check your preferred time."
        )
    return {
        "status": reason,
        "source": "demo_calendar",
        "availability_confirmed": False,
        "slots": [],
        "message": message,
        **hours,
    }


async def demo_dealer(db: AsyncSession) -> VoiceDealer:
    dealer = await db.get(VoiceDealer, settings.voice_default_dealer_id)
    if not dealer or not dealer.is_active:
        raise ValueError("No demo dealer configured; bootstrap it before booking")
    return dealer


def future_slot(service_date: date, start_time: time) -> bool:
    now = datetime.now(IST)
    return datetime.combine(service_date, start_time, IST) > now


async def add_slot(
    db: AsyncSession, service_date: date, start_time: time, service_type: str
) -> dict:
    dealer = await demo_dealer(db)
    if not future_slot(service_date, start_time):
        raise ValueError("Slot must be in the future (Asia/Kolkata)")
    slot = VoiceSlot(
        dealer_id=dealer.dealer_id,
        service_date=service_date,
        start_time=start_time,
        service_type=service_type.strip(),
    )
    db.add(slot)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ValueError("Slot already exists") from exc
    await db.refresh(slot)
    return {
        "slot_id": slot.slot_id,
        "date": service_date.isoformat(),
        "time": start_time.isoformat(timespec="minutes"),
        "timezone": "Asia/Kolkata",
        "service_type": slot.service_type,
        "source": "operator_entered_demo_calendar",
    }


async def search_slots(
    db: AsyncSession, service_date: date | None, service_type: str | None
) -> dict:
    dealer = await demo_dealer(db)
    today = datetime.now(IST).date()
    if service_date and service_date < today:
        return no_verified_slot_response(reason="date_in_past")
    statement = select(VoiceSlot).where(
        VoiceSlot.dealer_id == dealer.dealer_id,
        VoiceSlot.service_date >= today,
        VoiceSlot.is_reserved.is_(False),
    )
    # An exact requested date must never silently return later dates.
    if service_date:
        statement = statement.where(VoiceSlot.service_date == service_date)
    if service_type:
        statement = statement.where(VoiceSlot.service_type.ilike(service_type.strip()))
    rows = (
        await db.scalars(
            statement.order_by(VoiceSlot.service_date, VoiceSlot.start_time).limit(30)
        )
    ).all()
    rows = [r for r in rows if future_slot(r.service_date, r.start_time)]
    if not rows:
        return no_verified_slot_response()
    return {
        "status": "available",
        "source": "operator_entered_demo_calendar",
        "availability_confirmed": True,
        "slots": [
            {
                "slot_id": r.slot_id,
                "date": r.service_date.isoformat(),
                "time": r.start_time.isoformat(timespec="minutes"),
                "service_type": r.service_type,
                "timezone": "Asia/Kolkata",
            }
            for r in rows
        ],
        **workshop_hours_context(),
        "message": "Only these operator-entered test slots were returned; a staff check is still required for real workshop confirmation.",
    }


async def reserve_demo(
    db: AsyncSession,
    *,
    request_key: str,
    slot_id: int,
    customer_phone: str,
    customer_name: str,
    vehicle_registration: str,
    vehicle_model: str,
    confirmed_by_caller: bool,
    execution_id: str | None,
) -> dict:
    if not confirmed_by_caller:
        return {
            "status": "not_confirmed",
            "message": "Ask caller to confirm the exact slot.",
        }
    dealer = await demo_dealer(db)
    phone = validated_phone(customer_phone)
    plate = registration(vehicle_registration)
    if not phone or not plate or not customer_name.strip() or not vehicle_model.strip():
        return {
            "status": "details_incomplete",
            "message": "Confirm full phone, registration, name and model.",
        }
    existing = await db.scalar(
        select(VoiceAppointment).where(
            VoiceAppointment.dealer_id == dealer.dealer_id,
            VoiceAppointment.request_key == request_key,
        )
    )
    if existing:
        if existing.slot_id != slot_id:
            return {
                "status": "conflict",
                "message": "Request key already used for a different slot.",
            }
        return {
            "status": existing.status,
            "appointment_id": existing.appointment_id,
            "repeated_request": True,
        }
    # Row lock stops concurrent calls booking the same slot (PostgreSQL).
    slot = await db.scalar(
        select(VoiceSlot)
        .where(
            VoiceSlot.slot_id == slot_id,
            VoiceSlot.dealer_id == dealer.dealer_id,
        )
        .with_for_update()
    )
    if (
        not slot
        or slot.is_reserved
        or not future_slot(slot.service_date, slot.start_time)
    ):
        await db.rollback()
        return {"status": "unavailable", "message": "That slot is no longer available."}
    customer = await db.scalar(
        select(VoiceCustomer).where(
            VoiceCustomer.dealer_id == dealer.dealer_id,
            VoiceCustomer.mobile_number == phone,
        )
    )
    if not customer:
        customer = VoiceCustomer(dealer_id=dealer.dealer_id, mobile_number=phone)
        db.add(customer)
        await db.flush()
    customer.customer_name = customer_name.strip()[:160]
    vehicle = await db.scalar(
        select(VoiceVehicle).where(
            VoiceVehicle.dealer_id == dealer.dealer_id,
            VoiceVehicle.registration == plate,
        )
    )
    if not vehicle:
        vehicle = VoiceVehicle(dealer_id=dealer.dealer_id, registration=plate)
        db.add(vehicle)
        await db.flush()
    vehicle.customer_id = customer.customer_id
    vehicle.model = vehicle_model.strip()[:120]
    slot.is_reserved = True
    appointment = VoiceAppointment(
        dealer_id=dealer.dealer_id,
        customer_id=customer.customer_id,
        vehicle_id=vehicle.vehicle_id,
        slot_id=slot.slot_id,
        request_key=request_key,
        execution_id=execution_id,
        status="demo_reserved",
    )
    db.add(appointment)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return {
            "status": "unavailable",
            "message": "Slot was reserved by another request; search again.",
        }
    await db.refresh(appointment)
    return {
        "status": "demo_reserved",
        "appointment_id": appointment.appointment_id,
        "date": slot.service_date.isoformat(),
        "time": slot.start_time.isoformat(timespec="minutes"),
        "timezone": "Asia/Kolkata",
        "message": "Test slot reserved, NOT yet a confirmed dealership appointment.",
    }


async def approve_booking(db: AsyncSession, appointment_id: int) -> dict:
    """Staff confirms a test reservation only after checking actual workshop capacity.

    Delivery of any message belongs to the user's separate messaging subsystem.
    """
    dealer = await demo_dealer(db)
    appointment = await db.scalar(
        select(VoiceAppointment)
        .where(
            VoiceAppointment.appointment_id == appointment_id,
            VoiceAppointment.dealer_id == dealer.dealer_id,
        )
        .with_for_update()
    )
    if not appointment:
        raise ValueError("Appointment not found")
    if appointment.status not in {"demo_reserved", "dealer_confirmed"}:
        raise ValueError("Appointment is not approvable")
    appointment.status = "dealer_confirmed"
    if appointment.vehicle_id:
        vehicle = await db.get(VoiceVehicle, appointment.vehicle_id)
        if vehicle:
            vehicle.is_verified = True  # staff is responsible for checking the record
    await db.commit()
    return {
        "status": "dealer_confirmed",
        "appointment_id": appointment_id,
        "message": "Dealer approved appointment; delivery and messaging are handled outside this module.",
    }
