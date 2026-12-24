from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class KnowledgeItem(InputModel):
    source_key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1800)


class KnowledgeSnapshot(InputModel):
    as_of: date
    dataset_type: Literal["DEMO", "SNAPSHOT"] = "SNAPSHOT"
    items: list[KnowledgeItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_sources(self):
        if len({item.source_key for item in self.items}) != len(self.items):
            raise ValueError("Duplicate source_key")
        return self


class AskRequest(InputModel):
    question: str = Field(min_length=1, max_length=1500)
    session_id: UUID | None = None
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"


class ChatSessionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatTurnData(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    session_id: UUID
    sequence: int
    question: str
    answer: str
    language: str
    sources: list[dict]
    token_usage: dict
    model: str | None
    created_at: datetime
