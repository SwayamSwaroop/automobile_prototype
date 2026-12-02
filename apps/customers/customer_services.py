"""Reusable customer CRUD and vehicle lookup over existing voice_core tables.

Customer CRUD is restricted to local development routes; real customer data must
be protected by authenticated RBAC before public deployment. Deletes are soft.
"""

from __future__ import annotations
from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import settings
from apps.customers.customer_models import VoiceCustomer, VoiceVehicle
from apps.dealers.dealer_models import VoiceDealer
from apps.customers.customer_schemas import CustomerCreate, CustomerUpdate


def _customer_view(customer: VoiceCustomer, vehicles: list[VoiceVehicle]) -> dict:
    vehicle_rows = [
        {
            "vehicle_id": v.vehicle_id,
            "model": v.model,
            "registration": v.registration,
            "last_visit": v.last_visit.isoformat() if v.last_visit else None,
            "warranty": v.warranty_status or "unknown",
            "is_verified": v.is_verified,
        }
        for v in sorted(vehicles, key=lambda row: row.vehicle_id)
    ]
    primary = vehicle_rows[0] if len(vehicle_rows) == 1 else None
    return {
        "customer_id": customer.customer_id,
        "customer_name": customer.customer_name,
        "phone_number": customer.mobile_number,
        "points": customer.loyalty_points,
        "is_active": customer.is_active,
        "vehicle": primary,
        "vehicles": vehicle_rows,
        "note": (
            "Select a vehicle_id when multiple vehicles belong to the customer"
            if len(vehicle_rows) > 1
            else None
        ),
    }


async def _dealer(db: AsyncSession) -> VoiceDealer:
    dealer = await db.get(VoiceDealer, settings.voice_default_dealer_id)
    if not dealer or not dealer.is_active:
        raise HTTPException(
            409,
            "Register the local demo dealer using POST /voice-agent/data/dealer first",
        )
    return dealer


async def _customer(
    db: AsyncSession, customer_id: int, *, include_inactive: bool = False
) -> VoiceCustomer:
    record = await db.get(VoiceCustomer, customer_id)
    if (
        not record
        or record.dealer_id != settings.voice_default_dealer_id
        or (not include_inactive and not record.is_active)
    ):
        raise HTTPException(404, "Customer not found in the active demo dealer")
    return record


async def _vehicles(db: AsyncSession, customer_id: int) -> list[VoiceVehicle]:
    return list(
        (
            await db.scalars(
                select(VoiceVehicle)
                .where(
                    VoiceVehicle.customer_id == customer_id,
                    VoiceVehicle.dealer_id == settings.voice_default_dealer_id,
                )
                .order_by(VoiceVehicle.vehicle_id)
            )
        ).all()
    )


async def _check_plate(
    db: AsyncSession, plate: str | None, *, except_vehicle_id: int | None = None
) -> None:
    if plate is None:
        return
    record = await db.scalar(
        select(VoiceVehicle).where(
            VoiceVehicle.dealer_id == settings.voice_default_dealer_id,
            VoiceVehicle.registration == plate,
        )
    )
    if record and record.vehicle_id != except_vehicle_id:
        raise HTTPException(
            409, "Vehicle registration already belongs to another vehicle record"
        )


async def create_customer(db: AsyncSession, payload: CustomerCreate) -> dict:
    dealer = await _dealer(db)
    existing = await db.scalar(
        select(VoiceCustomer).where(
            VoiceCustomer.dealer_id == dealer.dealer_id,
            VoiceCustomer.mobile_number == payload.mobile_number,
        )
    )
    if existing:
        raise HTTPException(
            409,
            "Phone number already exists. Update that customer; restore it if archived.",
        )
    await _check_plate(db, payload.vehicle_registration)
    customer = VoiceCustomer(
        dealer_id=dealer.dealer_id,
        customer_name=payload.customer_name,
        mobile_number=payload.mobile_number,
        loyalty_points=payload.loyalty_points,
        is_active=True,
    )
    db.add(customer)
    try:
        await db.flush()
        if payload.vehicle_model or payload.vehicle_registration:
            db.add(
                VoiceVehicle(
                    dealer_id=dealer.dealer_id,
                    customer_id=customer.customer_id,
                    model=payload.vehicle_model,
                    registration=payload.vehicle_registration,
                    last_visit=payload.last_visit,
                    warranty_status=payload.warranty_status,
                    is_verified=False,
                )
            )
        customer_id = customer.customer_id
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            409, "Duplicate customer or vehicle; review existing records"
        ) from exc
    return await get_customer(db, customer_id)


async def get_customer(db: AsyncSession, customer_id: int) -> dict:
    row = await _customer(db, customer_id, include_inactive=True)
    return _customer_view(row, await _vehicles(db, row.customer_id))


async def list_customers(
    db: AsyncSession, *, limit: int, offset: int, q: str | None, include_inactive: bool
) -> dict:
    await _dealer(db)
    stmt = select(VoiceCustomer).where(
        VoiceCustomer.dealer_id == settings.voice_default_dealer_id
    )
    if not include_inactive:
        stmt = stmt.where(VoiceCustomer.is_active.is_(True))
    if q and q.strip():
        term = q.strip()[:80]
        # Literal search, no SQL wildcards from caller input.
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(
            or_(
                VoiceCustomer.customer_name.ilike(f"%{escaped}%", escape="\\"),
                VoiceCustomer.mobile_number.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    customers = list(
        (
            await db.scalars(
                stmt.order_by(VoiceCustomer.customer_id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    if not customers:
        return {"items": [], "count": 0, "limit": limit, "offset": offset}
    customer_ids = [c.customer_id for c in customers]
    vehicles = (
        await db.scalars(
            select(VoiceVehicle).where(
                VoiceVehicle.dealer_id == settings.voice_default_dealer_id,
                VoiceVehicle.customer_id.in_(customer_ids),
            )
        )
    ).all()
    grouped = defaultdict(list)
    for v in vehicles:
        grouped[v.customer_id].append(v)
    return {
        "items": [_customer_view(c, grouped[c.customer_id]) for c in customers],
        "count": len(customers),
        "limit": limit,
        "offset": offset,
    }


async def update_customer(
    db: AsyncSession, customer_id: int, payload: CustomerUpdate
) -> dict:
    await _dealer(db)
    record = await _customer(db, customer_id, include_inactive=True)
    supplied = payload.model_fields_set
    if not supplied:
        raise HTTPException(422, "No fields provided")
    for f in ("customer_name", "mobile_number", "loyalty_points", "is_active"):
        if f in supplied:
            value = getattr(payload, f)
            if value is None:
                raise HTTPException(422, f"{f} cannot be null")
            setattr(record, f, value)
    vehicle_fields = {
        "vehicle_model",
        "vehicle_registration",
        "last_visit",
        "warranty_status",
    }
    if supplied & vehicle_fields:
        for key in supplied & vehicle_fields:
            if getattr(payload, key) is None:
                raise HTTPException(422, f"{key} cannot be null in this prototype")
        rows = await _vehicles(db, customer_id)
        if payload.vehicle_id is not None:
            selected = next(
                (v for v in rows if v.vehicle_id == payload.vehicle_id), None
            )
            if selected is None:
                raise HTTPException(404, "Vehicle does not belong to this customer")
        elif len(rows) > 1:
            raise HTTPException(
                409, "Customer has multiple vehicles; supply vehicle_id"
            )
        elif rows:
            selected = rows[0]
        else:
            if not (payload.vehicle_model or payload.vehicle_registration):
                raise HTTPException(
                    422,
                    "Supply a vehicle model or registration to create vehicle details",
                )
            selected = VoiceVehicle(
                dealer_id=record.dealer_id,
                customer_id=record.customer_id,
                model=None,
                registration=None,
                is_verified=False,
                warranty_status="unknown",
            )
            db.add(selected)
        if "vehicle_registration" in supplied:
            await _check_plate(
                db, payload.vehicle_registration, except_vehicle_id=selected.vehicle_id
            )
            selected.registration = payload.vehicle_registration
        if "vehicle_model" in supplied:
            selected.model = payload.vehicle_model
        if "last_visit" in supplied:
            selected.last_visit = payload.last_visit
        if "warranty_status" in supplied:
            selected.warranty_status = payload.warranty_status
    elif "vehicle_id" in supplied:
        raise HTTPException(422, "vehicle_id is only meaningful with vehicle fields")
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            409, "Phone number or registration conflicts with another record"
        ) from exc
    return await get_customer(db, customer_id)


async def archive_customer(db: AsyncSession, customer_id: int) -> dict:
    await _dealer(db)
    customer = await _customer(db, customer_id, include_inactive=True)
    already_archived = not customer.is_active
    customer.is_active = False
    await db.commit()
    return {
        "customer_id": customer_id,
        "status": "archived",
        "already_archived": already_archived,
        "note": "Soft delete preserves calls, booking history and audit references; archived customers cannot be called.",
    }
