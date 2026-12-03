"""Dealer POST/GET reminder APIs; scoped by supplied dealer_id (prototype only)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.service_booking_module.booking_models import ServiceReminder
from apps.service_booking_module.reminder_schemas import ReminderList, ReminderRead, SendServiceReminder
from apps.service_booking_module.reminder_services import send_dealer_reminder
from apps.service_booking_module.security import require_admin_key
from apps.settings.databases.postgres_db_connection import get_db

ReminderRouter = APIRouter(
    prefix="/api/service-reminders", tags=["Service reminders"],
    dependencies=[Depends(require_admin_key)],
)


@ReminderRouter.post("/send", response_model=ReminderRead)
async def send_service_reminder(body: SendServiceReminder, db: AsyncSession = Depends(get_db)):
    return await send_dealer_reminder(db, body)


@ReminderRouter.get("", response_model=ReminderList)
async def get_service_reminders(
    dealer_id: str = Query(min_length=1, max_length=64),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    total = await db.scalar(select(func.count(ServiceReminder.id)).where(ServiceReminder.dealer_id == dealer_id))
    records = await db.scalars(select(ServiceReminder).where(
        ServiceReminder.dealer_id == dealer_id,
    ).order_by(ServiceReminder.id.desc()).limit(limit))
    return ReminderList(items=list(records.all()), total=total or 0)
