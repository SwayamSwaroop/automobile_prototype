"""Meta WhatsApp webhooks and protected development send endpoints.

Automobile dealership prototype (Phase 1).
Business workflows and conversation state belong in a separate dealership module.
"""

import hmac
import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession
from apps.shared.exceptions import (
    AppError,
    ValidationErrorApp,
)
from apps.settings.config import get_settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.shared.utils import normalize_phone, utcnow
from apps.whatsapp_module import whatsapp_client, whatsapp_services
from apps.whatsapp_module.whatsapp_schemas import (
    InboundMessage,
    OutboundAction,
    SendTemplateRequest,
    SendTextRequest,
    SendToRequest,
)

logger = logging.getLogger(__name__)

WebhookRouter = APIRouter(prefix="/webhook", tags=["WhatsApp webhook"])
WhatsAppRouter = APIRouter(prefix="/whatsapp", tags=["WhatsApp send (dev)"])

WELCOME = (
    "Namaste! Welcome to Automobile Assist 🚗\n"
    "How can we help you today? / Aapko kis cheez mein help chahiye?"
)
MENU_BUTTONS = [
    ("sales", "Buy a car"),
    ("service", "Book service"),
    ("complaint", "Get support"),
]


def _http_error(exc: AppError) -> HTTPException:
    """Preserve AppError status codes even without global exception handlers."""
    return HTTPException(status_code=exc.status_code, detail=exc.message)


def _reply_action(msg: InboundMessage) -> OutboundAction | None:
    """Temporary, stateless replies; no booking/lead is promised or created."""
    if msg.message_type not in {"text", "button", "interactive"}:
        return None

    selection = (msg.reply_id or msg.text or "").strip().lower()
    if selection in {"sales", "1", "buy a car", "buy car"}:
        body = (
            "🚗 Car enquiry selected. Please send the car model and your city. "
            "Our demo will record your message for review."
        )
    elif selection in {"service", "2", "book service", "servicing"}:
        body = (
            "🔧 Service enquiry selected. Please send your car model, "
            "registration number and preferred service date. "
            "This is a request, not a confirmed appointment."
        )
    elif selection in {"complaint", "3", "get support", "support"}:
        body = (
            "🛠️ Support selected. Please describe your concern and share "
            "your vehicle model. Your message will be logged."
        )
    else:
        return OutboundAction(
            kind="message",
            to=msg.from_phone,
            message_type="interactive",
            preview=WELCOME,
            payload=whatsapp_client.build_buttons(
                to=msg.from_phone, body=WELCOME, buttons=MENU_BUTTONS
            ),
        )

    return OutboundAction(
        kind="message",
        to=msg.from_phone,
        message_type="text",
        preview=body,
        payload=whatsapp_client.build_text(to=msg.from_phone, body=body),
    )


@WebhookRouter.get("")
async def verify_webhook(
    mode: str | None = Query(default=None, alias="hub.mode"),
    token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    """Meta verification: reply with raw challenge text (not JSON)."""
    try:
        value = whatsapp_services.verify_subscription(
            mode=mode, token=token, challenge=challenge
        )
    except AppError as exc:
        raise _http_error(exc) from exc
    return PlainTextResponse(value)


@WebhookRouter.post("")
async def receive_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Verify, persist inbound messages/statuses, then send simple replies."""
    raw_body = await request.body()
    try:
        whatsapp_services.verify_signature(
            raw_body=raw_body,
            signature_header=request.headers.get("X-Hub-Signature-256"),
        )
        try:
            payload = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON") from exc
        events = whatsapp_services.parse_webhook(payload=payload)
    except AppError as exc:
        raise _http_error(exc) from exc

    from apps.whatsapp_agent.whatsapp_agent_auth import agent_settings
    from apps.whatsapp_agent import whatsapp_agent_services as agent_service
    cfg = agent_settings()
    if cfg.wa_agent_enabled:
        # A single configured business number owns this inbox. Reject unknown sources.
        expected_phone_id = get_settings().WA_PHONE_NUMBER_ID
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                if change.get("field") == "messages" and (not expected_phone_id or str(value.get("metadata", {}).get("phone_number_id", "")) != expected_phone_id):
                    raise HTTPException(status_code=403, detail="Unexpected WhatsApp phone number")
                if any(m.get("group_id") or m.get("recipient_type") == "group" for m in value.get("messages", [])):
                    raise HTTPException(status_code=422, detail="Native WhatsApp group ingestion is not enabled")
    managed = []
    actions: list[OutboundAction] = []
    async with db.begin():
        for status in events.statuses:
            await whatsapp_services.record_status(db, status=status)
            if cfg.wa_agent_enabled:
                await agent_service.sync_status(db, status)
        for msg in events.inbound:
            if cfg.wa_agent_enabled and msg.text:
                from apps.whatsapp_agent.whatsapp_agent_ai import redact
                msg.text = redact(msg.text)
                if msg.message_type == "text":
                    msg.raw = {**msg.raw, "text": {"body": msg.text}}
                elif msg.message_type == "button":
                    msg.raw = {**msg.raw, "button": {**msg.raw.get("button", {}), "text": msg.text}}
                elif msg.message_type == "interactive":
                    interaction = dict(msg.raw.get("interactive", {}))
                    kind = interaction.get("type")
                    if kind in {"button_reply", "list_reply"}:
                        interaction[kind] = {**interaction.get(kind, {}), "title": msg.text}
                        msg.raw = {**msg.raw, "interactive": interaction}
                elif msg.message_type in {"image", "document", "audio", "video", "sticker"}:
                    msg.raw = {**msg.raw, msg.message_type: {**msg.raw.get(msg.message_type, {}), "caption": msg.text}}
            is_new = await whatsapp_services.record_inbound(db, msg=msg)
            if not is_new:  # Meta can retry the same event.
                continue
            actions.append(whatsapp_services.mark_read_action(msg))
            if cfg.wa_agent_enabled:
                chat_id = await agent_service.ingest(db, msg)
                if chat_id:
                    managed.append((chat_id, msg.wa_message_id))
                continue  # managed inbox replaces legacy stateless reply only when enabled
            reply = _reply_action(msg)
            if reply is not None:
                actions.append(reply)

    # External API calls happen *after* inbound records are committed.
    # For production, replace this with an outbox + background worker.
    sent = failed = 0
    if actions:
        async with db.begin():
            result = await whatsapp_services.send_actions(
                db, actions=actions, now=utcnow()
            )
            sent, failed = result.sent, result.failed

    for chat_id, source_id in managed:
        try:
            await agent_service.auto_reply(db, chat_id, source_id)
        except Exception:
            logger.warning("Managed WhatsApp auto reply failed; inspect inbox", exc_info=False)
    logger.info(
        "WhatsApp webhook processed: inbound=%s statuses=%s sent=%s failed=%s",
        len(events.inbound), len(events.statuses), sent, failed,
    )
    return {
        "message": "Webhook processed",
        "data": {
            "inbound": len(events.inbound),
            "statuses": len(events.statuses),
            "sent": sent,
            "failed": failed,
        },
        "code": "WEBHOOK_PROCESSED",
    }


async def _require_dev_key(
    x_dev_api_key: str | None = Header(default=None, alias="X-Dev-API-Key"),
) -> None:
    """Never expose dev sending controls without explicit authentication."""
    settings = get_settings()
    if not settings.debug:
        raise HTTPException(status_code=404, detail="Not found")
    configured = getattr(settings, "wa_dev_api_key", None)
    expected = (
        configured.get_secret_value()
        if hasattr(configured, "get_secret_value")
        else (configured or "")
    )
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Set WA_DEV_API_KEY in Settings and .env_dev first",
        )
    if not x_dev_api_key or not hmac.compare_digest(x_dev_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid development API key")


async def _dispatch(db: AsyncSession, action: OutboundAction) -> dict:
    async with db.begin():
        result = await whatsapp_services.send_actions(
            db, actions=[action], now=utcnow()
        )
    return {"sent": result.sent, "failed": result.failed, "errors": result.errors}


async def _require_service_window(db: AsyncSession, phone: str) -> None:
    """Free-form WhatsApp sends require a recent inbound customer message."""
    if get_settings().WA_DRY_RUN:
        return
    # The SELECT starts a transaction; finish it before _dispatch opens its own.
    async with db.begin():
        allowed = await whatsapp_services.is_within_service_window(
            db, customer_phone=phone, now=utcnow()
        )
    if not allowed:
        raise HTTPException(
            status_code=409,
            detail="Outside 24-hour customer service window; use an approved template with consent",
        )


@WhatsAppRouter.post("/send-text", dependencies=[Depends(_require_dev_key)])
async def send_text(body: SendTextRequest, db: AsyncSession = Depends(get_db)):
    try:
        phone = normalize_phone(body.to)
    except AppError as exc:
        raise _http_error(exc) from exc
    await _require_service_window(db, phone)
    action = OutboundAction(
        kind="message",
        to=phone,
        message_type="text",
        preview=body.body,
        payload=whatsapp_client.build_text(to=phone, body=body.body),
    )
    return {"message": "Text dispatched", "data": await _dispatch(db, action), "code": "TEXT_DISPATCHED"}


@WhatsAppRouter.post("/send-menu", dependencies=[Depends(_require_dev_key)])
async def send_menu(body: SendToRequest, db: AsyncSession = Depends(get_db)):
    try:
        phone = normalize_phone(body.to)
    except AppError as exc:
        raise _http_error(exc) from exc
    await _require_service_window(db, phone)
    action = OutboundAction(
        kind="message",
        to=phone,
        message_type="interactive",
        preview=WELCOME,
        payload=whatsapp_client.build_buttons(
            to=phone, body=WELCOME, buttons=MENU_BUTTONS
        ),
    )
    return {"message": "Menu dispatched", "data": await _dispatch(db, action), "code": "MENU_DISPATCHED"}


@WhatsAppRouter.post("/send-template", dependencies=[Depends(_require_dev_key)])
async def send_template(body: SendTemplateRequest, db: AsyncSession = Depends(get_db)):
    """Dry-run only until dealership consent tracking is implemented."""
    if not get_settings().WA_DRY_RUN:
        raise HTTPException(
            status_code=409,
            detail="Live template sends are disabled until opt-in/consent checks are implemented",
        )
    try:
        phone = normalize_phone(body.to)
    except AppError as exc:
        raise _http_error(exc) from exc
    action = OutboundAction(
        kind="message",
        to=phone,
        message_type="template",
        preview=f"Template: {body.name}",
        payload=whatsapp_client.build_template(
            to=phone,
            name=body.name,
            language=body.language,
            body_params=body.body_params,
        ),
    )
    return {
        "message": "Template simulated",
        "data": await _dispatch(db, action),
        "code": "TEMPLATE_SIMULATED",
    }
