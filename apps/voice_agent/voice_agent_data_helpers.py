"""Pure extraction helpers. Never infer a confirmed booking from transcript wording."""

from __future__ import annotations
import re
from typing import Any

PHONE_RE = re.compile(r"\+91[6-9][0-9]{9}\Z")
REG_RE = re.compile(r"[A-Z]{2}[0-9]{1,2}[A-Z]{1,3}[0-9]{3,4}\Z")


def validated_phone(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    digits = re.sub(r"[\s()-]", "", raw)
    if re.fullmatch(r"[6-9]\d{9}", digits):
        digits = "+91" + digits
    elif re.fullmatch(r"91[6-9]\d{9}", digits):
        digits = "+" + digits
    return digits if PHONE_RE.fullmatch(digits) else None


def registration(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    normalized = re.sub(r"[\s-]", "", raw).upper()
    return normalized if REG_RE.fullmatch(normalized) else None


def flatten_extractions(value: Any) -> dict[str, Any]:
    """Accept Bolna extraction objects/sections without assuming exact category names."""
    output: dict[str, Any] = {}

    def walk(obj: Any, prefix: str = "") -> None:
        if not isinstance(obj, dict):
            return
        for key, item in obj.items():
            label = str(key).lower().strip().replace(" ", "_")
            # Many extraction formats wrap answer as {value, confidence, reasoning}
            if isinstance(item, dict) and ("value" in item or "answer" in item):
                v = item.get("value", item.get("answer"))
                if isinstance(v, (str, bool, int, float)):
                    output[label] = v
                continue
            if isinstance(item, dict):
                walk(item, label)
            elif isinstance(item, (str, bool, int, float)):
                output[label] = item

    walk(value)
    return output


def first_text(data: dict, *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def is_booking_interest(
    extracted: dict, transcript: str | None, *, user_turns: list[str] | None = None
) -> bool:
    status = extracted.get("booking_requested", extracted.get("booking_intent"))
    if status is True or (
        isinstance(status, str)
        and status.lower() in {"yes", "true", "requested", "book", "booking"}
    ):
        return True
    # Only create a REVIEW task; this is NEVER confirmation or calendar availability.
    # Check caller turns only; assistant greetings mentioning "booking" are not intent.
    if user_turns is not None:
        utterances = "\n".join(user_turns)
    else:
        utterances = "\n".join(
            line.split(":", 1)[1]
            for line in (transcript or "").splitlines()
            if line.strip().lower().startswith(("user:", "customer:", "caller:"))
        )
    if not utterances.strip():
        return False
    # Intent only. This can create a needs_review record, NEVER an appointment.
    # Generic questions like "What services do you offer?" must NOT count.
    explicit_booking = r"\b(?:book(?:ed|ing)?|appointments?|slots?|reserve|reservation)\b|बुकिंग|बुक करना|स्लॉट|अपॉइंटमेंट|रिज़र्व"
    wanting_service = (
        r"(?:सर्विस(?:िंग)?|servic(?:e|ing))\s*.{0,40}"
        r"(?:करवाना|करवानी|करनी|करानी|चाहिए|करना है|के लिए|tomorrow|kal|कल|"
        r"book|booking|appointment|schedule|karni|karwana|karani|chahiye|needed|want to)"
    )
    want_service_first = r"(?:want to|need to|please|कल|tomorrow|kal)\s*.{0,35}(?:service|servicing|सर्विस)"
    return bool(
        re.search(
            explicit_booking + "|" + wanting_service + "|" + want_service_first,
            utterances,
            flags=re.I,
        )
    )
