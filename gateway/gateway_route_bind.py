
"""Secure internal route binding for Motorix WhatsApp."""

import hmac
import os
import re

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

import store


RouteBindRouter = APIRouter(
    prefix="/internal",
    tags=["Gateway Internal"],
    include_in_schema=False,
)


class RouteBindRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)
    platform: str


@RouteBindRouter.post("/bind-route")
def bind_route(
    body: RouteBindRequest,
    x_gateway_token: str | None = Header(default=None),
):
    expected_token = os.getenv("GATEWAY_BIND_TOKEN", "")

    if (
        not expected_token
        or not x_gateway_token
        or not hmac.compare_digest(
            expected_token,
            x_gateway_token,
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
        )

    if body.platform != "auto":
        raise HTTPException(
            status_code=422,
            detail="Only Auto routing is permitted",
        )

    if not re.fullmatch(r"\d{10,15}", body.phone):
        raise HTTPException(
            status_code=422,
            detail="Invalid WhatsApp phone number",
        )

    # Reuse existing PostgreSQL routing logic.
    store.set_platform(body.phone, "auto")

    return {
        "ok": True,
        "platform": "auto",
    }
