"""Temporary scoped service credentials, matching existing chatbot auth pattern."""
from functools import lru_cache
from secrets import compare_digest
from typing import Literal
from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from apps.settings.config import _select_env_file
from apps.shared.exceptions import UnauthorizedError, AppError, ForbiddenError


class Principal(BaseModel):
    dealer_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,64}$')
    user_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,64}$')
    role: Literal['manager','advisor','technician','painter','surveyor','accounts','support']
    token: SecretStr


class AgentSettings(BaseSettings):
    wa_agent_principals: list[Principal] = Field(default_factory=list)
    wa_agent_dealer_id: str = ''
    wa_agent_enabled: bool = False
    wa_agent_mock_ai: bool = True
    wa_agent_auto_reply: bool = False
    wa_agent_photo_dir: str = 'private_whatsapp_photos'
    wa_agent_max_auto_per_day: int = Field(default=10,ge=1,le=50)
    model_config = SettingsConfigDict(env_file=_select_env_file(), extra='ignore')

    @model_validator(mode='after')
    def validate_tokens(self):
        tokens = [p.token.get_secret_value() for p in self.wa_agent_principals]
        ids = [(p.dealer_id,p.user_id) for p in self.wa_agent_principals]
        if any(p.user_id in {'ai','webhook','customer'} for p in self.wa_agent_principals):
            raise ValueError('Reserved user identity')
        if any(len(t)<32 or not t.isascii() for t in tokens) or len(set(tokens)) != len(tokens) or len(set(ids)) != len(ids):
            raise ValueError('Use unique principal identities and unique ASCII tokens >=32 characters')
        return self


@lru_cache
def agent_settings():
    return AgentSettings()


bearer = HTTPBearer(auto_error=False, scheme_name='WhatsAppAgentToken')


def principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    try:
        cfg = agent_settings()
    except ValueError:
        raise AppError('WhatsApp agent credentials misconfigured', status_code=503) from None
    if not cfg.wa_agent_principals:
        raise AppError('WhatsApp agent principals not configured', status_code=503)
    if credentials and credentials.credentials.isascii():
        for p in cfg.wa_agent_principals:
            if compare_digest(credentials.credentials,p.token.get_secret_value()):
                return p
    raise UnauthorizedError('Valid WhatsApp agent bearer token required')


def require_manager(p: Principal):
    if p.role != 'manager':
        raise ForbiddenError('Manager permission required')
