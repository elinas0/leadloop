"""The history of each lead: one row in the events table for each action."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .models import utc_now_iso

# Every event type the system knows. The first two are written now;
# the others are for the steps that come next (contact, calls, notes).
EVENT_TYPES = (
    "imported",        # lead added from a CSV file
    "cleaned",         # email or phone changed, or the status was set by clean
    "email_sent",      # first email or a later email sent
    "sms_sent",        # SMS sent
    "call_started",    # voice call started
    "call_answered",   # the lead answered the call
    "call_result",     # the call ended and the answers were saved
    "note",            # a free-text note added by a person
)


@dataclass
class Event:
    """One thing that happened to one lead."""

    id: int | None
    lead_id: int
    type: str
    channel: str = ""
    message: str = ""
    created_at: str = ""


def add_event(
    conn: sqlite3.Connection,
    lead_id: int,
    event_type: str,
    message: str = "",
    channel: str = "",
) -> int:
    """Add one event for a lead and return its id. The caller commits."""
    if event_type not in EVENT_TYPES:
        raise ValueError(
            f"Unknown event type: {event_type!r}. "
            f"Use one of: {', '.join(EVENT_TYPES)}"
        )
    cur = conn.execute(
        "INSERT INTO events (lead_id, type, channel, message, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (lead_id, event_type, channel, message or "", utc_now_iso()),
    )
    return int(cur.lastrowid)


def get_events(conn: sqlite3.Connection, lead_id: int) -> list[Event]:
    """Return every event for one lead, oldest first."""
    rows = conn.execute(
        "SELECT id, lead_id, type, channel, message, created_at "
        "FROM events WHERE lead_id = ? ORDER BY id",
        (lead_id,),
    ).fetchall()
    return [
        Event(
            id=row["id"],
            lead_id=row["lead_id"],
            type=row["type"],
            channel=row["channel"],
            message=row["message"],
            created_at=row["created_at"],
        )
        for row in rows
    ]
