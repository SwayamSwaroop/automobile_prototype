"""Thin WhatsApp Cloud API client: payload builders plus HTTP calls."""

import uuid

import httpx

from apps.settings.config import get_settings
from apps.shared.exceptions import ConfigError, UpstreamError, ValidationErrorApp
import logging
logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com"
MAX_BUTTONS = 3
MAX_BUTTON_TITLE = 20
MAX_LIST_ROWS = 10
MAX_ROW_TITLE = 24
MAX_INTERACTIVE_BODY = 1024


def _base(to: str) -> dict:
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}


def build_text(*, to: str, body: str) -> dict:
    return {**_base(to), "type": "text", "text": {"body": body, "preview_url": False}}


def build_template(*, to: str, name: str, language: str = "en", body_params: list[str] | None = None) -> dict:
    template: dict = {"name": name, "language": {"code": language}}
    if body_params:
        template["components"] = [
            {"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in body_params]}
        ]
    return {**_base(to), "type": "template", "template": template}


def build_buttons(*, to: str, body: str, buttons: list[tuple[str, str]]) -> dict:
    if not 1 <= len(buttons) <= MAX_BUTTONS:
        raise ValidationErrorApp(f"Reply buttons must be 1-{MAX_BUTTONS}")
    if len(body) > MAX_INTERACTIVE_BODY:
        raise ValidationErrorApp(f"Interactive body max {MAX_INTERACTIVE_BODY} chars")
    for _, title in buttons:
        if len(title) > MAX_BUTTON_TITLE:
            raise ValidationErrorApp(f"Button title '{title}' exceeds {MAX_BUTTON_TITLE} chars")
    return {
        **_base(to),
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t}} for i, t in buttons]},
        },
    }


def build_list(*, to: str, body: str, button_label: str, sections: list[tuple[str, list[tuple[str, str]]]]) -> dict:
    rows_total = sum(len(rows) for _, rows in sections)
    if not 1 <= rows_total <= MAX_LIST_ROWS:
        raise ValidationErrorApp(f"List messages allow 1-{MAX_LIST_ROWS} rows in total")
    for _, rows in sections:
        for _, title in rows:
            if len(title) > MAX_ROW_TITLE:
                raise ValidationErrorApp(f"Row title '{title}' exceeds {MAX_ROW_TITLE} chars")
    return {
        **_base(to),
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": body},
            "action": {
                "button": button_label,
                "sections": [
                    {"title": s_title, "rows": [{"id": i, "title": t} for i, t in rows]}
                    for s_title, rows in sections
                ],
            },
        },
    }


def build_flow(
    *, to: str, body: str, flow_id: str, cta: str, screen: str, flow_token: str, mode: str = "published"
) -> dict:
    parameters = {
        "flow_message_version": "3",
        "flow_token": flow_token,
        "flow_id": flow_id,
        "flow_cta": cta,
        "flow_action": "navigate",
        "flow_action_payload": {"screen": screen},
    }
    if mode == "draft":
        parameters["mode"] = "draft"
    return {
        **_base(to),
        "type": "interactive",
        "interactive": {
            "type": "flow",
            "body": {"text": body},
            "action": {"name": "flow", "parameters": parameters},
        },
    }


def _require(*names: str) -> None:
    settings = get_settings()
    missing = [n for n in names if not getattr(settings, n)]
    if missing:
        raise ConfigError(f"Missing settings: {', '.join(missing)}", data={"missing": missing})


async def _post(path: str, payload: dict) -> dict:
    settings = get_settings()
    url = f"{GRAPH_BASE}/{settings.WA_GRAPH_VERSION}/{path}"
    headers = {"Authorization": f"Bearer {settings.WA_ACCESS_TOKEN}"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise UpstreamError(f"WhatsApp API unreachable: {exc}") from exc
    data = response.json() if response.content else {}
    if response.status_code >= 400:
        err = data.get("error", {})
        raise UpstreamError(
            f"WhatsApp API error {err.get('code')}: {err.get('message')}",
            data={"code": err.get("code"), "subcode": err.get("error_subcode"), "details": err.get("error_data")},
        )
    return data


async def send(payload: dict) -> str:
    """Send a message payload; returns the wamid Meta issued."""
    if get_settings().WA_DRY_RUN:
        wamid = f"wamid.dryrun.{uuid.uuid4().hex}"
        logger.info("Client | Send | dry run", extra={"wa_message_id": wamid, "payload": payload})
        return wamid
    _require("WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID")
    data = await _post(f"{get_settings().WA_PHONE_NUMBER_ID}/messages", payload)
    return data["messages"][0]["id"]


async def mark_read(message_id: str) -> None:
    if get_settings().WA_DRY_RUN:
        return
    _require("WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID")
    await _post(
        f"{get_settings().WA_PHONE_NUMBER_ID}/messages",
        {"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
    )


async def create_template(template: dict) -> dict:
    _require("WA_ACCESS_TOKEN", "WA_WABA_ID")
    return await _post(f"{get_settings().WA_WABA_ID}/message_templates", template)


async def create_flow(*, name: str, flow_json: str, categories: list[str]) -> dict:
    _require("WA_ACCESS_TOKEN", "WA_WABA_ID")
    return await _post(
        f"{get_settings().WA_WABA_ID}/flows",
        {"name": name, "categories": categories, "flow_json": flow_json},
    )


async def publish_flow(flow_id: str) -> dict:
    _require("WA_ACCESS_TOKEN")
    return await _post(f"{flow_id}/publish", {})
