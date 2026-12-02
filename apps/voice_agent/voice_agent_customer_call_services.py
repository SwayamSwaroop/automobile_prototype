"""Voice-agent orchestration: look up a CRM customer and call via existing Bolna path."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from apps.customers.customer_services import _dealer, _customer, _vehicles
from apps.voice_agent.voice_agent_customer_call_schemas import (
    CustomerOutboundCallRequest,
)
from apps.voice_agent.voice_agent_schemas import OutboundCallRequest, CallResult
from apps.voice_agent.voice_agent_services import place_test_call
from apps.settings.config import settings


async def place_customer_call(
    db: AsyncSession, payload: CustomerOutboundCallRequest
) -> CallResult:
    dealer = await _dealer(db)
    if dealer.agent_id != settings.bolna_agent_id:
        raise HTTPException(409, "Dealer's Bolna agent differs from BOLNA_AGENT_ID")
    customer = await _customer(db, payload.customer_id)
    if not customer.mobile_number:
        raise HTTPException(409, "Customer has no valid mobile number")
    if not payload.consent_confirmed:
        raise HTTPException(
            422, "Confirm permitted calling purpose/consent before placing a call"
        )
    vehicles = await _vehicles(db, payload.customer_id)
    if payload.vehicle_id:
        vehicle = next(
            (v for v in vehicles if v.vehicle_id == payload.vehicle_id), None
        )
        if vehicle is None:
            raise HTTPException(404, "Vehicle not assigned to this customer")
    elif len(vehicles) == 1:
        vehicle = vehicles[0]
    elif len(vehicles) > 1:
        raise HTTPException(
            409, "Choose vehicle_id for a customer with multiple vehicles"
        )
    else:
        vehicle = None
    # Keep v10's original phone-based outbound schema/API and allowlist checks.
    provider_purpose = (
        "support" if payload.purpose == "insurance_renewal" else payload.purpose
    )
    existing_request = OutboundCallRequest(
        request_id=payload.request_id,
        recipient_phone_number=customer.mobile_number,
        customer_name=customer.customer_name or "Customer",
        purpose=provider_purpose,
        consent_confirmed=True,
    )
    context = {
        "customer_id": str(customer.customer_id),
        "customer_known": "true" if bool(customer.customer_name) else "false",
        "customer_name": customer.customer_name or "Customer",
        "customer_phone": customer.mobile_number,
        "dealer_name": dealer.name,
        "call_purpose": payload.purpose,
    }
    if vehicle:
        if vehicle.model:
            context["vehicle_model"] = vehicle.model
        if vehicle.registration and vehicle.is_verified:
            context["vehicle_registration"] = vehicle.registration
    return await place_test_call(existing_request, customer_context=context)
