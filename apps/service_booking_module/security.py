"""Shared prototype-only admin-key dependency. Add per-dealer RBAC for production."""
import hmac
from fastapi import Header, HTTPException
from apps.settings.config import get_settings


def _secret_value(value) -> str:
    if value is None:
        return ""
    return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)


async def require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")):
    configured = _secret_value(get_settings().booking_admin_api_key)
    if not configured or not x_admin_key or not hmac.compare_digest(x_admin_key, configured):
        raise HTTPException(status_code=401, detail="Invalid admin key")
