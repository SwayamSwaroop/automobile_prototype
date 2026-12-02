"""Single-process prototype-only SQLite ledger for outbound idempotency/callbacks.

Deploy PostgreSQL-backed storage for multiple workers; no claim of distributed safety.
"""

import asyncio
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from apps.settings.config import settings


class DuplicateRequestError(Exception):
    pass


def _path() -> Path:
    path = settings.project_file(settings.voice_sqlite_ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect():
    conn = sqlite3.connect(str(_path()), timeout=10, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS outbound_request (
        request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL, execution_id TEXT
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS callback_request (
        request_key TEXT PRIMARY KEY, call_sid TEXT NOT NULL, phone TEXT NOT NULL,
        name TEXT NOT NULL, service_type TEXT NOT NULL, preferred_date TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS bolna_webhook (
        execution_id TEXT NOT NULL, status TEXT NOT NULL,
        received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (execution_id, status)
    )""")
    return conn


@contextmanager
def _db():
    connection = _connect()
    try:
        yield connection
    finally:
        connection.close()


def _reserve_sync(request_id: str, fingerprint: str) -> dict:
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT fingerprint,status,execution_id FROM outbound_request WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row:
            db.commit()
            if row[0] != fingerprint:
                raise DuplicateRequestError("Request ID reused for different call data")
            return {"status": row[1], "execution_id": row[2], "repeated_request": True}
        db.execute(
            "INSERT INTO outbound_request (request_id,fingerprint,status) VALUES (?,?,?)",
            (request_id, fingerprint, "in_progress"),
        )
        db.commit()
        return {
            "status": "in_progress",
            "execution_id": None,
            "repeated_request": False,
        }


async def reserve_outbound(request_id: str, body: dict) -> dict:
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return await asyncio.to_thread(_reserve_sync, request_id, fingerprint)


def _update_sync(request_id: str, status: str, execution_id: str | None) -> None:
    with _db() as db:
        db.execute(
            "UPDATE outbound_request SET status=?, execution_id=? WHERE request_id=?",
            (status, execution_id, request_id),
        )


async def update_outbound(
    request_id: str, status: str, execution_id: str | None = None
) -> None:
    await asyncio.to_thread(_update_sync, request_id, status, execution_id)


def _callback_sync(
    key: str, call_sid: str, phone: str, name: str, service_type: str, date: str | None
) -> bool:
    with _db() as db:
        before = db.total_changes
        db.execute(
            "INSERT OR IGNORE INTO callback_request (request_key,call_sid,phone,name,service_type,preferred_date) VALUES (?,?,?,?,?,?)",
            (key, call_sid, phone, name, service_type, date),
        )
        return db.total_changes > before


async def record_callback(
    call_sid: str, phone: str, name: str, service_type: str, date: str | None
) -> tuple[str, bool]:
    key = hashlib.sha256(
        f"{call_sid}|{phone}|{service_type.strip().casefold()}|{date or ''}".encode()
    ).hexdigest()[:32]
    fresh = await asyncio.to_thread(
        _callback_sync, key, call_sid, phone, name, service_type, date
    )
    return key, fresh


def _webhook_sync(execution_id: str, status: str) -> bool:
    with _db() as db:
        before = db.total_changes
        db.execute(
            "INSERT OR IGNORE INTO bolna_webhook (execution_id,status) VALUES (?,?)",
            (execution_id, status),
        )
        return db.total_changes > before


async def record_webhook(execution_id: str, status: str) -> bool:
    return await asyncio.to_thread(_webhook_sync, execution_id, status)
