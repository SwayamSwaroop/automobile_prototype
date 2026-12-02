"""Customer-ID outbound calling is a voice-agent action, not customer CRUD."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from apps.settings.databases.postgres_db_connection import get_db
from apps.shared.dev_only import local_only
from apps.voice_agent.voice_agent_customer_call_schemas import (
    CustomerOutboundCallRequest,
)
from apps.voice_agent.voice_agent_customer_call_services import place_customer_call
from apps.voice_agent.voice_agent_schemas import CallResult

router = APIRouter(
    prefix="/voice-agent/calls",
    tags=["Voice Agent"],
    dependencies=[Depends(local_only)],
)


@router.post(
    "/outbound/customer",
    response_model=CallResult,
    status_code=202,
    summary="NEW: call an existing customer by ID with personalised Bolna context",
)
async def outbound_customer_api(
    payload: CustomerOutboundCallRequest, db: AsyncSession = Depends(get_db)
):
    return await place_customer_call(db, payload)
