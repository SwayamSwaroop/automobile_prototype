"""Dealer service reminders built for the exact strict V4 Alembic schema.

No writes to customer/vehicle tables. Never accept a recipient phone from API callers.
"""
from datetime import datetime, timezone
import logging

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.customers.customer_models import VoiceCustomer, VoiceVehicle
from apps.service_booking_module.booking_models import ServiceReminder, ServiceBookingSession
from apps.service_booking_module.reminder_payload import normalize_phone, build_service_template
from apps.service_booking_module.reminder_schemas import SendServiceReminder
from apps.settings.config import get_settings
from apps.whatsapp_module import whatsapp_client, whatsapp_services
from apps.whatsapp_module.whatsapp_schemas import OutboundAction

logger = logging.getLogger("motorix.service_reminders")
OPEN_STEPS = ("await_service_reply", "await_date", "await_time", "await_confirmation")


def _secret_value(value) -> str:
    if value is None:
        return ""
    return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)


async def bind_auto_route(phone: str) -> None:
    settings = get_settings()
    token = _secret_value(settings.gateway_bind_token)
    if not token:
        raise RuntimeError("GATEWAY_BIND_TOKEN is not configured")
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.post(
            settings.gateway_bind_url,
            headers={"X-Gateway-Token": token},
            json={"phone": phone, "platform": "auto"},
        )
        response.raise_for_status()


async def send_dealer_reminder(db: AsyncSession, data: SendServiceReminder) -> ServiceReminder:
    """Persist a reminder, bind the Auto route, and send ONE template.

    request_key retries return the previous record and never resend. Prototype
    single-worker behavior; use an outbox/queue and transactional claim at scale.
    """
    if data.consent_confirmed is not True:
        raise HTTPException(422, "Documented WhatsApp messaging consent is required")

    existing = await db.scalar(select(ServiceReminder).where(
        ServiceReminder.dealer_id == data.dealer_id,
        ServiceReminder.request_key == data.request_key,
    ))
    if existing:
        if (existing.customer_id, existing.vehicle_id) != (data.customer_id, data.vehicle_id):
            raise HTTPException(409, "request_key was already used for different IDs")
        return existing

    customer = await db.scalar(select(VoiceCustomer).where(
        VoiceCustomer.dealer_id == data.dealer_id,
        VoiceCustomer.customer_id == data.customer_id,
        VoiceCustomer.is_active.is_(True),
    ))
    if customer is None:
        raise HTTPException(404, "Active customer not found for this dealer")

    vehicle = await db.scalar(select(VoiceVehicle).where(
        VoiceVehicle.dealer_id == data.dealer_id,
        VoiceVehicle.customer_id == data.customer_id,
        VoiceVehicle.vehicle_id == data.vehicle_id,
    ))
    if vehicle is None or not vehicle.model or not vehicle.registration:
        raise HTTPException(404, "Complete vehicle record not found for this customer/dealer")

    try:
        phone = normalize_phone(customer.mobile_number)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # This shared gateway routes by phone. Keep only one open Motorix booking
    # conversation per sender until proper message-context routing exists.
    other_open = await db.scalar(select(ServiceBookingSession).where(
        ServiceBookingSession.customer_phone == phone,
        ServiceBookingSession.step.in_(OPEN_STEPS),
    ).order_by(ServiceBookingSession.id.desc()))
    if other_open:
        raise HTTPException(409, "Customer already has an open service conversation")

    settings = get_settings()
    if not settings.WA_DRY_RUN:
        try:
            # Refuse the send if the gateway cannot accept the future customer reply.
            await bind_auto_route(phone)
        except Exception as exc:
            logger.exception("Gateway route binding failed")
            raise HTTPException(503, "Gateway Auto routing unavailable; no WhatsApp message sent") from exc

    reminder = ServiceReminder(
        dealer_id=data.dealer_id, customer_id=data.customer_id,
        vehicle_id=data.vehicle_id, customer_phone=phone,
        request_key=data.request_key,
        template_name=settings.service_template_name,
        status="pending",
    )
    db.add(reminder)
    await db.commit()  # Commit record BEFORE network send.
    await db.refresh(reminder)

    session = await db.scalar(select(ServiceBookingSession).where(
        ServiceBookingSession.dealer_id == data.dealer_id,
        ServiceBookingSession.customer_phone == phone,
    ).with_for_update())
    if session is None:
        session = ServiceBookingSession(
            dealer_id=data.dealer_id, customer_id=data.customer_id,
            vehicle_id=data.vehicle_id, reminder_id=reminder.id,
            customer_phone=phone, step="await_service_reply",
        )
        db.add(session)
    else:
        session.customer_id = data.customer_id
        session.vehicle_id = data.vehicle_id
        session.reminder_id = reminder.id
        session.preferred_date = None
        session.preferred_time = None
        session.step = "await_service_reply"
        session.updated_at = datetime.now(timezone.utc)
    await db.commit()

    payload = build_service_template(
        to=phone, name=settings.service_template_name,
        language=settings.service_template_language,
        customer=(customer.customer_name or "Customer").strip() or "Customer",
        model=vehicle.model, registration=vehicle.registration,
    )
    try:
        wamid = await whatsapp_client.send(payload)
    except Exception as exc:
        # Network timeouts can be ambiguous: do NOT automatically send again.
        reminder.status = "send_unknown"
        session.step = "cancelled"
        session.updated_at = datetime.now(timezone.utc)
        await db.commit()
        logger.exception("Meta WhatsApp template send failed / response unknown")
        raise HTTPException(502, "WhatsApp send failed or uncertain; inspect logs before retrying") from exc

    reminder.wa_message_id = wamid
    reminder.status = "dry_run" if settings.WA_DRY_RUN else "accepted_by_meta"
    await whatsapp_services.record_outbound(
        db,
        action=OutboundAction(
            kind="message", to=phone, payload=payload,
            preview=f"Service invitation: {vehicle.model} ({vehicle.registration})",
            message_type="template",
        ),
        wa_message_id=wamid,
        now=datetime.now(timezone.utc),
    )
    await db.commit()
    await db.refresh(reminder)
    return reminder
