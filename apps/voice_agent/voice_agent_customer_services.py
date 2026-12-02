"""Backward-compatible imports for v11 migration; use apps.customers.* for CRUD."""
from apps.customers.customer_services import (
    create_customer, list_customers, get_customer, update_customer, archive_customer,
    _dealer, _customer, _vehicles,
)
from apps.voice_agent.voice_agent_customer_call_services import place_customer_call
