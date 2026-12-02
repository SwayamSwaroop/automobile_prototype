"""Shared helpers: time, phone numbers, validation, response envelope."""

import re
from datetime import datetime, timezone

from fastapi.responses import JSONResponse

from apps.shared.exceptions import ValidationErrorApp

_PHONE_RE = re.compile(r"^\d{8,15}$")


def utcnow() -> datetime:
    """Naive UTC now; all stored timestamps are naive UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def from_epoch(value: str | int) -> datetime:
    return datetime.fromtimestamp(int(value), tz=timezone.utc).replace(tzinfo=None)


def normalize_phone(value: str, *, field: str = "phone") -> str:
    """Digits only, with country code, no '+'."""
    digits = re.sub(r"[\s\-+()]", "", value or "")
    if not _PHONE_RE.match(digits):
        raise ValidationErrorApp(f"{field} must be 8-15 digits including country code", data={"field": field})
    return digits


def mask_phone(value: str | None) -> str:
    if not value:
        return ""
    return value[:2] + "*" * max(len(value) - 6, 0) + value[-4:]


def validate_positive_int(value: int, *, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationErrorApp(f"{field} must be a positive integer", data={"field": field})
    return value


def validate_choice(value: str, choices, *, field: str) -> str:
    if value not in choices:
        raise ValidationErrorApp(
            f"{field} must be one of: {', '.join(sorted(choices))}", data={"field": field, "value": value}
        )
    return value


def envelope(message: str, data=None, code: str = "SUCCESS", status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"message": message, "data": data, "code": code})


def to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
