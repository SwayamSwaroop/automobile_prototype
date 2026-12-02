"""Development-only service-slot reservations backed by a local SQLite ledger.

Slots must be explicitly entered by a staff operator. Atomic transactions prevent
multiple callers from reserving the same slot on this one machine. No live DMS or
customer database is connected here; replace the adapter before production.
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from apps.settings.config import settings
from apps.voice_agent.voice_agent_store import _db

INDIA_TZ = ZoneInfo("Asia/Kolkata")


def _current_date() -> str:
    return datetime.now(INDIA_TZ).date().isoformat()


def _check_enabled() -> None:
    if not settings.voice_prototype_booking_enabled:
        raise RuntimeError("Prototype booking disabled")


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS voice_prototype_slot (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            service_type TEXT NOT NULL,
            booked INTEGER NOT NULL DEFAULT 0,
            UNIQUE(service_date, start_time, service_type)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS voice_prototype_booking (
            booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_sid TEXT NOT NULL,
            slot_id INTEGER NOT NULL UNIQUE,
            phone TEXT NOT NULL,
            customer_name TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(slot_id) REFERENCES voice_prototype_slot(id)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_voice_prototype_available
        ON voice_prototype_slot(service_date, booked)
    """)


def _create_slot(service_date: str, start_time: str, service_type: str) -> dict:
    _check_enabled()
    if service_date < _current_date():
        raise ValueError("Cannot add a past service date")

    with _db() as db:
        _ensure_tables(db)
        try:
            cursor = db.execute(
                "INSERT INTO voice_prototype_slot(service_date, start_time, service_type) VALUES (?, ?, ?)",
                (service_date, start_time, service_type.strip()),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Slot already exists") from exc

    return {
        "slot_id": cursor.lastrowid,
        "service_date": service_date,
        "start_time": start_time,
        "service_type": service_type.strip(),
        "timezone": "Asia/Kolkata",
    }


async def create_slot(service_date: str, start_time: str, service_type: str) -> dict:
    return await asyncio.to_thread(_create_slot, service_date, start_time, service_type)


def _list_slots(service_date: str | None, service_type: str | None) -> dict:
    _check_enabled()
    effective_date = max(service_date or _current_date(), _current_date())

    with _db() as db:
        _ensure_tables(db)
        query = """
            SELECT id, service_date, start_time, service_type
            FROM voice_prototype_slot
            WHERE booked = 0 AND service_date >= ?
        """
        params: list[str] = [effective_date]
        if service_type:
            query += " AND lower(service_type) = lower(?)"
            params.append(service_type.strip())
        query += " ORDER BY service_date, start_time LIMIT 50"
        rows = db.execute(query, params).fetchall()

    return {
        "status": "available",
        "slots": [
            {
                "slot_id": row[0],
                "service_date": row[1],
                "start_time": row[2],
                "service_type": row[3],
                "timezone": "Asia/Kolkata",
            }
            for row in rows
        ],
    }


async def list_slots(
    service_date: str | None = None, service_type: str | None = None
) -> dict:
    return await asyncio.to_thread(_list_slots, service_date, service_type)


def _reserve_slot(call_sid: str, slot_id: int, phone: str, name: str) -> dict:
    _check_enabled()
    with _db() as db:
        _ensure_tables(db)
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT booking_id, call_sid, phone FROM voice_prototype_booking WHERE slot_id = ?",
            (slot_id,),
        ).fetchone()
        if existing:
            db.commit()
            if existing[1] == call_sid and existing[2] == phone:
                return {
                    "status": "confirmed_prototype",
                    "booking_id": existing[0],
                    "repeated_request": True,
                }
            return {
                "status": "unavailable",
                "message": "This slot was already reserved",
            }

        slot = db.execute(
            "SELECT service_date, start_time, service_type, booked FROM voice_prototype_slot WHERE id = ?",
            (slot_id,),
        ).fetchone()
        if not slot or slot[3] or slot[0] < _current_date():
            db.commit()
            return {"status": "unavailable", "message": "Slot is no longer available"}

        db.execute(
            "UPDATE voice_prototype_slot SET booked = 1 WHERE id = ? AND booked = 0",
            (slot_id,),
        )
        cursor = db.execute(
            """INSERT INTO voice_prototype_booking(call_sid, slot_id, phone, customer_name)
               VALUES (?, ?, ?, ?)""",
            (call_sid, slot_id, phone, name),
        )
        db.commit()

    return {
        "status": "confirmed_prototype",
        "booking_id": cursor.lastrowid,
        "service_date": slot[0],
        "start_time": slot[1],
        "service_type": slot[2],
        "timezone": "Asia/Kolkata",
        "warning": "Prototype reservation only; not integrated with the dealership calendar",
    }


async def reserve_slot(call_sid: str, slot_id: int, phone: str, name: str) -> dict:
    return await asyncio.to_thread(_reserve_slot, call_sid, slot_id, phone, name)


def _list_bookings() -> dict:
    _check_enabled()
    with _db() as db:
        _ensure_tables(db)
        rows = db.execute("""
            SELECT b.booking_id, b.call_sid, b.phone, b.customer_name,
                   s.service_date, s.start_time, s.service_type
            FROM voice_prototype_booking b
            JOIN voice_prototype_slot s ON s.id = b.slot_id
            ORDER BY b.booking_id DESC LIMIT 100
        """).fetchall()

    return {
        "bookings": [
            {
                "booking_id": row[0],
                "call_sid": row[1],
                "phone_last4": row[2][-4:],
                "customer_name": row[3],
                "service_date": row[4],
                "start_time": row[5],
                "service_type": row[6],
            }
            for row in rows
        ]
    }


async def list_bookings() -> dict:
    return await asyncio.to_thread(_list_bookings)
