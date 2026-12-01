"""Protected read-only dashboard APIs for inspecting demo business requests."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import get_settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.dealership_module.dealership_models import DealershipRequest
from apps.voice_module.voice_routers import require_voice_admin

DealershipRouter = APIRouter(prefix="/dealership", tags=["Dealership requests"])


def _mask(phone: str | None) -> str | None:
    return "***" + phone[-4:] if phone else None


@DealershipRouter.get("/requests", dependencies=[Depends(require_voice_admin)])
async def list_requests(
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (await db.execute(
        select(DealershipRequest)
        .where(DealershipRequest.dealership_id == get_settings().voice_dealership_id)
        .order_by(DealershipRequest.created_at.desc())
        .limit(limit)
    )).scalars().all()
    return {"items": [
        {"id": r.id, "request_type": r.request_type, "status": r.status,
         "call_sid": r.external_call_id, "customer_phone_masked": _mask(r.customer_phone),
         "vehicle_model": r.vehicle_model,
         "preferred_date": r.preferred_date.isoformat() if r.preferred_date else None,
         "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]}
