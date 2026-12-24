"""Prototype service credentials scoped to one dealership and one chat owner."""
from functools import lru_cache
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from apps.settings.config import _select_env_file
from apps.shared.exceptions import AppError, UnauthorizedError, ForbiddenError


class Principal(BaseModel):
    dealer_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    user_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    token: SecretStr
    can_ingest: bool = False


class ChatbotSettings(BaseSettings):
    business_chatbot_principals: list[Principal] = Field(default_factory=list)
    model_config = SettingsConfigDict(env_file=_select_env_file(), extra="ignore", env_file_encoding="utf-8")

    @model_validator(mode="after")
    def validate_credentials(self):
        tokens = [p.token.get_secret_value() for p in self.business_chatbot_principals]
        if any(len(t) < 32 or not t.isascii() for t in tokens) or len(set(tokens)) != len(tokens):
            raise ValueError("Use distinct ASCII chatbot tokens of at least 32 characters")
        return self


@lru_cache
def chatbot_settings() -> ChatbotSettings:
    return ChatbotSettings()


bearer = HTTPBearer(auto_error=False, scheme_name="BusinessChatbotToken")


def get_principal(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Principal:
    try:
        principals = chatbot_settings().business_chatbot_principals
    except ValueError:
        raise AppError("Chatbot credentials are misconfigured", status_code=503, code="CHATBOT_CONFIG_ERROR") from None
    if not principals:
        raise AppError("Chatbot credentials are not configured", status_code=503, code="CHATBOT_CONFIG_ERROR")
    if credentials is None or not credentials.credentials.isascii():
        raise UnauthorizedError("Valid chatbot bearer token required")
    for principal in principals:
        if compare_digest(credentials.credentials, principal.token.get_secret_value()):
            return principal
    raise UnauthorizedError("Valid chatbot bearer token required")


def require_ingest(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
    if not principal.can_ingest:
        raise ForbiddenError("Knowledge ingestion is not permitted")
    return principal
