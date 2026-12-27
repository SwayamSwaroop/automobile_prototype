"""Read-only service booking API for dealership frontend backend."""
from apps.settings.databases.postgres_db_connection import get_db
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.service_booking_module.booking_models import ServiceBookingRequest
from apps.service_booking_module.booking_schemas import BookingList, BookingRead
from apps.service_booking_module.security import require_admin_key

BookingRouter = APIRouter(prefix="/api/service-bookings", tags=["Service bookings"], dependencies=[Depends(require_admin_key)])


@BookingRouter.get("", response_model=BookingList)
async def list_service_bookings(
    dealer_id: str = Query(min_length=1, max_length=64),
    status: str | None = Query(None, max_length=32),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    filters = [ServiceBookingRequest.dealer_id == dealer_id]
    if status:
        filters.append(ServiceBookingRequest.status == status)
    total = await db.scalar(select(func.count(ServiceBookingRequest.id)).where(*filters))
    records = await db.scalars(select(ServiceBookingRequest).where(*filters)
                               .order_by(ServiceBookingRequest.id.desc()).limit(limit).offset(offset))
    return BookingList(items=list(records.all()), total=total or 0, limit=limit, offset=offset)


@BookingRouter.get("/{booking_id}", response_model=BookingRead)
async def get_service_booking(
    booking_id: int,
    dealer_id: str = Query(min_length=1, max_length=64),
    db: AsyncSession = Depends(get_db),
):
    record = await db.scalar(select(ServiceBookingRequest).where(
        ServiceBookingRequest.id == booking_id,
        ServiceBookingRequest.dealer_id == dealer_id,
    ))
    if record is None:
        raise HTTPException(404, "Service booking not found")
    return record
