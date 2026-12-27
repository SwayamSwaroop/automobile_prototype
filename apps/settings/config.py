"""Central application settings for the Motorix dealership prototype.

Loads environment-specific settings from the project root and exposes
database URLs for SQLAlchemy and PostgreSQL drivers.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


# automobile_prototype/
ROOT_DIR = Path(__file__).resolve().parents[2]


def _select_env_file() -> str:
    environment = os.getenv(
        "ENVIRONMENT", "development"
    ).strip().lower()

    env_files = {
        "development": ".env_dev",
        "dev": ".env_dev",
        "staging": ".env_stag",
        "stag": ".env_stag",
        "production": ".env_prod",
        "prod": ".env_prod",
    }

    filename = env_files.get(environment, ".env_dev")
    return str(ROOT_DIR / filename)


class Settings(BaseSettings):

    # -----------------------------------------
    # Application
    # -----------------------------------------

    environment: str = "development"
    debug: bool = False

    app_title: str = "Motorix API"
    app_version: str = "0.1.0"
    app_root_path: str = "/api"
    app_name: str = "motorix-api"

    # -----------------------------------------
    # PostgreSQL
    # -----------------------------------------

    postgres_user: Optional[str] = None
    postgres_password: Optional[SecretStr] = None
    postgres_db: Optional[str] = None

    # Must be configured in .env_dev.
    database_url: str = Field(default="", repr=False)

    db_schema: str = "rag_core"

    # -----------------------------------------
    # Media / Storage
    # -----------------------------------------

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

    # -----------------------------------------
    # CORS
    # -----------------------------------------

    cors_allow_origins: str = "*"

    # -----------------------------------------
    # Logging
    # -----------------------------------------

    log_level: str = "INFO"
    log_format: str = "console"
    log_queue_size: int = 10_000
    log_slow_request_threshold_ms: int = 2_000
    log_shutdown_flush_timeout_seconds: float = 3.0
    log_request_body: bool = False
    log_response_body: bool = False

    # -----------------------------------------
    # WhatsApp Cloud API
    # -----------------------------------------

    WA_ACCESS_TOKEN: str = ""
    WA_PHONE_NUMBER_ID: str = ""
    WA_WABA_ID: str = ""
    WA_APP_SECRET: str = ""
    WA_VERIFY_TOKEN: str = ""
    WA_GRAPH_VERSION: str = "v23.0"

    # True: simulation, False: send via Meta
    WA_DRY_RUN: bool = True
    # -----------------------------------------
    # Service Booking / Gateway Binding
    # -----------------------------------------
    booking_admin_api_key: SecretStr

    gateway_bind_token: SecretStr | None = None

    gateway_bind_url: str = (
        "http://127.0.0.1:8080/internal/bind-route"
    )

    service_template_name: str = "motorix_service_reminder_v1"

    # WhatsApp development API authentication
    wa_dev_api_key: Optional[SecretStr] = None

    # -----------------------------------------
    # Service Booking / Gateway Binding
    # -----------------------------------------

    booking_admin_api_key: SecretStr

    gateway_bind_token: SecretStr | None = None

    gateway_bind_url: str = (
        "http://127.0.0.1:8080/internal/bind-route"
    )

    service_template_name: str = "motorix_service_reminder_v1"
    service_template_language: str = "en"
    # -----------------------------------------
    # RAG
    # -----------------------------------------

    rag_enabled: bool = True

    gemini_api_key: Optional[str] = None
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_chat_model: str = "gemini-2.5-flash"

    rag_embedding_dimension: int = Field(
        default=1536, ge=128, le=3072
    )

    rag_top_k: int = Field(
        default=5, ge=1, le=20
    )

    rag_max_chunk_chars: int = Field(
        default=1800, ge=200
    )

    rag_chunk_overlap_chars: int = Field(
        default=200, ge=0
    )

    rag_upload_dir: str = "media/rag/documents"

    rag_max_output_tokens: int = Field(
        default=350, ge=32, le=8192
    )

    rag_cache_enabled: bool = True

    rag_cache_similarity_threshold: float = Field(
        default=0.95, ge=0.5, le=1.0
    )

    # -----------------------------------------
    # Voice Configuration
    # -----------------------------------------

    bolna_api_key: Optional[SecretStr] = None
    bolna_agent_id: str = ""
    bolna_api_base: str = "https://api.bolna.ai"
    bolna_caller_id: str = ""

    bolna_timeout_seconds: float = Field(
        default=15, ge=3, le=60
    )

    voice_rag_module_name: str = "dealership"

    voice_rag_max_question_chars: int = Field(
        default=1500, ge=50, le=6000
    )

    voice_rag_history_turns: int = Field(
        default=2, ge=0, le=5
    )

    voice_outbound_enabled: bool = False
    voice_allowed_test_numbers: str = ""
    voice_callback_requests_enabled: bool = False
    voice_prototype_booking_enabled: bool = False

    voice_sqlite_ledger_path: str = (
        "media/voice_agent/bolna_local.sqlite3"
    )

    voice_default_dealer_id: str = "demo-dealer"
    voice_dealer_name: str = ""
    voice_data_booking_tools_enabled: bool = False

    voice_workshop_hours_verified: bool = False
    voice_workshop_open_time: str = "10:00"
    voice_workshop_close_time: str = "18:00"

    voice_max_call_duration_seconds: int = Field(
        default=300, ge=60, le=3600
    )

    voice_silence_check_after_seconds: int = Field(
        default=20, ge=5, le=120
    )

    voice_silence_hangup_after_seconds: int = Field(
        default=60, ge=15, le=300
    )

    voice_allow_bolna_timer_update: bool = False

    voice_call_hangup_message_en: str = (
        "Thank you for speaking with our dealership. Goodbye."
    )

    voice_call_hangup_message_hi: str = (
        "हमारे डीलरशिप से बात करने के लिए धन्यवाद। नमस्ते।"
    )

    voice_postcall_webhook_secret: Optional[SecretStr] = None
    voice_llm_gateway_key: Optional[SecretStr] = None

    # -----------------------------------------
    # Pydantic Settings Configuration
    # -----------------------------------------

    model_config = SettingsConfigDict(
        env_file=_select_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -----------------------------------------
    # Secret Helpers
    # -----------------------------------------

    @property
    def postgres_password_value(self) -> Optional[str]:
        if self.postgres_password is None:
            return None

        return self.postgres_password.get_secret_value()

    @property
    def aws_secret_access_key_value(self) -> Optional[str]:
        if self.aws_secret_access_key is None:
            return None

        return self.aws_secret_access_key.get_secret_value().strip()

    @property
    def aws_session_token_value(self) -> Optional[str]:
        if self.aws_session_token is None:
            return None

        return self.aws_session_token.get_secret_value().strip()

    @property
    def gemini_api_key_value(self) -> Optional[str]:
        return self.gemini_api_key

    @property
    def bolna_api_key_value(self) -> Optional[str]:
        if self.bolna_api_key is None:
            return None

        return self.bolna_api_key.get_secret_value()

    @property
    def voice_postcall_webhook_secret_value(self) -> Optional[str]:
        if self.voice_postcall_webhook_secret is None:
            return None

        return self.voice_postcall_webhook_secret.get_secret_value()

    @property
    def voice_llm_gateway_key_value(self) -> Optional[str]:
        if self.voice_llm_gateway_key is None:
            return None

        return self.voice_llm_gateway_key.get_secret_value()

    @property
    def permitted_test_numbers(self) -> frozenset[str]:
        return frozenset(
            value.strip()
            for value in self.voice_allowed_test_numbers.split(",")
            if value.strip()
        )

    # -----------------------------------------
    # Database Connection URL Helpers
    # -----------------------------------------

    def _database_url_for(self, drivername: str) -> str:
        """Convert a PostgreSQL URL to a target driver."""

        raw_url = self.database_url.strip()

        if not raw_url:
            raise ValueError(
                "DATABASE_URL is not configured. "
                "Add it to the selected environment file."
            )

        parsed = make_url(raw_url)

        supported = {
            "postgresql",
            "postgresql+asyncpg",
            "postgresql+psycopg2",
            "postgresql+psycopg",
        }

        if parsed.drivername not in supported:
            raise ValueError(
                "DATABASE_URL must be a PostgreSQL connection URL."
            )

        return parsed.set(
            drivername=drivername
        ).render_as_string(hide_password=False)

    @property
    def async_db_url(self) -> str:
        """SQLAlchemy asynchronous engine URL."""

        return self._database_url_for(
            "postgresql+asyncpg"
        )

    @property
    def sync_db_url(self) -> str:
        """SQLAlchemy synchronous engine URL."""

        return self._database_url_for(
            "postgresql+psycopg2"
        )

    @property
    def psycopg2_dsn(self) -> str:
        """Raw connection URL accepted by psycopg2.connect()."""

        return self._database_url_for("postgresql")

    # -----------------------------------------
    # Paths and Media Helpers
    # -----------------------------------------

    def project_file(self, relative_file: str) -> Path:
        path = (ROOT_DIR / relative_file).resolve()

        if not path.is_relative_to(ROOT_DIR):
            raise ValueError(
                "Configured file must be inside the project"
            )

        return path

    @property
    def is_s3_storage(self) -> bool:
        return (
            self.media_storage_backend.strip().lower()
            == "s3"
        )

    @property
    def s3_base_url(self) -> Optional[str]:
        if self.s3_public_base_url:
            return self.s3_public_base_url.rstrip("/")

        if not self.s3_bucket_name:
            return None

        return (
            f"https://{self.s3_bucket_name}"
            f".s3.{self.s3_region}.amazonaws.com"
        )

    @property
    def media_root_path(self) -> Path:
        path = Path(self.media_root)

        if path.is_absolute():
            return path

        return ROOT_DIR / path

    @property
    def cors_origins(self) -> list[str]:
        if self.cors_allow_origins.strip() == "*":
            return ["*"]

        return [
            origin.strip()
            for origin in self.cors_allow_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Backward compatibility with existing imports.
settings = get_settings()