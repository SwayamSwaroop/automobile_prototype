"""Provider adapter. Bolna owns Vobiz telephony, STT, TTS and media streaming."""
import logging
from typing import Any
from uuid import UUID

import httpx

from apps.settings.config import settings
from apps.voice_agent.voice_agent_schemas import OutboundCallRequest

logger = logging.getLogger("voice_agent.bolna")


class BolnaProviderError(Exception):
    pass


class BolnaClient:
    def __init__(self) -> None:
        if not settings.bolna_api_key_value:
            raise BolnaProviderError("BOLNA_API_KEY missing")
        self.base = settings.bolna_api_base.rstrip("/")
        # Use current official docs; Vobiz is attached inside the Bolna console.
        self.headers = {
            "Authorization": f"Bearer {settings.bolna_api_key_value}",
            "Content-Type": "application/json",
        }

    async def start_call(self, payload: OutboundCallRequest) -> dict[str, Any]:
        if not settings.bolna_agent_id:
            raise BolnaProviderError("BOLNA_AGENT_ID missing")
        body: dict[str, Any] = {
            "agent_id": settings.bolna_agent_id,
            "recipient_phone_number": payload.recipient_phone_number,
            "user_data": {
                "customer_name": payload.customer_name,
                "call_purpose": payload.purpose,
                "request_id": str(payload.request_id),
            },
            "bypass_call_guardrails": False,
        }
        if settings.bolna_caller_id:
            body["from_phone_number"] = settings.bolna_caller_id
        try:
            async with httpx.AsyncClient(timeout=settings.bolna_timeout_seconds) as client:
                response = await client.post(f"{self.base}/call", headers=self.headers, json=body)
                response.raise_for_status()
                data = response.json()
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise BolnaProviderError("Call request outcome unknown; check Bolna executions before retry") from exc
        except httpx.HTTPStatusError as exc:
            raise BolnaProviderError(f"Bolna rejected call request with HTTP {exc.response.status_code}") from exc
        except (ValueError, TypeError) as exc:
            raise BolnaProviderError("Bolna returned non-JSON response; outcome uncertain") from exc
        if not isinstance(data, dict) or not data.get("execution_id"):
            raise BolnaProviderError("Bolna did not return an execution_id; outcome uncertain")
        return data

    async def get_execution(self, execution_id: UUID) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=settings.bolna_timeout_seconds) as client:
                response = await client.get(f"{self.base}/executions/{execution_id}", headers=self.headers)
                response.raise_for_status()
                result = response.json()
                if not isinstance(result, dict):
                    raise ValueError("Expected object")
                return result
        except (httpx.HTTPError, ValueError) as exc:
            raise BolnaProviderError("Unable to retrieve Bolna execution") from exc

    async def get_account_status(self) -> dict[str, Any]:
        """Official Bolna GET /user/me, redacting user identity and wallet details."""
        try:
            async with httpx.AsyncClient(timeout=settings.bolna_timeout_seconds) as client:
                response = await client.get(f"{self.base}/user/me", headers=self.headers)
                response.raise_for_status()
                body = response.json()
            if not isinstance(body, dict):
                raise ValueError("Invalid account response")
            return {"connected": True, "wallet": body.get("wallet"), "concurrency": body.get("concurrency"),
                    "agent_id_configured": bool(settings.bolna_agent_id and not settings.bolna_agent_id.startswith("REPLACE_"))}
        except httpx.HTTPStatusError as exc:
            raise BolnaProviderError(f"Bolna account verification HTTP {exc.response.status_code}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise BolnaProviderError("Bolna account verification failed") from exc
