"""FastAPI entry point for the Automobile Dealership prototype."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from apps.app_logging.logging_middleware import RequestLoggingMiddleware
from apps.app_logging.logging_setup import configure_logging
from apps.settings.config import get_settings
from apps.settings.databases.postgres_db_connection import async_engine
from apps.shared.exceptions import register_exception_handlers

# Existing RAG, loaded once per FastAPI process.
from apps.rag.rag_services import RagService

try:
    from apps.rag.rag_router import router as rag_router
except ModuleNotFoundError as exc:
    if exc.name != "apps.rag.rag_routes":
        raise
    from apps.rag.rag_router import router as rag_router

from apps.voice_agent.voice_agent_routes import router as voice_agent_router
from apps.voice_agent.voice_agent_booking_routes import router as voice_booking_router

from apps.voice_agent.voice_agent_data_routes import (
    router as voice_data_router,
    tool_router as voice_tools_router,
)

from apps.customers.customer_routes import router as voice_customer_router

from apps.voice_agent.voice_agent_customer_call_routes import (
    router as voice_customer_call_router,
)

from apps.voice_agent.voice_agent_scope_gateway import (
    router as voice_scope_gateway_router,
)

from apps.whatsapp_module.whatsapp_routers import (
    WebhookRouter,
    WhatsAppRouter,
)

# Service reminder and booking API routers
from apps.service_booking_module.booking_routers import BookingRouter
from apps.service_booking_module.reminder_routers import ReminderRouter

# Motorix owner business chatbot
from apps.business_chatbot.business_chatbot_router import (
    router as business_chatbot_router,
)

# Dealership WhatsApp inbox and internal body-shop collaboration
from apps.whatsapp_agent.whatsapp_agent_routers import (
    router as whatsapp_agent_router,
)


settings = get_settings()
logging_runtime = configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage resources without creating database tables."""

    logging_runtime.start()
    rag_service = RagService(settings)
    app.state.rag_service = rag_service

    logger.info(
        "Automobile Dealership API starting",
        extra={
            "event": "APPLICATION_STARTING",
            "category": "SYSTEM",
        },
    )

    try:
        await rag_service.load()

        logger.info(
            "Application started",
            extra={
                "event": "APPLICATION_STARTED",
                "category": "SYSTEM",
            },
        )

        yield

    finally:
        logger.info(
            "Automobile Dealership API shutting down",
            extra={
                "event": "APPLICATION_SHUTTING_DOWN",
                "category": "SYSTEM",
            },
        )

        try:
            await rag_service.close()
            await async_engine.dispose()

            logger.info(
                "Database engine disposed",
                extra={
                    "event": "DATABASE_ENGINE_DISPOSED",
                    "category": "SYSTEM",
                },
            )

        except Exception:
            logger.exception(
                "Database engine failed to dispose cleanly",
                extra={
                    "event": "DATABASE_ENGINE_DISPOSE_FAILED",
                    "category": "SYSTEM",
                },
            )

        finally:
            logger.info(
                "Automobile Dealership API shutdown complete",
                extra={
                    "event": "APPLICATION_SHUTDOWN_COMPLETE",
                    "category": "SYSTEM",
                },
            )

            logging_runtime.stop()


app = FastAPI(
    title=settings.app_title,
    version=settings.app_version,
    debug=settings.debug,
    root_path=settings.app_root_path,
    lifespan=lifespan,
)

# Centralized exception handlers
register_exception_handlers(app)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials="*" not in settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Existing application logging middleware
app.add_middleware(RequestLoggingMiddleware)

# Media storage
media_root = settings.media_root_path
media_root.mkdir(parents=True, exist_ok=True)

app.mount(
    settings.public_media_prefix,
    StaticFiles(directory=str(media_root)),
    name="media",
)


@app.get(
    "/health",
    tags=["Health"],
    summary="Application liveness",
)
async def health_check() -> dict:
    """Check application liveness without querying PostgreSQL."""

    return {
        "message": "success",
        "data": {
            "status": "ok",
            "service": settings.app_title,
            "environment": settings.environment,
        },
        "code": "OK",
    }


# --------------------------------------------------
# Existing application routers
# --------------------------------------------------

app.include_router(rag_router)
app.include_router(voice_agent_router)
app.include_router(voice_booking_router)
app.include_router(voice_data_router)
app.include_router(voice_tools_router)

app.include_router(
    voice_customer_router,
    prefix="/customers",
)

# Legacy v11 endpoint URLs remain functional for clients
# already using them.
app.include_router(
    voice_customer_router,
    prefix="/voice-agent/customers",
    include_in_schema=False,
)

app.include_router(voice_customer_call_router)
app.include_router(voice_scope_gateway_router)

# --------------------------------------------------
# Existing WhatsApp webhook and development APIs
# --------------------------------------------------

app.include_router(WebhookRouter)

if settings.debug:
    app.include_router(WhatsAppRouter)

# --------------------------------------------------
# Motorix business chatbot
# --------------------------------------------------

app.include_router(business_chatbot_router)

# --------------------------------------------------
# WhatsApp agent and body-shop collaboration
# --------------------------------------------------

app.include_router(whatsapp_agent_router)

# --------------------------------------------------
# Service reminder and booking APIs
# --------------------------------------------------

app.include_router(ReminderRouter)
app.include_router(BookingRouter)