"""Read-only, PII-minimised Bolna execution diagnostics for localhost demos.

An accepted POST /call is NOT proof of a dialled, ringing, or connected call.
Never auto-retry from this module: a queued request might still execute.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

_RING_OR_LATER = {"ringing", "in-progress", "call-disconnected", "completed"}
_FINAL_FAILURE = {
    "balance-low",
    "busy",
    "no-answer",
    "canceled",
    "cancelled",
    "failed",
    "error",
    "stopped",
}
_PHONE = re.compile(r"(?<!\d)(?:\+?91[- ]?)?[6-9]\d{9}(?!\d)")
_KEY = re.compile(r"\bbn-[A-Za-z0-9_-]{12,}\b")


def _clean(value: object) -> str | None:
    if value is None:
        return None
    raw = str(value)[:500]
    # Provider messages sometimes embed destination numbers or secrets.
    return _KEY.sub("[REDACTED_API_KEY]", _PHONE.sub("[REDACTED_NUMBER]", raw))


def _time_seconds(value: object) -> int | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except ValueError:
        return None


def summarize_execution(data: dict[str, Any], execution_id: str) -> dict[str, Any]:
    """Interpret the provider's returned execution. No guessed telephony success."""
    details = data.get("execution") if isinstance(data.get("execution"), dict) else data
    if not isinstance(details, dict):
        details = data
    tel = details.get("telephony_data")
    if not isinstance(tel, dict):
        tel = {}
    raw_status = str(details.get("status") or data.get("status") or "unknown")
    status = raw_status.lower().strip().replace("_", "-")
    provider_call_id = tel.get("provider_call_id")
    ring_duration = tel.get("ring_duration")
    provider_dial_evidence = bool(provider_call_id) or status in _RING_OR_LATER
    error = _clean(
        details.get("error_message")
        or details.get("failure_reason")
        or details.get("error")
    )
    hangup_reason = _clean(tel.get("hangup_reason"))
    hangup_code = _clean(tel.get("hangup_provider_code"))
    age_seconds = _time_seconds(details.get("created_at"))

    if status in {"queued", "scheduled", "rescheduled"}:
        stage, explanation = (
            "not_yet_dialed",
            "Bolna accepted/scheduled the call; no telephone dial is confirmed.",
        )
        actions = [
            "Check this execution in Bolna > Calls/Logs and whether its status changes.",
            "Verify the agent uses Vobiz, the Vobiz account is connected, and an outbound caller number/route is active.",
            "Confirm the trial account is permitted to dial the verified destination number; complete KYC if required.",
            "Do not resubmit the same call with another request ID until the outcome is known.",
        ]
        if age_seconds is not None and age_seconds > 90:
            actions.insert(
                0,
                "This execution has stayed pending for over 90 seconds; check provider logs, queue/capacity and number activation.",
            )
    elif status == "initiated":
        stage, explanation = (
            "dial_initiated",
            "Bolna initiated the connection, but provider ringing is not confirmed.",
        )
        actions = [
            "Inspect telephony provider call ID and Vobiz call logs.",
            "Check caller ID, destination permissions and Vobiz SIP/native integration status.",
        ]
    elif status == "ringing":
        stage, explanation = (
            "provider_ringing",
            "The provider reports ringing; check the handset's call history, network and spam filtering.",
        )
        actions = [
            "Inspect Vobiz call details and the destination handset's blocked/spam call logs."
        ]
    elif status in {"in-progress", "call-disconnected", "completed"}:
        stage = "connected_or_finished"
        explanation = "Bolna reports a connected or subsequently ended call."
        actions = [
            "Review Vobiz/telephony duration, transcript and call events in the Bolna dashboard."
        ]
    elif status in _FINAL_FAILURE:
        stage, explanation = (
            "terminated_without_confirmed_conversation",
            f"Bolna reports a terminal unsuccessful call status: {raw_status}.",
        )
        actions = [
            "Read provider_error, hangup_reason and hangup_provider_code in this response.",
            "Check the corresponding execution in Bolna, then its carrier call details in Vobiz.",
        ]
        if status == "balance-low":
            actions.insert(
                0, "Check both Bolna and Vobiz balances; they are separate wallets."
            )
        if status in {"failed", "error"}:
            actions.append(
                "Check that Vobiz is connected to the agent and that a valid outbound caller number is assigned."
            )
        if status == "no-answer":
            actions.append(
                "Check handset coverage, silent/spam filtering and whether a ring was actually signalled."
            )
    else:
        stage, explanation = (
            "unknown",
            f"Unrecognized status ({raw_status}); verify directly in Bolna.",
        )
        actions = [
            "Open this execution in Bolna and inspect the original status and provider logs."
        ]

    return {
        "execution_id": execution_id,
        "provider_status": raw_status,
        "diagnostic_stage": stage,
        "explanation": explanation,
        "provider_attempt_evidence": provider_dial_evidence,
        "provider_call_id_present": bool(provider_call_id),
        "telephony_provider": _clean(tel.get("provider")),
        "caller_id_present_in_execution": bool(tel.get("from_number")),
        "ring_duration_seconds": (
            ring_duration if isinstance(ring_duration, (int, float)) else None
        ),
        "seconds_since_execution_created": age_seconds,
        "provider_error": error,
        "hangup_reason": hangup_reason,
        "hangup_provider_code": hangup_code,
        "suggested_checks": actions,
        "note": "This endpoint never places a call. It does not prove a mobile rang unless the provider reported ringing.",
    }
