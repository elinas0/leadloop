"""SQLite database: connection, schema, and saving leads."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .models import Lead, utc_now_iso

DEFAULT_DB_PATH = "leadloop.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL DEFAULT '',
    email      TEXT,
    phone      TEXT,
    company    TEXT NOT NULL DEFAULT '',
    role       TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'new',
    clean_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- One lead per email address and one lead per phone number.
CREATE UNIQUE INDEX IF NOT EXISTS idx_leads_email ON leads(email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone) WHERE phone IS NOT NULL;

-- One row for each action on a lead. The rows are the lead's history.
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    type       TEXT NOT NULL,
    channel    TEXT NOT NULL DEFAULT '',
    message    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_lead ON events(lead_id, id);

-- Answers collected during one real phone call, until the call ends.
CREATE TABLE IF NOT EXISTS call_answers (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id        INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    question_index INTEGER NOT NULL,
    answer         TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_call_answers_lead ON call_answers(lead_id, id);
"""


def db_path_from_env() -> str:
    """Return the database path from LEADLOOP_DB, or the default file name."""
    return os.environ.get("LEADLOOP_DB") or DEFAULT_DB_PATH


def connect(path: str | Path, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the SQLite database and return the connection.

    Set ``check_same_thread=False`` only when one connection is used by one
    request at a time across worker threads, as the HTTP API does.
    """
    conn = sqlite3.connect(str(path), check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create the tables and indexes if they do not exist yet, and add new columns to old files.

    Older database files get the ``clean_note`` column and the ``events`` table.
    """
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(leads)")}
    if "clean_note" not in columns:
        conn.execute("ALTER TABLE leads ADD COLUMN clean_note TEXT NOT NULL DEFAULT ''")
    conn.commit()


def insert_lead(conn: sqlite3.Connection, lead: Lead) -> int:
    """Save one lead and return its new id. The caller commits."""
    now = utc_now_iso()
    lead.created_at = lead.created_at or now
    lead.updated_at = now
    cur = conn.execute(
        """
        INSERT INTO leads (name, email, phone, company, role, source, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead.name,
            lead.email or None,
            lead.phone or None,
            lead.company,
            lead.role,
            lead.source,
            lead.status,
            lead.created_at,
            lead.updated_at,
        ),
    )
    lead.id = cur.lastrowid
    return int(cur.lastrowid)
