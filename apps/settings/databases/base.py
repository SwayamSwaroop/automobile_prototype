"""
Metadata aggregation point for Alembic migrations.

Imports ORM models so they register themselves on Base.metadata,
then re-exports that metadata as target_metadata.
"""

from apps.settings.databases.base_class import Base

from apps.rag import rag_models  # noqa: F401
from apps.whatsapp_module import whatsapp_models  # noqa: F401
from apps.dealers.dealer_models import VoiceDealer  # noqa: F401
from apps.customers.customer_models import (  # noqa: F401
    VoiceVehicle,
    VoiceCustomer,
)
from apps.voice_agent.voice_agent_models import (  # noqa: F401
    VoiceAppointment,
    VoiceSlot,
    VoiceBookingRequest,
    VoiceCall,
    VoiceCallMessage,
)
from apps.business_chatbot import business_chatbot_models  # noqa: F401
from apps.whatsapp_agent import whatsapp_agent_models  # noqa: F401
from gateway.gateway_models import GatewayRoute  # noqa: F401
from apps.service_booking_module import booking_models  # noqa: F401

target_metadata = Base.metadata

__all__ = ["Base", "target_metadata"]
