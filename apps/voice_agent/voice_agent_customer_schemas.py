"""Backward-compatible v11 schema imports; do not add new customer code here."""
from apps.customers.customer_schemas import CustomerCreate, CustomerUpdate, WarrantyStatus
from apps.voice_agent.voice_agent_customer_call_schemas import CustomerOutboundCallRequest, CallPurpose
