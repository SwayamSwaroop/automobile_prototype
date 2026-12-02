import hashlib
import hmac
import os

import requests

PHONE_NUMBER_ID = os.environ["WA_PHONE_NUMBER_ID"]
ACCESS_TOKEN = os.environ["WA_ACCESS_TOKEN"]
APP_SECRET = os.environ["WA_APP_SECRET"]
API_URL = f"https://graph.facebook.com/v26.0/{PHONE_NUMBER_ID}/messages"


def sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def signature_is_valid(body: bytes, header: str | None) -> bool:
    return bool(header) and hmac.compare_digest(sign(body), header)


def send(payload: dict) -> None:
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    body = {"messaging_product": "whatsapp", **payload}
    response = requests.post(API_URL, headers=headers, json=body, timeout=30)
    response.raise_for_status()


def send_text(to: str, text: str) -> None:
    send({"to": to, "type": "text", "text": {"body": text}})


def send_buttons(to: str, text: str, buttons: list[tuple[str, str]]) -> None:
    send({
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": text},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": button_id, "title": title}}
                    for button_id, title in buttons
                ]
            },
        },
    })
