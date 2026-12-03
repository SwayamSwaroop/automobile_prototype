"""Date/time parsers for requested dealership service slots (not confirmed slots)."""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Asia/Kolkata")


def parse_service_date(raw: str, *, today: date | None = None) -> date:
    text = (raw or "").strip()
    parsed = None
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("Please enter a valid date, for example 05-12-2026")
    current = today or datetime.now(LOCAL_TZ).date()
    if parsed < current:
        raise ValueError("That date has passed. Please choose today or a future date")
    return parsed


def parse_service_time(raw: str) -> time:
    text = " ".join((raw or "").strip().upper().split())
    parsed = None
    for fmt in ("%I:%M %p", "%I %p", "%H:%M"):
        try:
            parsed = datetime.strptime(text, fmt).time()
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("Please enter a time, for example 10:00 AM")
    return parsed


def pretty_date(value: date) -> str:
    return f"{value.day} {value.strftime('%b %Y')}"


def pretty_time(value: time) -> str:
    return value.strftime("%I:%M %p").lstrip("0")
