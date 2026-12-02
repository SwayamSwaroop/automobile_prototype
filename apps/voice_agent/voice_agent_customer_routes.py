"""Backward-compatible v11 router imports; new implementations are separated."""

from apps.customers.customer_routes import router as customer_router
from apps.voice_agent.voice_agent_customer_call_routes import router as call_router
