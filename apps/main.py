"""Existing FastAPI application, with RAG and Bolna voice-agent integration added."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles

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

settings = get_settings()
logging_runtime = configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Keep the existing lifecycle and add the RAG service expected by its routes."""
    logging_runtime.start()
    logger.info("Application starting", extra={"event": "APPLICATION_STARTING", "category": "SYSTEM"})
    rag_service = RagService(settings)
    app.state.rag_service = rag_service
    try:
        await rag_service.load()  # It handles an unavailable DB/key without crashing HTTP startup.
        logger.info("Application started", extra={"event": "APPLICATION_STARTED", "category": "SYSTEM"})
        yield
    finally:
        logger.info("Application shutting down", extra={"event": "APPLICATION_SHUTTING_DOWN", "category": "SYSTEM"})
        try:
            await rag_service.close()
            await async_engine.dispose()
            logger.info("Database engine disposed", extra={"event": "DATABASE_ENGINE_DISPOSED", "category": "SYSTEM"})
        except Exception:
            logger.exception("Shutdown resource cleanup failed")
        finally:
            logger.info("Application shutdown complete", extra={"event": "APPLICATION_SHUTDOWN_COMPLETE", "category": "SYSTEM"})
            logging_runtime.stop()


app = FastAPI(
    title=settings.app_title,
    version=settings.app_version,
    root_path=settings.app_root_path,
    debug=settings.debug,
    lifespan=lifespan,
)
register_exception_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestLoggingMiddleware)

media_root = settings.media_root_path
media_root.mkdir(parents=True, exist_ok=True)
app.mount(settings.public_media_prefix, StaticFiles(directory=str(media_root)), name="media")

@app.get("/health", tags=["Health"], summary="Application liveness")
async def health_check() -> dict:
    return {
        "message": "success",
        "data": {
            "status": "ok",
            "service": settings.app_title,
            "environment": settings.environment,
            "debug": settings.debug,
        },
        "code": "OK",
    }


# Existing RAG endpoints and new voice control/preview endpoints.
app.include_router(rag_router)
app.include_router(voice_agent_router)
app.include_router(voice_agent_llm_router)