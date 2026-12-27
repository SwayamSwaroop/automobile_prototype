"""
Metadata aggregation point for Alembic migrations.

What this does
--------------
Imports every RAG ORM model so that they register themselves on ``Base.metadata``,
then re-exports that metadata as ``target_metadata`` for Alembic to compare
against the live database when generating/applying migrations.

Why it exists
-------------
Alembic needs one object that "knows" about all tables. Importing the models here
(rather than in the Alembic env file) keeps that wiring in the database package.
Add any future model modules to the imports below so migrations stay complete.
"""

from apps.settings.databases.base_class import Base

# Importing the models is what populates Base.metadata. The noqa markers keep
# linters from flagging these as "unused" — they are imported for their side
# effect of registering tables.
from apps.rag import rag_models  # noqa: F401
from apps.whatsapp_module import whatsapp_models
from apps.dealers.dealer_models import VoiceDealer
from apps.customers.customer_models import VoiceVehicle,VoiceCustomer
from apps.voice_agent.voice_agent_models import VoiceAppointment,VoiceSlot,VoiceBookingRequest,VoiceCall,VoiceCallMessage
from apps.business_chatbot import business_chatbot_models  # noqa: F401
from apps.whatsapp_agent import whatsapp_agent_models  # noqa: F401



# Alembic reads this to know the desired schema state.
target_metadata = Base.metadata

__all__ = ["Base", "target_metadata"]
