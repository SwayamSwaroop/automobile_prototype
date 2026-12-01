"""Existing FastAPI application, with RAG and Bolna voice-agent integration added."""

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
# The RAG router filename wasn't included in the pasted code; both common names supported.
try:
    from apps.rag.rag_router import router as rag_router
except ModuleNotFoundError as exc:
    if exc.name != "apps.rag.rag_routes":
        raise
    from apps.rag.rag_router import router as rag_router
from apps.voice_agent.voice_agent_routes import router as voice_agent_router
from apps.voice_agent.voice_agent_booking_routes import router as voice_agent_llm_router

from apps.whatsapp_module.whatsapp_routers import (
    WebhookRouter,
    WhatsAppRouter,
)

settings = get_settings()
logging_runtime = configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Keep the existing lifecycle and add the RAG service expected by its routes."""
    """Manage resources without creating database tables."""

    logging_runtime.start()
    logger.info("Application starting", extra={"event": "APPLICATION_STARTING", "category": "SYSTEM"})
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
        await rag_service.load()  # It handles an unavailable DB/key without crashing HTTP startup.
        logger.info("Application started", extra={"event": "APPLICATION_STARTED", "category": "SYSTEM"})
        yield

    finally:
        logger.info("Application shutting down", extra={"event": "APPLICATION_SHUTTING_DOWN", "category": "SYSTEM"})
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
            logger.info("Database engine disposed", extra={"event": "DATABASE_ENGINE_DISPOSED", "category": "SYSTEM"})

            logger.info(
                "Database engine disposed",
                extra={
                    "event": "DATABASE_ENGINE_DISPOSED",
                    "category": "SYSTEM",
                },
            )

        except Exception:
            logger.exception("Shutdown resource cleanup failed")
            logger.exception(
                "Database engine failed to dispose cleanly",
                extra={
                    "event": "DATABASE_ENGINE_DISPOSE_FAILED",
                    "category": "SYSTEM",
                },
            )

        finally:
            logger.info("Application shutdown complete", extra={"event": "APPLICATION_SHUTDOWN_COMPLETE", "category": "SYSTEM"})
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
app.mount(settings.public_media_prefix, StaticFiles(directory=str(media_root)), name="media")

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


# Existing RAG endpoints and new voice control/preview endpoints.
app.include_router(rag_router)
app.include_router(voice_agent_router)
app.include_router(voice_agent_llm_router)
app.include_router(WebhookRouter)
if settings.debug:
    app.include_router(WhatsAppRouter)
