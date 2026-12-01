"""Core settings shared with parent portal, with school-specific service defaults.

Includes WhatsApp Cloud API settings for the dealership prototype.
"""
"""Existing shared settings preserved; only RAG and voice-agent settings added.

The environment selector and database/media/logging settings remain compatible
with the user's original FastAPI application.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


def _select_env_file() -> str:
    raw_env = os.getenv("ENVIRONMENT", "development").lower()
    mapping = {"development": ".env_dev", "dev": ".env_dev",
               "staging": ".env_stag", "stag": ".env_stag",
               "production": ".env_prod", "prod": ".env_prod"}
    return str(ROOT_DIR / mapping.get(raw_env, ".env_dev"))


class Settings(BaseSettings):
    # EXISTING core settings — unchanged defaults
    environment: str = "development"
    debug: bool = False
    app_title: str = "School MenteeZ Core"
    app_version: str = "0.1.0"
    app_root_path: str = "/api"
    postgres_user: Optional[str] = None
    postgres_password: Optional[SecretStr] = None
    postgres_db: Optional[str] = None
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/school_menteez_db"
    db_schema: str = "app_core"
    media_root: str = "media"
    public_media_prefix: str = "/media"
    media_storage_backend: str = "local"
    s3_bucket_name: Optional[str] = None
    s3_region: str = "ap-south-1"
    s3_key_prefix: str = "media"
    s3_public_base_url: Optional[str] = None
    aws_region: str = "ap-south-1"
    aws_access_key_id: Optional[str] = None
    aws_secret_access_key: Optional[SecretStr] = None
    aws_session_token: Optional[SecretStr] = None
    cors_allow_origins: str = "*"
    app_name: str = "school-menteez-api"
    log_level: str = "INFO"
    log_format: str = "console"
    log_queue_size: int = 10_000
    log_slow_request_threshold_ms: int = 2_000
    log_shutdown_flush_timeout_seconds: float = 3.0
    log_request_body: bool = False
    log_response_body: bool = False

    # WhatsApp Cloud API. Uppercase field names are required by the copied
    # whatsapp_client.py and whatsapp_services.py modules.
    WA_ACCESS_TOKEN: str = ""
    WA_PHONE_NUMBER_ID: str = ""
    WA_WABA_ID: str = ""
    WA_APP_SECRET: str = ""
    WA_VERIFY_TOKEN: str = ""
    WA_GRAPH_VERSION: str = "v23.0"
    # True = simulate sending; False = send real messages via Meta.
    WA_DRY_RUN: bool = True

    # EXISTING RAG fields used by the user's apps.rag modules.
    rag_enabled: bool = True
    gemini_api_key: Optional[str] = None
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_chat_model: str = "gemini-2.5-flash"
    rag_embedding_dimension: int = Field(default=1536, ge=128, le=3072)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_max_chunk_chars: int = Field(default=1800, ge=200)
    rag_chunk_overlap_chars: int = Field(default=200, ge=0)
    rag_upload_dir: str = "media/rag/documents"
    rag_max_output_tokens: int = Field(default=350, ge=32, le=8192)
    rag_cache_enabled: bool = True
    rag_cache_similarity_threshold: float = Field(default=0.95, ge=0.5, le=1.0)

    # Bolna voice orchestration; Vobiz telephony is attached in Bolna console.
    bolna_api_key: Optional[SecretStr] = None
    bolna_agent_id: str = ""
    bolna_api_base: str = "https://api.bolna.ai"
    bolna_caller_id: str = ""       # Your provisioned +91 number (optional)
    bolna_timeout_seconds: float = Field(default=15, ge=3, le=60)

    # In-process Gemini+pgvector RAG for one dealership/module only.
    voice_rag_module_name: str = "dealership"
    voice_rag_max_question_chars: int = Field(default=1500, ge=50, le=6000)
    voice_rag_history_turns: int = Field(default=2, ge=0, le=5)

    # Inbound/outbound and callbacks. Test-number-only until provider/compliance approval.
    voice_outbound_enabled: bool = False
    voice_allowed_test_numbers: str = ""
    voice_callback_requests_enabled: bool = False
    voice_prototype_booking_enabled: bool = False
    voice_sqlite_ledger_path: str = "media/voice_agent/bolna_local.sqlite3"

    model_config = SettingsConfigDict(
        env_file=_select_env_file(), env_file_encoding="utf-8",
        extra="ignore", case_sensitive=False,
    )

    @property
    def postgres_password_value(self) -> Optional[str]:
        return self.postgres_password.get_secret_value() if self.postgres_password else None

    @property
    def aws_secret_access_key_value(self) -> Optional[str]:
        return self.aws_secret_access_key.get_secret_value().strip() if self.aws_secret_access_key else None

    @property
    def aws_session_token_value(self) -> Optional[str]:
        return self.aws_session_token.get_secret_value().strip() if self.aws_session_token else None

    @property
    def gemini_api_key_value(self) -> Optional[str]:
        return self.gemini_api_key

    @property
    def bolna_api_key_value(self) -> Optional[str]:
        return self.bolna_api_key.get_secret_value() if self.bolna_api_key else None

    @property
    def permitted_test_numbers(self) -> frozenset[str]:
        return frozenset(x.strip() for x in self.voice_allowed_test_numbers.split(",") if x.strip())

    def project_file(self, relative_file: str) -> Path:
        path = (ROOT_DIR / relative_file).resolve()
        if not path.is_relative_to(ROOT_DIR):
            raise ValueError("Configured file must be inside project")
        return path

    @property
    def is_s3_storage(self) -> bool:
        return self.media_storage_backend.strip().lower() == "s3"

    @property
    def s3_base_url(self) -> Optional[str]:
        if self.s3_public_base_url:
            return self.s3_public_base_url.rstrip("/")
        if not self.s3_bucket_name:
            return None
        return f"https://{self.s3_bucket_name}.s3.{self.s3_region}.amazonaws.com"

    @property
    def media_root_path(self) -> Path:
        media_root = Path(self.media_root)
        return media_root if media_root.is_absolute() else ROOT_DIR / media_root

    @property
    def cors_origins(self) -> list[str]:
        if self.cors_allow_origins.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    @property
    def async_db_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgresql+asyncpg://"):
            return url
        if url.startswith("postgresql+psycopg2://"):
            return url.replace("postgresql+psycopg2://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def sync_db_url(self) -> str:
        return self.async_db_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Compatibility with existing `from apps.settings.config import settings`
settings = get_settings()
