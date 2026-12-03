
import copy
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Query,
    Request,
)
from fastapi.responses import PlainTextResponse


# ==============================================
# Load gateway environment FIRST
# ==============================================

ENV_PATH = Path(__file__).resolve().parent / ".env"

load_dotenv(
    dotenv_path=ENV_PATH,
    override=True,
)


# ==============================================
# Import gateway modules AFTER loading .env
# ==============================================

import store
import whatsapp

# NEW: Internal Gateway Route Binding
from gateway_route_bind import RouteBindRouter

DATABASE_URL = os.environ["GATEWAY_DATABASE_URL"]
# ==============================================
# Gateway configuration
# ==============================================

VERIFY_TOKEN = os.environ["WA_VERIFY_TOKEN"]

PLATFORMS = {
    "hotel": (
        "Hotel Concierge",
        os.environ["HOTEL_WEBHOOK_URL"],
        os.environ.get("HOTEL_APP_SECRET")
        or os.environ["WA_APP_SECRET"],
    ),
    "auto": (
        "Auto Dealer",
        os.environ["AUTO_WEBHOOK_URL"],
        os.environ.get("AUTO_APP_SECRET")
        or os.environ["WA_APP_SECRET"],
    ),
}

TYPED_CHOICES = {
    "1": "hotel",
    "2": "auto",
}

SWITCH_WORDS = {
    "menu",
    "switch",
    "change",
}

MENU_TEXT = (
    "Hi! Which service do you need?\n"
    "1. Hotel Concierge\n"
    "2. Auto Dealer"
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("gateway")


# ==============================================
# Initialize FastAPI
# ==============================================

app = FastAPI(title="Shared WhatsApp Gateway")


# ==============================================
# NEW: Register Gateway Binding Router
# ==============================================

app.include_router(RouteBindRouter)


# ==============================================
# GET webhook - Meta verification
# ==============================================

@app.get("/webhook")
def verify(
    mode: str = Query(None, alias="hub.mode"),
    token: str = Query(None, alias="hub.verify_token"),
    challenge: str = Query(None, alias="hub.challenge"),
):
    if mode == "subscribe" and token == VERIFY_TOKEN:
        return PlainTextResponse(challenge or "")

    raise HTTPException(
        status_code=403,
        detail="Verification failed",
    )


# ==============================================
# POST webhook - Incoming Meta events
# ==============================================


def set_platform(wa_id: str, platform: str) -> None:
    """
    Insert or update a customer's WhatsApp platform.

    auto  -> Motorix
    hotel -> Hotel Concierge
    """

    from contextlib import closing
    import psycopg2

    if platform not in ("auto", "hotel"):
        raise ValueError("Invalid platform")

    if not wa_id:
        raise ValueError("WhatsApp ID is required")

    with closing(psycopg2.connect(DATABASE_URL)) as conn:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO rag_core.gateway_routes
                        (wa_id, platform, updated_at)
                    VALUES
                        (%s, %s, NOW())
                    ON CONFLICT (wa_id)
                    DO UPDATE SET
                        platform = EXCLUDED.platform,
                        updated_at = NOW()
                    """,
                    (wa_id, platform),
                )


from contextlib import closing
import psycopg2


# ==============================================
# Get customer's selected platform
# ==============================================

def get_platform(wa_id: str) -> str | None:
    """
    Return the customer's selected platform.

    Returns:
        "auto"  -> Motorix
        "hotel" -> Hotel Concierge
        None    -> No active selection

    Routing selections expire after 24 hours.
    """

    if not wa_id:
        return None

    with closing(psycopg2.connect(DATABASE_URL)) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT platform
                FROM rag_core.gateway_routes
                WHERE wa_id = %s
                  AND updated_at >= NOW() - INTERVAL '24 hours'
                """,
                (wa_id,),
            )

            row = cursor.fetchone()

    if row and row[0] in ("auto", "hotel"):
        return row[0]

    return None


# ==============================================
# Clear customer's platform selection
# ==============================================

def clear_platform(wa_id: str) -> None:
    """
    Remove the customer's selected platform.

    Used when the customer sends:
    menu, switch, or change.
    """

    if not wa_id:
        return

    with closing(psycopg2.connect(DATABASE_URL)) as conn:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM rag_core.gateway_routes
                    WHERE wa_id = %s
                    """,
                    (wa_id,),
                )


@app.post("/webhook")
async def receive(
    request: Request,
    background: BackgroundTasks,
):
    raw_body = await request.body()

    if not whatsapp.signature_is_valid(
        raw_body,
        request.headers.get("X-Hub-Signature-256"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid signature",
        )

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON",
        )

    background.add_task(dispatch, payload)

    return {"ok": True}


# ==============================================
# Dispatch to correct project
# ==============================================

def dispatch(payload: dict) -> None:
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            # Incoming customer messages
            for message in value.get("messages", []):
                platform = handle_menu(message)

                if platform:
                    forward(
                        payload,
                        entry,
                        change,
                        platform,
                        messages=[message],
                    )

            # Message delivery status events
            for status in value.get("statuses", []):
                platform = store.get_platform(
                    status.get("recipient_id", "")
                )

                if platform:
                    forward(
                        payload,
                        entry,
                        change,
                        platform,
                        statuses=[status],
                    )


# ==============================================
# Project selection
# ==============================================

def handle_menu(message: dict) -> str | None:
    wa_id = message.get("from")

    if not wa_id:
        return None

    typed = (
        message.get("text", {})
        .get("body", "")
        .strip()
        .lower()
    )

    tapped = (
        message.get("interactive", {})
        .get("button_reply", {})
        .get("id")
    )

    # Allow customer to change project
    if typed in SWITCH_WORDS:
        store.clear_platform(wa_id)
        send_menu(wa_id)
        return None

    # Existing customer project selection
    platform = store.get_platform(wa_id)

    if platform:
        store.set_platform(wa_id, platform)
        return platform

    # New project selection
    choice = tapped or TYPED_CHOICES.get(typed)

    if choice in PLATFORMS:
        store.set_platform(wa_id, choice)

        label = PLATFORMS[choice][0]

        whatsapp.send_text(
            wa_id,
            (
                f"You're connected to {label}. "
                "How can we help? "
                "Type 'menu' anytime to switch."
            ),
        )
    else:
        send_menu(wa_id)

    return None


# ==============================================
# Send project-selection menu
# ==============================================

def send_menu(wa_id: str) -> None:
    buttons = [
        (key, label)
        for key, (label, _, _) in PLATFORMS.items()
    ]

    whatsapp.send_buttons(
        wa_id,
        MENU_TEXT,
        buttons,
    )


# ==============================================
# Forward to Hotel or Motorix
# ==============================================

def forward(
    payload,
    entry,
    change,
    platform,
    messages=None,
    statuses=None,
) -> None:
    value = {
        k: v
        for k, v in change["value"].items()
        if k not in ("messages", "statuses")
    }

    if messages:
        value["messages"] = messages

    if statuses:
        value["statuses"] = statuses

    single = copy.deepcopy(payload)

    single["entry"] = [
        {
            **entry,
            "changes": [
                {
                    **change,
                    "value": value,
                }
            ],
        }
    ]

    body = json.dumps(single).encode("utf-8")

    _, url, secret = PLATFORMS[platform]

    headers = {
        "Content-Type": "application/json",
        "X-Hub-Signature-256": whatsapp.sign(
            body,
            secret,
        ),
    }

    target = urlparse(url)

    # Prevent forwarding loop to gateway itself
    if target.port == 8080 and target.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        log.error(
            "Blocked gateway forwarding loop: %s",
            platform,
        )
        return

    try:
        response = requests.post(
            url,
            data=body,
            headers=headers,
            timeout=10,
        )

        if response.ok:
            log.info(
                "Forwarded to %s: %s",
                platform,
                response.status_code,
            )
        else:
            log.error(
                "Forwarding to %s failed: HTTP %s",
                platform,
                response.status_code,
            )

    except requests.RequestException as error:
        log.error(
            "Could not forward to %s: %s",
            platform,
            error,
        )
