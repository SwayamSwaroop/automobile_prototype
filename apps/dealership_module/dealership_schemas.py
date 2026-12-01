"""Strict inputs for untrusted voice model output."""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PHONE = re.compile(r"^\+[1-9]\d{7,14}$")
CALL_REF = re.compile(r"^[A-Za-z0-9_.:\-]{5,128}$")


class BaseVoiceToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    call_sid: str = Field(min_length=5, max_length=128)

    @field_validator("call_sid")
    @classmethod
    def validate_call_sid(cls, v: str) -> str:
        if not CALL_REF.fullmatch(v):
            raise ValueError("Invalid call reference")
        return v


class KnowledgeQuery(BaseVoiceToolInput):
    question: str = Field(min_length=5, max_length=450)


class RecordRequest(BaseVoiceToolInput):
    request_type: Literal["sales_lead", "test_drive", "service_request", "complaint", "callback"]
    description: str = Field(min_length=5, max_length=1000)
    customer_phone: str | None = Field(default=None, max_length=16)
    customer_name: str | None = Field(default=None, max_length=100)
    vehicle_model: str | None = Field(default=None, max_length=100)
    registration_number: str | None = Field(default=None, max_length=24)
    preferred_date: date | None = None
    preferred_time: str | None = Field(default=None, max_length=40)

    @field_validator("customer_phone")
    @classmethod
    def validate_phone(cls, value):
        if value == "":
            return None
        if value and not PHONE.fullmatch(value):
            raise ValueError("Phone must be international E.164 format")
        return value

    @field_validator("registration_number")
    @classmethod
    def normalize_registration(cls, value):
        if not value:
            return None
        # Not every valid Indian plate uses the standard state-code pattern (e.g. BH series).
        value = re.sub(r"[\s-]+", "", value.upper())
        if not re.fullmatch(r"[A-Z0-9]{6,20}", value):
            raise ValueError("Invalid registration characters; repeat it with the caller")
        return value

    @field_validator("preferred_date", mode="before")
    @classmethod
    def normalize_blank_date(cls, v):
        return None if v in (None, "", "unknown", "not specified") else v

    @model_validator(mode="after")
    def validate_date(self):
        if self.preferred_date and self.preferred_date < datetime.now(ZoneInfo("Asia/Kolkata")).date():
            raise ValueError("Preferred date is in the past; ask for a future date")
        return self


class OptOutRequest(BaseVoiceToolInput):
    customer_phone: str = Field(min_length=9, max_length=16)

    @field_validator("customer_phone")
    @classmethod
    def validate_phone(cls, value):
        if not PHONE.fullmatch(value):
            raise ValueError("Phone must be international E.164 format")
        return value
