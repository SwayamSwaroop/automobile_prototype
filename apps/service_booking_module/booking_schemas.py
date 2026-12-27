"""API schemas match the V4 booking migration exactly."""
from datetime import date, datetime, time
from pydantic import BaseModel, ConfigDict


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dealer_id: str
    customer_id: int
    vehicle_id: int
    reminder_id: int
    customer_phone: str
    vehicle_model: str
    registration_number: str
    preferred_date: date
    preferred_time: time
    status: str
    source_message_id: str
    created_at: datetime


class BookingList(BaseModel):
    items: list[BookingRead]
    total: int
    limit: int
    offset: int
