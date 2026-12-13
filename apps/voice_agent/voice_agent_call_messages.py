"""Parse authoritative Bolna transcripts and build reviewable per-turn records.

Never claim this is live interception: calls are synced after /executions/{id}.
The content remains unverified speech-to-text and may contain mistakes.
"""

from __future__ import annotations
import re
from typing import Any
from apps.voice_agent.voice_agent_domain import evaluate

_LINE = re.compile(
    r"^\s*(assistant|agent|ai|bot|user|customer|caller|human)\s*:\s*(.*)$", re.I
)


def _speaker(raw: str) -> str:
    return (
        "assistant"
        if raw.strip().lower() in {"assistant", "agent", "ai", "bot"}
        else "user"
    )


def parse_turns(raw: Any) -> tuple[str | None, list[dict]]:
    """Return canonical text plus ordered speaker-labeled turns.

    Support Bolna's transcript string and common structured variants; if a
    format is unknown preserve raw text but do not invent speakers.
    """
    turns: list[dict] = []
    if isinstance(raw, dict):
        # Avoid silently discarding structured transcripts when Bolna/proxy
        # returns an envelope rather than the typical flat transcript string.
        for field in ("turns", "messages", "conversation", "transcript"):
            if field in raw:
                return parse_turns(raw[field])
        if isinstance(raw.get("text"), str):
            return parse_turns(raw["text"])
        return None, turns
    if isinstance(raw, list):
        for item in raw[:500]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or item.get("speaker") or "").lower()
            content = (
                item.get("content")
                or item.get("text")
                or item.get("message")
                or item.get("utterance")
            )
            if isinstance(content, dict):
                content = content.get("text") or content.get("content")
            if role not in {
                "user",
                "customer",
                "caller",
                "human",
                "assistant",
                "agent",
                "ai",
                "bot",
            } or not isinstance(content, str):
                continue
            content = content.strip()[:15000]
            if content:
                turns.append({"speaker": _speaker(role), "message_text": content})
        return (
            "\n".join(f"{t['speaker']}: {t['message_text']}" for t in turns) or None,
            turns,
        )
    if not isinstance(raw, str):
        return None, turns
    # Preserve exact raw transcript in call.transcript (up to storage limit).
    text = raw[:100_000]
    active_speaker = None
    buffer: list[str] = []

    def flush() -> None:
        if active_speaker and buffer:
            content = "\n".join(buffer).strip()[:15000]
            if content:
                turns.append({"speaker": active_speaker, "message_text": content})

    for line in text.splitlines():
        match = _LINE.match(line)
        if match:
            flush()
            active_speaker = _speaker(match.group(1))
            buffer = [match.group(2)]
        elif active_speaker:
            buffer.append(line)
    flush()
    return text, turns


def annotate_turns(turns: list[dict]) -> tuple[list[dict], int]:
    """Flag potential off-topic LLM replies for review; DOES NOT block speech."""
    last_user_route = None
    possible_violations = 0
    annotated = []
    for index, turn in enumerate(turns):
        speaker, message = turn["speaker"], turn["message_text"]
        route, flag = None, None
        if speaker == "user":
            route = evaluate(message).route
            last_user_route = route
        elif speaker == "assistant" and last_user_route == "out_of_scope":
            # Audit all assistant answers following an off-topic request.
            # A reviewer decides whether the actual answer was a violation.
            flag = "review_off_topic_reply"
            possible_violations += 1
        annotated.append(
            {
                "sequence_no": index + 1,
                "speaker": speaker,
                "message_text": message,
                "domain_route": route,
                "review_flag": flag,
            }
        )
    return annotated, possible_violations
