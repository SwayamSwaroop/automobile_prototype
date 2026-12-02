"""Voice-agent text and conversation helpers; no custom API authorization.

Development-only: routes are intentionally not authenticated in v5.
"""


def speakable_error() -> str:
    return "माफ़ कीजिए, अभी यह जानकारी उपलब्ध नहीं है। कृपया हमारी टीम से संपर्क करें।"


def retrieval_question(messages: list, max_history: int = 2) -> str:
    user_turns = [
        m.content.strip() for m in messages if m.role == "user" and m.content.strip()
    ]
    if not user_turns:
        return ""
    current = user_turns[-1]
    if len(user_turns) > 1 and max_history > 0:
        earlier = user_turns[-(max_history + 1) : -1]
        return (
            "Earlier customer questions: "
            + " | ".join(earlier)
            + "\nCurrent customer question: "
            + current
        )[:1800]
    return current
