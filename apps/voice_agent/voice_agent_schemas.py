"""Typed contracts for private control endpoints and Bolna function tools."""

from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def indian_e164(value: str) -> str:
    import re

    number = value.strip().replace(" ", "").replace("-", "")
    if re.fullmatch(r"[6-9][0-9]{9}", number):
        number = "+91" + number
    elif re.fullmatch(r"91[6-9][0-9]{9}", number):
        number = "+" + number
    if not re.fullmatch(r"\+91[6-9][0-9]{9}", number):
        raise ValueError("Expected a valid Indian mobile number in +91 format")
    return number


class OutboundCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    recipient_phone_number: str
    customer_name: str = Field(default="Customer", min_length=1, max_length=80)
    purpose: Literal["test", "service_reminder", "service_followup", "support"] = "test"
    consent_confirmed: bool

    @field_validator("recipient_phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return indian_e164(v)


class CallResult(BaseModel):
    request_id: str
    execution_id: Optional[str] = None
    status: str
    repeated_request: bool = False
    note: str = (
        "Provider request state only. Check GET /voice-agent/calls/{execution_id}/diagnose; queued does not mean dialled."
    )


class RagQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=1500)


class RagToolResponse(BaseModel):
    status: Literal[
        "answered",
        "unavailable",
        "out_of_scope",
        "handoff_required",
        "clarification_required",
        "slot_lookup_required",
    ]
    answer: str
    grounded: bool
    retrieved_chunk_count: int = 0
    route: str = "knowledge"


class CallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_sid: str = Field(min_length=3, max_length=128)
    customer_phone: str
    customer_name: str = Field(min_length=1, max_length=80)
    service_type: str = Field(min_length=3, max_length=150)
    preferred_date: Optional[str] = Field(default=None, max_length=40)
    confirmed_by_caller: bool

    @field_validator("customer_phone")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return indian_e164(v)


class ChatMessage(BaseModel):
    role: Literal["system", "developer", "assistant", "user"]
    content: str = Field(max_length=10000)


class ChatCompletionsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str = "dealer-rag"
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
    stream: bool = True


class PrototypeSlotCreate(BaseModel):
    """A genuine offered slot manually entered by the test operator."""

    model_config = ConfigDict(extra="forbid")
    service_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    service_type: str = Field(min_length=2, max_length=120)

    @field_validator("service_date")
    @classmethod
    def valid_date(cls, value: str) -> str:
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        if date.fromisoformat(value) < datetime.now(ZoneInfo("Asia/Kolkata")).date():
            raise ValueError("Service date cannot be in the past")
        return value


class PrototypeSlotQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    service_type: str | None = Field(default=None, max_length=120)


class PrototypeBookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_sid: str = Field(min_length=3, max_length=128)
    slot_id: int = Field(gt=0)
    customer_phone: str
    customer_name: str = Field(min_length=1, max_length=80)
    confirmed_by_caller: bool

    @field_validator("customer_phone")
    @classmethod
    def valid_phone(cls, value: str) -> str:
        return indian_e164(value)


# v9 PostgreSQL dealer/customer/call data contracts.
from datetime import date, time


class DealerSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dealer_name: str = Field(min_length=2, max_length=200)
    caller_number: str | None = None


class DealerSlotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_date: date
    start_time: time
    service_type: str = Field(min_length=2, max_length=120)


class DealerSlotsSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_date: date | None = None
    service_type: str | None = Field(default=None, max_length=120)

    @field_validator("service_date", "service_type", mode="before")
    @classmethod
    def empty_as_none(cls, value):
        return None if value in (None, "", "null") else value


class DealerBookSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_key: str = Field(min_length=8, max_length=80)
    slot_id: int = Field(gt=0)
    customer_phone: str
    customer_name: str = Field(min_length=2, max_length=160)
    vehicle_registration: str = Field(min_length=7, max_length=24)
    vehicle_model: str = Field(min_length=2, max_length=120)
    confirmed_by_caller: bool
    execution_id: str | None = Field(default=None, max_length=80)

    @field_validator("customer_phone")
    @classmethod
    def ensure_phone(cls, value: str) -> str:
        return indian_e164(value)


class DealerApproveBooking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dealer_verified_actual_slot: bool
