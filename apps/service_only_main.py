
"""Motorix service-only FastAPI entry point."""

from fastapi import FastAPI

# ----------------------------------------------
# IMPORTANT: Register database models first
# ----------------------------------------------
# Imports the SQLAlchemy model aggregation module.
# This must register Dealer, Customer, Vehicle,
# WhatsApp and Service Booking ORM models.
from apps.settings.databases import base as _db_models  # noqa: F401


# ----------------------------------------------
# Existing WhatsApp webhook
# ----------------------------------------------
from apps.whatsapp_module.whatsapp_routers import (
    WebhookRouter,
)


# ----------------------------------------------
# Service Booking APIs
# ----------------------------------------------
from apps.service_booking_module.booking_routers import (
    BookingRouter,
)

from apps.service_booking_module.reminder_routers import (
    ReminderRouter,
)


# ----------------------------------------------
# FastAPI Application
# ----------------------------------------------
app = FastAPI(
    title="Motorix WhatsApp Service API",
    version="1.0.0",
)


# ----------------------------------------------
# Register Routers
# ----------------------------------------------
app.include_router(WebhookRouter)
app.include_router(ReminderRouter)
app.include_router(BookingRouter)


@app.get("/health")
async def health():
    return {"status": "ok"}
