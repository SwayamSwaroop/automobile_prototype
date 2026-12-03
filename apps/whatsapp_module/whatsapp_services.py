"""Webhook verification/parsing, message log, and outbound dispatch."""

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import get_settings
from apps.shared.exceptions import (
    ConfigError,
    ForbiddenError,
    UnauthorizedError,
    UpstreamError,
    ValidationErrorApp,
)
from apps.whatsapp_module import whatsapp_client
from apps.whatsapp_module.whatsapp_models import WhatsAppMessageInfo, WhatsAppStatusEventInfo
from apps.whatsapp_module.whatsapp_schemas import (
    DispatchResult,
    InboundMessage,
    OutboundAction,
    StatusUpdate,
    WebhookEvents,
)

logger = logging.getLogger(__name__)


def _from_epoch(value: str | int) -> datetime:
    """Convert WhatsApp Unix timestamp to naive UTC for the existing DB model."""
    return datetime.fromtimestamp(int(value), tz=timezone.utc).replace(tzinfo=None)


def _mask_phone(value: str | None) -> str:
    """Avoid logging full customer phone numbers."""
    if not value:
        return ""
    return value[:2] + "*" * max(len(value) - 6, 0) + value[-4:]


SERVICE_WINDOW = timedelta(hours=24)
_STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3}


def verify_subscription(*, mode: str | None, token: str | None, challenge: str | None) -> str:
    """Meta's GET handshake: echo hub.challenge when the verify token matches."""
    expected = get_settings().WA_VERIFY_TOKEN
    if not expected:
        raise ConfigError("WA_VERIFY_TOKEN is not set")
    if mode != "subscribe" or not token or not hmac.compare_digest(token, expected) or not challenge:
        raise ForbiddenError("Webhook verification failed")
    return challenge


def verify_signature(*, raw_body: bytes, signature_header: str | None) -> None:
    """X-Hub-Signature-256 = 'sha256=' + HMAC-SHA256(app_secret, raw body)."""
    secret = get_settings().WA_APP_SECRET
    if not secret:
        raise ConfigError("WA_APP_SECRET is not set")
    if not signature_header or not signature_header.startswith("sha256="):
        raise UnauthorizedError("Missing webhook signature")
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature_header, expected):
        raise UnauthorizedError("Invalid webhook signature")


def _parse_message(msg: dict, contacts: dict[str, str]) -> InboundMessage:
    msg_type = msg.get("type", "unknown")
    inbound = InboundMessage(
        wa_message_id=msg["id"],
        from_phone=msg["from"],
        message_type=msg_type,
        event_at=_from_epoch(msg["timestamp"]),
        contact_name=contacts.get(msg["from"]),
        raw=msg,
    )
    if msg_type == "text":
        inbound.text = msg.get("text", {}).get("body")
    elif msg_type == "interactive":
        interactive = msg.get("interactive", {})
        kind = interactive.get("type")
        if kind in ("button_reply", "list_reply"):
            reply = interactive.get(kind, {})
            inbound.reply_id = reply.get("id")
            inbound.reply_title = reply.get("title")
            inbound.text = reply.get("title")
        elif kind == "nfm_reply":
            raw_json = interactive.get("nfm_reply", {}).get("response_json") or "{}"
            try:
                inbound.flow_response = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                raise ValidationErrorApp("Flow response_json is not valid JSON") from exc
    elif msg_type == "button":
        # quick-reply tap on a template message
        button = msg.get("button", {})
        inbound.reply_id = button.get("payload")
        inbound.reply_title = button.get("text")
        inbound.text = button.get("text")
    elif msg_type in ("image", "video", "document", "audio", "sticker"):
        inbound.text = msg.get(msg_type, {}).get("caption")
    elif msg_type == "location":
        loc = msg.get("location", {})
        inbound.text = f"Location {loc.get('latitude')},{loc.get('longitude')}"
    return inbound


def _parse_status(status: dict) -> StatusUpdate:
    errors = status.get("errors") or [{}]
    pricing = status.get("pricing") or {}
    return StatusUpdate(
        wa_message_id=status["id"],
        recipient_phone=status.get("recipient_id", ""),
        status=status.get("status", "unknown"),
        event_at=_from_epoch(status["timestamp"]),
        error_code=str(errors[0]["code"]) if errors[0].get("code") is not None else None,
        error_title=errors[0].get("title"),
        pricing_category=pricing.get("category"),
        pricing_model=pricing.get("pricing_model"),
        raw=status,
    )


def parse_webhook(*, payload: dict) -> WebhookEvents:
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        raise ValidationErrorApp("Not a WhatsApp Business Account webhook")
    events = WebhookEvents()
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") != "messages":
                logger.info("Service | ParseWebhook | ignored field", extra={"field": change.get("field")})
                continue
            value = change.get("value", {})
            contacts = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            events.inbound.extend(_parse_message(m, contacts) for m in value.get("messages", []))
            events.statuses.extend(_parse_status(s) for s in value.get("statuses", []))
    return events


async def record_inbound(db: AsyncSession, *, msg: InboundMessage) -> bool:
    """Store an inbound message; False if this wamid was already processed (Meta retries)."""
    existing = await db.scalar(
        select(WhatsAppMessageInfo.id).where(WhatsAppMessageInfo.wa_message_id == msg.wa_message_id)
    )
    if existing:
        logger.info("Service | RecordInbound | duplicate", extra={"wa_message_id": msg.wa_message_id})
        return False
    db.add(
        WhatsAppMessageInfo(
            wa_message_id=msg.wa_message_id,
            direction="inbound",
            customer_phone=msg.from_phone,
            message_type=msg.message_type,
            body=msg.text,
            payload_json=json.dumps(msg.raw),
            event_at=msg.event_at,
        )
    )
    await db.flush()
    logger.info(
        "Service | RecordInbound | success",
        extra={"phone": _mask_phone(msg.from_phone), "msg_type": msg.message_type},
    )
    return True


async def record_status(db: AsyncSession, *, status: StatusUpdate) -> None:
    db.add(
        WhatsAppStatusEventInfo(
            wa_message_id=status.wa_message_id,
            recipient_phone=status.recipient_phone,
            status=status.status,
            error_code=status.error_code,
            error_title=status.error_title,
            pricing_category=status.pricing_category,
            pricing_model=status.pricing_model,
            payload_json=json.dumps(status.raw),
            event_at=status.event_at,
        )
    )
    message = await db.scalar(
        select(WhatsAppMessageInfo).where(WhatsAppMessageInfo.wa_message_id == status.wa_message_id)
    )
    if message is not None:
        # statuses can arrive out of order; never move backwards (read -> delivered)
        if status.status == "failed":
            message.delivery_status = "failed"
            message.error_code = status.error_code
            message.error_title = status.error_title
        elif _STATUS_RANK.get(status.status, 0) > _STATUS_RANK.get(message.delivery_status or "", 0):
            message.delivery_status = status.status
    await db.flush()
    if status.status == "failed":
        logger.warning(
            "Service | RecordStatus | failed",
            extra={"wa_message_id": status.wa_message_id, "error_code": status.error_code},
        )


async def record_outbound(
    db: AsyncSession,
    *,
    action: OutboundAction,
    wa_message_id: str | None,
    now: datetime,
    error: str | None = None,
) -> None:

    # Convert timezone-aware datetime to naive UTC
    # to match PostgreSQL TIMESTAMP WITHOUT TIME ZONE.
    if now.tzinfo is not None:
        event_time = now.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        event_time = now

    db.add(
        WhatsAppMessageInfo(
            wa_message_id=wa_message_id,
            direction="outbound",
            customer_phone=action.to,
            message_type=action.message_type,
            body=action.preview,
            payload_json=json.dumps(action.payload),
            delivery_status="failed" if error else "sent",
            error_title=error[:255] if error else None,
            event_at=event_time,
        )
    )

    await db.flush()


async def last_inbound_at(db: AsyncSession, *, customer_phone: str) -> datetime | None:
    return await db.scalar(
        select(func.max(WhatsAppMessageInfo.event_at)).where(
            WhatsAppMessageInfo.customer_phone == customer_phone,
            WhatsAppMessageInfo.direction == "inbound",
        )
    )


async def is_within_service_window(db: AsyncSession, *, customer_phone: str, now: datetime) -> bool:
    """Free-form messages are only allowed within 24h of the customer's last message."""
    last = await last_inbound_at(db, customer_phone=customer_phone)
    return last is not None and now - last < SERVICE_WINDOW


async def send_actions(db: AsyncSession, *, actions: list[OutboundAction], now: datetime) -> DispatchResult:
    """Send each action; one failed send must not drop the rest, so failures are logged and recorded."""
    result = DispatchResult()
    for action in actions:
        try:
            if action.kind == "mark_read":
                await whatsapp_client.mark_read(action.payload["message_id"])
                continue
            wa_message_id = await whatsapp_client.send(action.payload)
            await record_outbound(db, action=action, wa_message_id=wa_message_id, now=now)
            result.sent += 1
        except UpstreamError as exc:
            if action.kind == "mark_read":
                logger.warning("Service | MarkRead | failed", extra={"error": exc.message})
                continue
            logger.warning(
                "Service | SendAction | failed",
                extra={"phone": _mask_phone(action.to), "error": exc.message},
            )
            await record_outbound(db, action=action, wa_message_id=None, now=now, error=exc.message)
            result.failed += 1
            result.errors.append(exc.message)
    return result


def mark_read_action(msg: InboundMessage) -> OutboundAction:
    return OutboundAction(kind="mark_read", to=msg.from_phone, payload={"message_id": msg.wa_message_id})
