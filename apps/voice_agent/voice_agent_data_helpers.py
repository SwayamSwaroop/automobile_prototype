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


def is_booking_interest(extracted: dict, transcript: str | None) -> bool:
    status = extracted.get("booking_requested", extracted.get("booking_intent"))
    if status is True or (
        isinstance(status, str)
        and status.lower() in {"yes", "true", "requested", "book", "booking"}
    ):
        return True
    # Only create a REVIEW task; this is NEVER confirmation or calendar availability.
    # Check caller turns only; assistant greetings mentioning "booking" are not intent.
    utterances = "\n".join(
        line.split(":", 1)[1]
        for line in (transcript or "").splitlines()
        if line.strip().lower().startswith("user:")
    )
    return bool(
        utterances
        and re.search(
            r"\bbook(?:ed|ing)?\b|बुकिंग|बुक करना|appointment", utterances, flags=re.I
        )
    )
