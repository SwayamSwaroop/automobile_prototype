"""Read and optionally apply Bolna conversation timers safely (v14.1).

The v2 GET /agent response can expose tasks directly at the root, rather
than under the v1-style agent_config. Both shapes are supported here.
The live agent is not modified by an environment-variable change alone.

IMPORTANT: Applying settings performs a full PUT to update a conversation task.
This is deliberately opt-in, loopback-only at the route layer, and requires an
existing complete agent configuration + prompts. Verify in Bolna after use.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import httpx

from apps.settings.config import settings
from apps.voice_agent.voice_agent_bolna import BolnaClient, BolnaProviderError

_FIELDS = (
    "call_terminate",
    "check_if_user_online",
    "trigger_user_online_message_after",
    "hangup_after_silence",
    "call_hangup_message",
)
_READ_ONLY_AGENT_KEYS = frozenset(
    {
        "id",
        "agent_id",
        "agent_status",
        "state",
        "status",
        "created_at",
        "updated_at",
        "executions",
        "execution_count",
        "agent_prompts",
        "_id",
    }
)


def desired_timers() -> dict[str, Any]:
    return {
        "call_terminate": settings.voice_max_call_duration_seconds,
        "check_if_user_online": True,
        "trigger_user_online_message_after": settings.voice_silence_check_after_seconds,
        "hangup_after_silence": settings.voice_silence_hangup_after_seconds,
        # Bolna can play this when it performs an orderly hangup; it cannot
        # guarantee audio at a carrier-enforced / abrupt maximum-duration cut.
        "call_hangup_message": {
            "hi": settings.voice_call_hangup_message_hi,
            "en": settings.voice_call_hangup_message_en,
        },
    }


def _extract_config_prompts_and_shape(data: dict) -> tuple[dict, dict | None, str]:
    """Accept v2 flat GET, v1 nested GET, and common provider envelopes.

    Never return a provider agent document as a config when it lacks tasks.
    """
    if not isinstance(data, dict):
        raise BolnaProviderError("Invalid Bolna agent response (not an object)")
    candidates: list[tuple[str, dict]] = [("root", data)]
    for envelope in ("data", "agent", "result"):
        obj = data.get(envelope)
        if isinstance(obj, dict):
            candidates.append((envelope, obj))
            for subkey in ("agent", "data"):
                nested = obj.get(subkey)
                if isinstance(nested, dict):
                    candidates.append((f"{envelope}.{subkey}", nested))

    for label, obj in candidates:
        config = obj.get("agent_config")
        shape = f"{label}.agent_config"
        if not isinstance(config, dict):
            config = obj if isinstance(obj.get("tasks"), list) else None
            shape = f"{label}.tasks"
        if not isinstance(config, dict) or not isinstance(config.get("tasks"), list):
            continue
        prompts = obj.get("agent_prompts")
        if not isinstance(prompts, dict):
            prompts = data.get("agent_prompts")
        if not isinstance(prompts, dict):
            prompts = None
        return config, prompts, shape

    keys = ", ".join(sorted(map(str, data.keys()))[:12])
    raise BolnaProviderError(
        f"Bolna agent response has no conversation tasks (top-level keys: {keys}). "
        "Check the actual GET /v2/agent/{id} response structure; nothing was changed."
    )


def _get_config_and_prompts(data: dict) -> tuple[dict, dict | None]:
    config, prompts, _ = _extract_config_prompts_and_shape(data)
    return config, prompts


def _conversation_task(config: dict) -> dict:
    tasks = config.get("tasks")
    conversations = [
        t for t in tasks if isinstance(t, dict) and t.get("task_type") == "conversation"
    ]
    if len(conversations) != 1:
        raise BolnaProviderError(
            f"Expected exactly one conversation task; found {len(conversations)}. "
            "No agent settings have been changed."
        )
    return conversations[0]


def summarize_timers(data: dict) -> dict:
    config, _, shape = _extract_config_prompts_and_shape(data)
    task = _conversation_task(config)
    current = (
        task.get("task_config") if isinstance(task.get("task_config"), dict) else {}
    )
    desired = desired_timers()
    values = {key: current.get(key) for key in _FIELDS}
    return {
        "current": values,
        "desired_from_env": desired,
        "matches_desired": all(values[k] == v for k, v in desired.items()),
        "provider_response_shape": shape,
        "update_allowed_in_dev": bool(settings.voice_allow_bolna_timer_update),
        "provider_is_source_of_truth": True,
        "note": "GET is read-only. call_hangup_message is a best-effort normal hangup greeting, not a guaranteed warning before hard cutoff.",
    }


def updated_agent_payload(data: dict) -> dict:
    """Construct a full v2 PUT body, preserving working tool/language config.

    The v2 GET is flat (agent_name, tasks, agent_prompts); the write API uses
    agent_config plus agent_prompts. Strip only known read-only response fields.
    Refuse to update when prompts are absent, as a PUT could erase them.
    """
    config, prompts, _ = _extract_config_prompts_and_shape(data)
    if not prompts:
        raise BolnaProviderError(
            "Bolna GET omitted agent_prompts; refusing potentially destructive full update. "
            "Adjust timers in the Bolna dashboard instead."
        )
    config_copy = deepcopy(config)
    for key in _READ_ONLY_AGENT_KEYS:
        config_copy.pop(key, None)
    if not config_copy.get("agent_name"):
        raise BolnaProviderError(
            "Bolna GET omitted agent_name; cannot safely perform full update"
        )
    task = _conversation_task(config_copy)
    task_config = task.get("task_config")
    if task_config is None:
        task["task_config"] = {}
        task_config = task["task_config"]
    if not isinstance(task_config, dict):
        raise BolnaProviderError(
            "Conversation task_config has an invalid type; refusing update"
        )
    task_config.update(desired_timers())
    return {"agent_config": config_copy, "agent_prompts": deepcopy(prompts)}


async def fetch_current_agent() -> dict:
    if not settings.bolna_agent_id:
        raise BolnaProviderError("Missing BOLNA_AGENT_ID")
    client = BolnaClient()
    try:
        async with httpx.AsyncClient(timeout=settings.bolna_timeout_seconds) as http:
            resp = await http.get(
                f"{client.base}/v2/agent/{settings.bolna_agent_id}",
                headers=client.headers,
            )
            resp.raise_for_status()
            result = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BolnaProviderError(
            "Could not retrieve Bolna agent configuration"
        ) from exc
    if not isinstance(result, dict):
        raise BolnaProviderError(
            "Unexpected Bolna agent response; expected JSON object"
        )
    return result


async def apply_desired_timers() -> dict:
    if not settings.voice_allow_bolna_timer_update:
        raise BolnaProviderError(
            "Timer updates disabled. Set VOICE_ALLOW_BOLNA_TIMER_UPDATE=true in local development"
        )
    before = await fetch_current_agent()
    payload = updated_agent_payload(before)
    client = BolnaClient()
    try:
        async with httpx.AsyncClient(timeout=settings.bolna_timeout_seconds) as http:
            response = await http.put(
                f"{client.base}/v2/agent/{settings.bolna_agent_id}",
                headers=client.headers,
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise BolnaProviderError(
            "Bolna rejected the full timer update; verify unchanged config in dashboard"
        ) from exc
    after = await fetch_current_agent()
    result = summarize_timers(after)
    result["provider_update_verified"] = result["matches_desired"]
    result["note"] += " Changes are verified only if matches_desired=true."
    return result
