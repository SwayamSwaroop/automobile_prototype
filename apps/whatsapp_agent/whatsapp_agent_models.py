"""Dealer-scoped shared inbox and internal body-shop collaboration."""
from uuid import uuid4
from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey, UniqueConstraint, Index, JSON, Boolean, CheckConstraint
from apps.settings.databases.base_class import Base
from apps.shared.utils import utcnow


def uid():
    return str(uuid4())


class Chat(Base):
    __tablename__ = 'wa_agent_chats'
    id = Column(String(36), primary_key=True, default=uid)
    dealer_id = Column(String(64), ForeignKey('dealer.dealer_id'), nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # customer / body_shop
    title = Column(String(200), nullable=False)
    phone = Column(String(20))  # only customer chats
    job_ref = Column(String(100))  # external DMS job ref; no job-card model in supplied repo
    outlet_ref = Column(String(100))
    promised_date = Column(String(10))
    mode = Column(String(20), nullable=False, default='human')
    automation_opted_out = Column(Boolean, nullable=False, default=False, server_default='false')
    status = Column(String(20), nullable=False, default='open')
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint('dealer_id','phone', name='uq_wa_agent_phone'), UniqueConstraint('dealer_id','outlet_ref','job_ref', name='uq_wa_agent_job'), CheckConstraint("(kind='customer' AND phone IS NOT NULL AND job_ref IS NULL AND outlet_ref IS NULL) OR (kind='body_shop' AND phone IS NULL AND job_ref IS NOT NULL AND outlet_ref IS NOT NULL)",name='ck_wa_agent_chat_kind'))


class Member(Base):
    __tablename__ = 'wa_agent_members'
    chat_id = Column(String(36), ForeignKey('wa_agent_chats.id', ondelete='CASCADE'), primary_key=True)
    user_id = Column(String(64), primary_key=True)
    added_at = Column(DateTime, nullable=False, default=utcnow)


class Message(Base):
    __tablename__ = 'wa_agent_messages'
    id = Column(String(36), primary_key=True, default=uid)
    chat_id = Column(String(36), ForeignKey('wa_agent_chats.id', ondelete='CASCADE'), nullable=False)
    author = Column(String(64), nullable=False)
    direction = Column(String(20), nullable=False)
    text = Column(Text, nullable=False)
    media = Column(JSON)
    provider_id = Column(String(128), unique=True)
    status = Column(String(20), nullable=False, default='recorded')
    request_key = Column(String(100))
    created_at = Column(DateTime, nullable=False, default=utcnow)
    recorded_at = Column(DateTime, nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint('chat_id','request_key', name='uq_wa_agent_request_key'), Index('ix_wa_agent_message_chat_time','chat_id','recorded_at','id'))


class ServiceRequest(Base):
    __tablename__ = 'wa_agent_requests'
    id = Column(String(36), primary_key=True, default=uid)
    chat_id = Column(String(36), ForeignKey('wa_agent_chats.id'), nullable=False, index=True)
    category = Column(String(30), nullable=False)
    details = Column(Text, nullable=False)
    assigned_to = Column(String(64))
    status = Column(String(20), nullable=False, default='new')
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class Audit(Base):
    __tablename__ = 'wa_agent_audit'
    id = Column(String(36), primary_key=True, default=uid)
    chat_id = Column(String(36), ForeignKey('wa_agent_chats.id'), nullable=False, index=True)
    actor = Column(String(64), nullable=False)
    action = Column(String(50), nullable=False)
    data = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=utcnow)
