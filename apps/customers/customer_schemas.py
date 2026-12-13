"""Customer directory schemas independent of voice call orchestration."""

from __future__ import annotations
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from apps.shared.customer_validation import indian_e164, registration

WarrantyStatus = Literal["active", "expired", "unknown","extended"]


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    customer_name: str = Field(min_length=2, max_length=160)
    mobile_number: str
    loyalty_points: int = Field(default=0, ge=0, le=10_000_000)
    vehicle_model: str | None = Field(default=None, min_length=2, max_length=120)
    vehicle_registration: str | None = None
    last_visit: date | None = None
    warranty_status: WarrantyStatus = "unknown"

    @field_validator("mobile_number")
    @classmethod
    def valid_mobile(cls, value: str) -> str:
        return indian_e164(value)

    @field_validator("vehicle_registration")
    @classmethod
    def valid_plate(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        plate = registration(value)
        if not plate:
            raise ValueError("Invalid Indian vehicle registration; e.g. OD14AB1234")
        return plate

    @field_validator("last_visit")
    @classmethod
    def valid_visit(cls, value: date | None) -> date | None:
        if value and value > datetime.now(ZoneInfo("Asia/Kolkata")).date():
            raise ValueError("Last visit cannot be in the future")
        return value

    @model_validator(mode="after")
    def validate_vehicle(self):
        if (self.last_visit or self.warranty_status != "unknown") and not (
            self.vehicle_model or self.vehicle_registration
        ):
            raise ValueError(
                "Provide vehicle_model or vehicle_registration when setting vehicle-specific data"
            )
        return self


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    customer_name: str | None = Field(default=None, min_length=2, max_length=160)
    mobile_number: str | None = None
    loyalty_points: int | None = Field(default=None, ge=0, le=10_000_000)
    is_active: bool | None = None
    vehicle_id: int | None = Field(default=None, gt=0)
    vehicle_model: str | None = Field(default=None, min_length=2, max_length=120)
    vehicle_registration: str | None = None
    last_visit: date | None = None
    warranty_status: WarrantyStatus | None = None

    @field_validator("mobile_number")
    @classmethod
    def valid_mobile(cls, value: str | None) -> str | None:
        return indian_e164(value) if value is not None else None

    @field_validator("vehicle_registration")
    @classmethod
    def valid_plate(cls, value: str | None) -> str | None:
        if value is None:
            return None
        plate = registration(value)
        if not plate:
            raise ValueError("Invalid Indian vehicle registration; e.g. OD14AB1234")
        return plate

    @field_validator("last_visit")
    @classmethod
    def valid_visit(cls, value: date | None) -> date | None:
        return CustomerCreate.valid_visit(value)
