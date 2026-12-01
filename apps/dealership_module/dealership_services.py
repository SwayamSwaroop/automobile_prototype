"""Transactional business actions. No price, stock, SLA, or booking guesses."""
from __future__ import annotations

import hashlib
import json
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.dealership_module.dealership_models import ContactSuppression, DealershipRequest
from apps.dealership_module.dealership_schemas import OptOutRequest, RecordRequest
from apps.settings.config import get_settings

logger = logging.getLogger(__name__)


def _safe_reference(value: RecordRequest) -> str:
    """Stable dedupe for identical record requests within the same conversation."""
    # Exactly one request of each type per call. Differently phrased retries
    # must not make duplicate tickets. Distinct kinds may coexist in a call.
    clean = {"call_sid": value.call_sid, "request_type": value.request_type}
    canonical = json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _trusted_phone(db: AsyncSession, call_sid: str) -> str | None:
    """Only trust a number when we can tie the tool call to our own voice call record.

    Some providers have distinct call_sid and execution_id values. If no match,
    do NOT declare a caller-supplied number verified.
    """
    from apps.voice_module.voice_models import VoiceCall
    dealer = get_settings().voice_dealership_id
    record = (await db.execute(select(VoiceCall).where(
        VoiceCall.dealership_id == dealer,
        VoiceCall.provider_execution_id == call_sid,
    ))).scalar_one_or_none()
    return record.recipient_phone if record and record.recipient_phone else None


async def record_request(db: AsyncSession, body: RecordRequest) -> dict:
    dealer = get_settings().voice_dealership_id  # controlled by backend, never model input
    dedupe = _safe_reference(body)
    existing = (await db.execute(select(DealershipRequest).where(
        DealershipRequest.dealership_id == dealer,
        DealershipRequest.idempotency_key == dedupe,
    ))).scalar_one_or_none()
    if existing:
        return _result(existing, duplicate=True)

    verified_phone = await _trusted_phone(db, body.call_sid)
    # Inbound caller phone may be self-reported; never claim it is verified.
    customer_phone = verified_phone or body.customer_phone
    row = DealershipRequest(
        dealership_id=dealer, idempotency_key=dedupe,
        external_call_id=body.call_sid, request_type=body.request_type,
        description=body.description, customer_phone=customer_phone,
        phone_verified=bool(verified_phone), customer_name=body.customer_name,
        vehicle_model=body.vehicle_model,
        registration_number=body.registration_number,
        preferred_date=body.preferred_date, preferred_time=body.preferred_time,
        status="pending_staff_review",
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (await db.execute(select(DealershipRequest).where(
            DealershipRequest.dealership_id == dealer,
            DealershipRequest.idempotency_key == dedupe,
        ))).scalar_one_or_none()
        if existing:
            return _result(existing, duplicate=True)
        raise
    await db.refresh(row)
    logger.info("Dealership request created", extra={"event":"DEALER_REQUEST_CREATED", "category":"DEALERSHIP", "request_id":row.id})
    return _result(row, duplicate=False)


def _result(row: DealershipRequest, *, duplicate: bool) -> dict:
    return {
        "success": True, "request_id": row.id, "request_type": row.request_type,
        "status": row.status, "duplicate": duplicate,
        "customer_message": "Your request is recorded. Our dealership team will confirm the next steps.",
        "booking_confirmed": False,
    }


async def suppress_contact(db: AsyncSession, body: OptOutRequest) -> dict:
    dealer = get_settings().voice_dealership_id
    verified_phone = await _trusted_phone(db, body.call_sid)
    # For outbound calls do not permit a model to suppress a different number.
    if verified_phone and verified_phone != body.customer_phone:
        return {"success": False, "message": "Phone mismatch; request staff review."}
    existing = (await db.execute(select(ContactSuppression).where(
        ContactSuppression.dealership_id == dealer,
        ContactSuppression.phone == body.customer_phone,
    ))).scalar_one_or_none()
    if existing:
        return {"success": True, "message": "Automated outreach already suppressed."}
    db.add(ContactSuppression(
        dealership_id=dealer, phone=body.customer_phone, source_call_id=body.call_sid,
    ))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        other = (await db.execute(select(ContactSuppression).where(
            ContactSuppression.dealership_id == dealer,
            ContactSuppression.phone == body.customer_phone,
        ))).scalar_one_or_none()
        if other is None:
            # Do not tell a caller an opt-out succeeded if nothing was stored.
            raise
    return {"success": True, "message": "Automated outreach suppression recorded."}


async def is_suppressed(db: AsyncSession, phone: str) -> bool:
    stmt = select(ContactSuppression.id).where(
        ContactSuppression.dealership_id == get_settings().voice_dealership_id,
        ContactSuppression.phone == phone,
    ).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none() is not None
