"""Independent local customer directory; calling routes live in voice_agent.

This is intentionally NOT publicly exposed. Add proper application RBAC before
any production use; the user's existing app auth is the future integration point.
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.databases.postgres_db_connection import get_db
from apps.customers.customer_schemas import CustomerCreate, CustomerUpdate
from apps.customers.customer_services import (
    create_customer,
    list_customers,
    get_customer,
    update_customer,
    archive_customer,
)
from apps.shared.dev_only import local_only

router = APIRouter(tags=["Customers"], dependencies=[Depends(local_only)])


@router.post("", status_code=201, summary="Create a customer and optional vehicle")
async def create_customer_api(
    payload: CustomerCreate, db: AsyncSession = Depends(get_db)
):
    return await create_customer(db, payload)


@router.get("", summary="List/search customers for dealer dashboard")
async def list_customer_api(
    limit: int = Query(100, ge=1, le=250),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, max_length=80),
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
):
    return await list_customers(
        db, limit=limit, offset=offset, q=q, include_inactive=include_inactive
    )


@router.get("/{customer_id}", summary="Get customer, points, and vehicle details")
async def get_customer_api(customer_id: int, db: AsyncSession = Depends(get_db)):
    return await get_customer(db, customer_id)


@router.patch("/{customer_id}", summary="Edit customer and selected vehicle")
async def update_customer_api(
    customer_id: int, payload: CustomerUpdate, db: AsyncSession = Depends(get_db)
):
    return await update_customer(db, customer_id, payload)


@router.delete(
    "/{customer_id}", summary="Archive customer without destroying call/booking history"
)
async def delete_customer_api(customer_id: int, db: AsyncSession = Depends(get_db)):
    return await archive_customer(db, customer_id)
