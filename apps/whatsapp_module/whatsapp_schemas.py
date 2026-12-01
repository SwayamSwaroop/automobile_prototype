"""Request bodies and internal event/action types for WhatsApp."""

from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, Field


class SendTextRequest(BaseModel):
    to: str
    body: str = Field(min_length=1, max_length=4096)


class SendTemplateRequest(BaseModel):
    to: str
    name: str
    language: str = "en"
    body_params: list[str] = Field(default_factory=list)


class SendToRequest(BaseModel):
    to: str


@dataclass
class InboundMessage:
    wa_message_id: str
    from_phone: str
    message_type: str
    event_at: datetime
    text: str | None = None
    reply_id: str | None = None
    reply_title: str | None = None
    flow_response: dict | None = None
    contact_name: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class StatusUpdate:
    wa_message_id: str
    recipient_phone: str
    status: str
    event_at: datetime
    error_code: str | None = None
    error_title: str | None = None
    pricing_category: str | None = None
    pricing_model: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class WebhookEvents:
    inbound: list[InboundMessage] = field(default_factory=list)
    statuses: list[StatusUpdate] = field(default_factory=list)


@dataclass
class OutboundAction:
    kind: str  # "message" | "mark_read"
    to: str
    payload: dict
    preview: str = ""
    message_type: str = "text"


@dataclass
class DispatchResult:
    sent: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
