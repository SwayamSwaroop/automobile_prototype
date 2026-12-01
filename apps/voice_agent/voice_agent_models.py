"""Domain enums; no new ORM/migrations are required for this prototype patch."""
from enum import StrEnum


class CallRequestState(StrEnum):
    IN_PROGRESS = "in_progress"   # Reserved before provider call (may have been dialled)
    QUEUED = "queued"
    UNKNOWN = "unknown"           # Timeout/malformed provider response, do not automatically retry
    REJECTED = "rejected"


class CallbackState(StrEnum):
    REQUESTED = "requested"       # NOT an appointment booking
