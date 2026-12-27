"""WhatsApp service-reminder reply state machine, aligned with strict V4 schema.

Must execute inside the existing inbound webhook's DB transaction, only AFTER
record_inbound() returns True. Does not send messages itself.
"""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.customer.customer_models import VoiceVehicle
from apps.service_booking_module.booking_models import ServiceBookingRequest, ServiceBookingSession
from apps.service_booking_module.booking_validation import parse_service_date, parse_service_time, pretty_date, pretty_time

ACTIVE_STEPS = ("await_service_reply", "await_date", "await_time", "await_confirmation")


def interpret_input(reply_id: str | None, text: str | None) -> str:
    """Normalize template quick replies, interactive buttons, and typed commands."""
    raw = (reply_id or text or "").strip()
    normalized = " ".join(raw.lower().split())
    if raw.upper() == "MOTORIX_SERVICE_BOOK" or normalized in {"book service", "book", "1"}:
        return "book"
    if raw.upper() == "MOTORIX_SERVICE_LATER" or normalized in {"not now", "later", "2"}:
        return "later"
    if normalized in {"confirm", "yes confirm"}:
        return "confirm"
    if normalized == "edit":
        return "edit"
    if normalized == "cancel":
        return "cancel"
    if normalized in {"booking status", "status"}:
        return "status"
    return (text or "").strip()


async def process_booking_message(db: AsyncSession, *, msg) -> str | None:
    """Return reply text, or None when this isn't an active service flow."""
    phone = msg.from_phone
    command = interpret_input(msg.reply_id, msg.text)

    # One shared sender: choose the last active session for this phone.
    session = await db.scalar(select(ServiceBookingSession).where(
        ServiceBookingSession.customer_phone == phone,
        ServiceBookingSession.step.in_(ACTIVE_STEPS),
    ).order_by(ServiceBookingSession.updated_at.desc(), ServiceBookingSession.id.desc())
      .with_for_update())

    if session is None:
        if command == "status":
            latest = await db.scalar(select(ServiceBookingRequest).where(
                ServiceBookingRequest.customer_phone == phone,
            ).order_by(ServiceBookingRequest.id.desc()))
            if latest is None:
                return "No service request found for this WhatsApp number."
            return (f"Your latest service request #{latest.id} is {latest.status.replace('_',' ')}. "
                    f"Preferred: {pretty_date(latest.preferred_date)}, {pretty_time(latest.preferred_time)}.")
        return None

    # In any open state, customer can withdraw.
    if command in {"cancel", "later"}:
        session.step = "cancelled"
        session.updated_at = datetime.now(timezone.utc)
        return "No problem. Your service request has been cancelled. You can contact the dealership anytime."

    if session.step == "await_service_reply":
        if command != "book":
            return None  # Keep existing welcome/help replies for unrelated input.
        session.step = "await_date"
        session.updated_at = datetime.now(timezone.utc)
        return "Great! 🔧 What is your preferred service date?\nExample: 05-12-2026"

    if command == "status":
        return "Your service request is in progress. Reply CANCEL to stop, or answer the current question."

    if session.step == "await_date":
        try:
            session.preferred_date = parse_service_date(command)
        except ValueError as exc:
            return f"{exc}."
        session.step = "await_time"
        session.updated_at = datetime.now(timezone.utc)
        return (f"Preferred date: {pretty_date(session.preferred_date)}.\n"
                "What time would you prefer? Example: 10:00 AM")

    if session.step == "await_time":
        try:
            session.preferred_time = parse_service_time(command)
        except ValueError as exc:
            return f"{exc}."
        session.step = "await_confirmation"
        session.updated_at = datetime.now(timezone.utc)
        vehicle = await db.scalar(select(VoiceVehicle).where(
            VoiceVehicle.vehicle_id == session.vehicle_id,
            VoiceVehicle.customer_id == session.customer_id,
            VoiceVehicle.dealer_id == session.dealer_id,
        ))
        if vehicle is None or not vehicle.model or not vehicle.registration:
            session.step = "cancelled"
            return "We couldn't find your registered vehicle. Please contact the dealership."
        return ("Please review your service request:\n"
                f"Vehicle: {vehicle.model}\nRegistration: {vehicle.registration}\n"
                f"Date: {pretty_date(session.preferred_date)}\n"
                f"Time: {pretty_time(session.preferred_time)}\n"
                "Reply CONFIRM, EDIT or CANCEL.\n"
                "This is a request, not a confirmed appointment.")

    if session.step == "await_confirmation":
        if command == "edit":
            session.preferred_date = None
            session.preferred_time = None
            session.step = "await_date"
            session.updated_at = datetime.now(timezone.utc)
            return "Sure. Please enter your new preferred date (DD-MM-YYYY)."
        if command != "confirm":
            return "Reply CONFIRM to submit, EDIT to change date/time, or CANCEL."
        if session.preferred_date is None or session.preferred_time is None:
            session.step = "await_date"
            return "Please enter your preferred date (DD-MM-YYYY)."
        vehicle = await db.scalar(select(VoiceVehicle).where(
            VoiceVehicle.vehicle_id == session.vehicle_id,
            VoiceVehicle.customer_id == session.customer_id,
            VoiceVehicle.dealer_id == session.dealer_id,
        ))
        if vehicle is None or not vehicle.model or not vehicle.registration:
            session.step = "cancelled"
            return "Vehicle information is unavailable. Please contact the dealership."
        # New inbound WAMID is unique; Motorix already filters duplicate events.
        existing = await db.scalar(select(ServiceBookingRequest).where(
            ServiceBookingRequest.source_message_id == msg.wa_message_id,
        ))
        if existing is not None:
            return f"Service request #{existing.id} was already submitted."
        request = ServiceBookingRequest(
            dealer_id=session.dealer_id,
            customer_id=session.customer_id,
            vehicle_id=session.vehicle_id,
            reminder_id=session.reminder_id,
            customer_phone=session.customer_phone,
            vehicle_model=vehicle.model,
            registration_number=vehicle.registration,
            preferred_date=session.preferred_date,
            preferred_time=session.preferred_time,
            status="pending_confirmation",
            source_message_id=msg.wa_message_id,
        )
        db.add(request)
        await db.flush()  # Receive request.id; outer webhook transaction commits.
        session.step = "completed"
        session.updated_at = datetime.now(timezone.utc)
        return (f"✅ Service request #{request.id} submitted successfully!\n"
                f"Vehicle: {vehicle.model} ({vehicle.registration})\n"
                f"Date: {pretty_date(request.preferred_date)}\n"
                f"Time: {pretty_time(request.preferred_time)}\n"
                "Status: Pending dealership confirmation.\n"
                "The dealership will confirm availability shortly.")

    return None
