"""Voice-specific intent to initiate an outbound call for an existing customer."""

from uuid import UUID
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

CallPurpose = Literal[
    "test", "service_reminder", "service_followup", "support", "insurance_renewal"
]


class CustomerOutboundCallRequest(BaseModel):
    """One consented call to an existing DB customer, not a supplied phone number."""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    customer_id: int = Field(gt=0)
    vehicle_id: int | None = Field(default=None, gt=0)
    purpose: CallPurpose = "test"
    consent_confirmed: bool
