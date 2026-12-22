"""Read a CSV file of leads and add the new ones to the database."""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .db import insert_lead
from .events import add_event
from .models import Lead, normalize_email

# The lead fields that a CSV file may contain.
KNOWN_COLUMNS = ("name", "email", "phone", "company", "role", "source")

# Other common header names for the same fields.
HEADER_ALIASES = {
    "full_name": "name",
    "fullname": "name",
    "contact_name": "name",
    "e_mail": "email",
    "email_address": "email",
    "phone_number": "phone",
    "phone_no": "phone",
    "mobile": "phone",
    "organization": "company",
    "company_name": "company",
    "job_title": "role",
    "title": "role",
    "position": "role",
}


@dataclass
class ImportResult:
    """What happened during one import."""

    total_rows: int = 0   # data rows in the file, not counting the header
    added: int = 0        # new leads saved
    duplicates: int = 0   # rows skipped because the email or phone is already saved
    skipped_no_contact: int = 0  # rows with no email and no phone
    skipped_empty: int = 0       # rows with no data at all


def _clean_header(value: str) -> str:
    """Turn 'Full Name' or 'e-mail' into 'full_name' or 'e_mail'."""
    return re.sub(r"[\s\-]+", "_", (value or "").strip().lower()).strip("_")


def _read_handle(handle) -> list[dict[str, str]]:
    """Read CSV rows from an open text file (or text stream)."""
    reader = csv.DictReader(handle)
    if reader.fieldnames is None:
        raise ValueError("The CSV file is empty or has no header row.")

    column_map: dict[str, str] = {}
    for raw_name in reader.fieldnames:
        name = _clean_header(raw_name)
        name = HEADER_ALIASES.get(name, name)
        if name in KNOWN_COLUMNS and name not in column_map.values():
            column_map[raw_name] = name

    if not column_map:
        raise ValueError(
            "The CSV header has none of these columns: "
            + ", ".join(KNOWN_COLUMNS)
            + "."
        )

    rows: list[dict[str, str]] = []
    for raw in reader:
        row = {column: "" for column in KNOWN_COLUMNS}
        for raw_name, column in column_map.items():
            row[column] = (raw.get(raw_name) or "").strip()
        rows.append(row)
    return rows


def read_csv(path: str | Path) -> list[dict[str, str]]:
    """Read the CSV file and return one dict per row, with only the known columns.

    Unknown columns are ignored. Missing columns are filled with empty text.
    Raises ValueError when the file is empty or has none of the known columns.
    """
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return _read_handle(handle)


def read_csv_text(text: str) -> list[dict[str, str]]:
    """Read CSV rows from text, for example the body of an uploaded file."""
    return _read_handle(io.StringIO(text, newline=""))


def import_leads(
    conn: sqlite3.Connection,
    rows: list[dict[str, str]],
    source: str = "",
) -> ImportResult:
    """Add the new leads to the database and return the counts.

    A row is a duplicate when its email or its phone is already saved,
    either from an earlier import or from a row above it in the same file.
    This function commits.
    """
    result = ImportResult()

    existing_emails = {
        r["email"]
        for r in conn.execute("SELECT email FROM leads WHERE email IS NOT NULL")
    }
    existing_phones = {
        r["phone"]
        for r in conn.execute("SELECT phone FROM leads WHERE phone IS NOT NULL")
    }

    for row in rows:
        result.total_rows += 1

        if not any(row.get(column, "").strip() for column in KNOWN_COLUMNS):
            result.skipped_empty += 1
            continue

        email = normalize_email(row.get("email", ""))
        phone = (row.get("phone") or "").strip()

        if not email and not phone:
            result.skipped_no_contact += 1
            continue

        if (email and email in existing_emails) or (phone and phone in existing_phones):
            result.duplicates += 1
            continue

        lead = Lead(
            name=row.get("name", ""),
            email=email,
            phone=phone,
            company=row.get("company", ""),
            role=row.get("role", ""),
            source=row.get("source", "") or source,
        )
        lead_id = insert_lead(conn, lead)
        message = f"Imported from {lead.source}" if lead.source else "Imported"
        add_event(conn, lead_id, "imported", message)

        if email:
            existing_emails.add(email)
        if phone:
            existing_phones.add(phone)
        result.added += 1

    conn.commit()
    return result
