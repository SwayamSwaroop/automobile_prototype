"""Pure WhatsApp service-template payload builders and phone validation."""
import re


def normalize_phone(raw: str) -> str:
    phone = re.sub(r"[\s()+-]", "", raw or "")
    if not re.fullmatch(r"91[6-9]\d{9}", phone):
        raise ValueError("mobile_number must be 91 followed by a ten-digit Indian mobile number")
    return phone


def build_service_template(*, to: str, name: str, language: str, customer: str, model: str, registration: str) -> dict:
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": {
            "name": name,
            "language": {"code": language},
            "components": [
                {"type": "body", "parameters": [
                    {"type": "text", "text": customer},
                    {"type": "text", "text": model},
                    {"type": "text", "text": registration},
                ]},
                {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [
                    {"type": "payload", "payload": "MOTORIX_SERVICE_BOOK"},
                ]},
                {"type": "button", "sub_type": "quick_reply", "index": "1", "parameters": [
                    {"type": "payload", "payload": "MOTORIX_SERVICE_LATER"},
                ]},
            ],
        },
    }
