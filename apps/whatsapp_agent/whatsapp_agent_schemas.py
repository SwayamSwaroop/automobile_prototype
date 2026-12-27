from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class GroupCreate(Input):
    title: str = Field(min_length=1,max_length=200)
    job_ref: str = Field(min_length=1,max_length=100)
    outlet_ref: str = Field(min_length=1,max_length=100)
    promised_date: date | None = None
    member_ids: list[str] = Field(default_factory=list,max_length=30)


class ChatCreate(Input):
    phone: str = Field(min_length=8,max_length=32)
    title: str = Field(min_length=1,max_length=200)
    member_ids: list[str] = Field(default_factory=list,max_length=30)


class MemberInput(Input):
    user_id: str = Field(min_length=1,max_length=64)


class MessageInput(Input):
    text: str = Field(min_length=1,max_length=4096)
    request_key: str = Field(min_length=8,max_length=100)


class ModeInput(Input):
    mode: Literal['human','auto']


class GroupUpdate(Input):
    promised_date: date | None = None
    status: Literal['open','closed'] = 'open'


Category = Literal['sales','service','body_shop','insurance','complaint','billing','other']


class RequestInput(Input):
    category: Category
    details: str = Field(min_length=1,max_length=2000)
    assigned_to: str | None = Field(default=None,max_length=64)


class RequestUpdate(Input):
    status: Literal['new','in_progress','completed','cancelled']


class Suggestion(BaseModel):
    reply: str = Field(max_length=4096)
    category: Category
    request_details: str | None = Field(default=None,max_length=2000)
    handoff: bool = False
