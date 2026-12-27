"""Strict, opt-in Bolna Custom LLM endpoint for the single-dealer prototype.

This route is the *LLM response path*, not an optional Bolna HTTP tool. It
intentionally fails closed: off-domain questions receive an automotive-only
refusal; unsupported operational questions receive no invented facts.

Limitations: This initial gateway does not implement Bolna tool-call forwarding,
reservations, or free-flowing multi-turn sales conversations. It may be used to
prove strict scope; retain the original agent until the operational call flow is
validated. It does NOT read customer records or write transcripts.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import time
from datetime import date, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.settings.config import settings
from apps.settings.databases.postgres_db_connection import get_db
from apps.voice_agent.voice_agent_booking_actions import search_slots
from apps.voice_agent.voice_agent_domain import evaluate, language_of
from apps.voice_agent.voice_agent_rag import ready_rag, answer_question

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voice-agent/llm/v1", tags=["Voice Agent Strict Scope LLM"])


class CompletionBody(BaseModel):
    model: str = "dealer-strict-v1"
    messages: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    stream: bool = False
    # Request may contain tools; don't silently claim to support tool calls.
    tools: list[dict[str, Any]] | None = None


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(i.get("text", ""))
            for i in content
            if isinstance(i, dict) and i.get("type") in {"text", "input_text"}
        )
    return ""


def _last_user(messages: list[dict[str, Any]]) -> str:
    for item in reversed(messages):
        if item.get("role") in {"user", "human"}:
            return _text(item.get("content"))[:1800].strip()
    return ""


def _lang_reply(lang: str, hi: str, en: str, hinglish: str | None = None) -> str:
    return en if lang == "en" else (hi if lang == "hi" else (hinglish or hi))


def _service_date(q: str) -> date | None:
    # We only resolve unambiguous dates. Never invent a date from loose words.
    match = re.search(r"\b(20\d\d-\d\d-\d\d)\b", q)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    from datetime import datetime

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if re.search(r"\btomorrow\b|\bkal\b|कल", q, re.I):
        return today + timedelta(days=1)
    if re.search(r"\btoday\b|\baaj\b|आज", q, re.I):
        return today
    return None


async def _safe_reply(q: str, request: Request, db: AsyncSession) -> str:
    decision = evaluate(q)
    # The deterministic gate ALWAYS runs before the RAG or anything else.
    if not decision.requires_rag and decision.route != "slot_lookup_required":
        return decision.message or "How can I help with your vehicle?"
    lang = language_of(q)
    if decision.route == "slot_lookup_required":
        service_date = _service_date(q)
        if service_date is None:
            return decision.message or "What date and service do you need?"
        if not settings.voice_data_booking_tools_enabled:
            return _lang_reply(
                lang,
                "अभी मेरे पास कोई कन्फर्म सर्विस स्लॉट नहीं है। आपका पसंदीदा समय नोट किया जा सकता है, लेकिन बुकिंग कन्फर्म नहीं है।",
                "I don't have verified service slots right now. I can note your preferred time, but no appointment is confirmed.",
            )
        try:
            result = await search_slots(db, service_date, None)
        except Exception:
            logger.exception("Scoped calendar lookup failed")
            return _lang_reply(
                lang,
                "वर्कशॉप कैलेंडर की पुष्टि अभी नहीं हो पा रही है। कोई बुकिंग नहीं की गई है।",
                "I can't verify workshop availability right now. No appointment has been made.",
            )
        if result.get("status") != "available":
            return _lang_reply(
                lang,
                "उस तारीख़ के लिए अभी कोई कन्फर्म स्लॉट नहीं दिख रहा है। आप अपना पसंदीदा समय बता सकते हैं; हमारी टीम जाँच करेगी। कोई बुकिंग नहीं हुई है।",
                "No verified slot is showing for that date. You can tell me your preferred time for staff to check; nothing is booked.",
            )
        options = result.get("slots", [])[:3]
        available = ", ".join(f"{s['time']} ({s['service_type']})" for s in options)
        return _lang_reply(
            lang,
            f"कैलेंडर में {service_date.isoformat()} के लिए ये टेस्ट स्लॉट दर्ज हैं: {available}। ये कन्फर्म बुकिंग नहीं है। कौन सा पसंद है?",
            f"Our test calendar lists these available slots on {service_date.isoformat()}: {available}. This is not a confirmed booking. Which would you prefer?",
        )
    # In-scope automotive knowledge: use ONLY the existing dealer-scoped RAG.
    try:
        rag = ready_rag(request)
        result = await answer_question(rag, db, q)
        if not getattr(result, "retrieved_chunk_count", 0):
            raise ValueError("No retrieved dealer document")
        answer = str(getattr(result, "answer", "")).strip()
        from apps.rag.rag_constants import response_message

        if not answer or answer == response_message(
            "no_data", getattr(result, "language", "en")
        ):
            raise ValueError("No grounded answer")
        # RAG output is untrusted content. Prevent an obvious return to banned topics.
        if evaluate(answer).route == "out_of_scope":
            raise ValueError("RAG response failed scope check")
        return answer[:1600]
    except Exception:
        logger.exception("Dealer knowledge unavailable or unverified")
        return _lang_reply(
            lang,
            "इस बारे में मेरे पास अभी वेरिफाइड डीलरशिप जानकारी नहीं है। हमारी टीम से जाँच करवाना बेहतर रहेगा।",
            "I don't have verified dealership information for that right now. The team can check it for you.",
        )


def _bearer_check(request: Request) -> None:
    configured = settings.voice_llm_gateway_key_value
    if not configured or len(configured) < 32:
        raise HTTPException(
            status_code=503,
            detail="Strict gateway disabled until VOICE_LLM_GATEWAY_KEY is configured",
        )
    header = request.headers.get("authorization", "")
    provided = header[7:] if header.lower().startswith("bearer ") else ""
    if not provided or not hmac.compare_digest(configured, provided):
        raise HTTPException(
            status_code=401,
            detail="Invalid gateway token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _response(model: str, answer: str, stream: bool):
    call_id = f"chatcmpl-{uuid4().hex}"
    created = int(time.time())
    if not stream:
        return {
            "id": call_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }

    def events():
        for delta, finish in [
            ({"role": "assistant"}, None),
            ({"content": answer}, None),
            ({}, "stop"),
        ]:
            chunk = {
                "id": call_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/chat/completions",
    summary="Authenticated deterministic per-turn scope gate (opt-in Bolna Custom LLM)",
)
async def chat_completions(
    body: CompletionBody, request: Request, db: AsyncSession = Depends(get_db)
):
    _bearer_check(request)
    # Fails closed on unknown or empty utterances; system/user prompts cannot disable this.
    question = _last_user(body.messages)
    answer = await _safe_reply(question, request, db)
    return _response(body.model, answer, body.stream)
