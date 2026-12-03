"""Input/output contracts for dealer-initiated service reminder API."""
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class SendServiceReminder(BaseModel):
    dealer_id: str = Field(min_length=1, max_length=64)
    customer_id: int = Field(ge=1)
    vehicle_id: int = Field(ge=1)
    request_key: str = Field(min_length=8, max_length=128)
    # Prototype guard only; caller must verify documented opt-in outside this API.
    consent_confirmed: bool


class ReminderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dealer_id: str
    customer_id: int
    vehicle_id: int
    customer_phone: str
    request_key: str
    template_name: str
    wa_message_id: str | None
    status: str
    created_at: datetime


class ReminderList(BaseModel):
    items: list[ReminderRead]
    total: int
