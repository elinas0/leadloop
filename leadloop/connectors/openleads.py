"""Connector: import the ``leads.csv`` file made by openleads.

openleads (https://github.com/elinas0/openleads) finds local businesses from
open data, removes chains, government, schools and unions, checks websites
and scores what is left. Its output file ``leads.csv`` has these columns:

    name, category, street, city, state, phone, website, owner_first_name,
    business_key, domain, has_website, domain_resolves, has_mx, score

openleads does not collect email addresses, so each lead here has a phone
number only. This connector maps one openleads row to one leadloop lead:

    leadloop field   comes from
    name             owner_first_name (empty when the row has no owner name)
    company          name (the business name)
    phone            phone, made E.164 when the country is known
    email            empty (openleads does not collect email)
    role             empty
    source           the source argument, default "openleads"
    imported event   score, category, website and business_key of the row

A row is a duplicate when its phone number is already saved, either from an
earlier import or from a row above it in the same file. Rows with no phone
and empty rows are skipped and counted.

The function commits.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from ..cleaning import country_code, normalize_phone
from ..db import insert_lead
from ..events import add_event
from ..models import Lead

DEFAULT_SOURCE = "openleads"

# Every column an openleads leads.csv file has.
OPENLEADS_COLUMNS = (
    "name",
    "category",
    "street",
    "city",
    "state",
    "phone",
    "website",
    "owner_first_name",
    "business_key",
    "domain",
    "has_website",
    "domain_resolves",
    "has_mx",
    "score",
)

# These columns must be in the header. They tell an openleads file apart from
# a plain leadloop CSV file.
REQUIRED_COLUMNS = ("name", "phone", "business_key")


@dataclass
class OpenleadsImportResult:
    """What happened during one openleads import."""

    total_rows: int = 0            # data rows in the file, not counting the header
    added: int = 0                 # new leads saved
    duplicates: int = 0            # rows skipped because the phone is already saved
    skipped_no_phone: int = 0      # rows with no phone number
    skipped_empty: int = 0         # rows with no data at all
    phones_not_converted: int = 0  # phones kept as written (no country, or bad format)
    lead_ids: list[int] = field(default_factory=list)


def _read_handle(handle) -> list[dict[str, str]]:
    """Read openleads rows from an open text file (or text stream)."""
    reader = csv.DictReader(handle)
    if reader.fieldnames is None:
        raise ValueError("The CSV file is empty or has no header row.")

    header = {(name or "").strip().lower() for name in reader.fieldnames}
    missing = [column for column in REQUIRED_COLUMNS if column not in header]
    if missing:
        raise ValueError(
            "This is not an openleads leads.csv file: missing column(s) "
            + ", ".join(missing)
            + ". For a plain lead list use: leadloop import <file>."
        )

    rows: list[dict[str, str]] = []
    for raw in reader:
        row = {column: "" for column in OPENLEADS_COLUMNS}
        for raw_name, value in raw.items():
            if raw_name is None:
                continue
            name = raw_name.strip().lower()
            if name in row:
                row[name] = (value or "").strip()
        rows.append(row)
    return rows


def read_openleads_csv(path: str | Path) -> list[dict[str, str]]:
    """Read an openleads ``leads.csv`` file and return one dict per row.

    Header names are compared in lower case. Missing optional columns are
    empty text. Raises ValueError when the file is empty or is not an
    openleads export.
    """
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return _read_handle(handle)


def read_openleads_text(text: str) -> list[dict[str, str]]:
    """Read openleads rows from text, for example the body of an uploaded file."""
    return _read_handle(io.StringIO(text, newline=""))


def map_openleads_row(
    row: dict[str, str],
    country: str | None = None,
    source: str = DEFAULT_SOURCE,
) -> tuple[dict[str, str], bool]:
    """Turn one openleads row into the fields of a leadloop lead.

    Returns ``(fields, phone_converted)``. ``phone_converted`` is False when
    the phone number was kept as written, because it is already in E.164
    form without a country, or because it needs a country code and none was
    given. Raises ValueError for an unsupported country code.
    """
    raw_phone = (row.get("phone") or "").strip()
    phone = raw_phone
    converted = False
    if raw_phone:
        normalized = normalize_phone(raw_phone, country)
        if normalized:
            phone = normalized
            converted = True
    fields = {
        "name": (row.get("owner_first_name") or "").strip(),
        "email": "",
        "phone": phone,
        "company": (row.get("name") or "").strip(),
        "role": "",
        "source": source,
    }
    return fields, converted


def describe_openleads_row(row: dict[str, str]) -> str:
    """Return a short text about an openleads row for the imported event."""
    parts: list[str] = []
    score = (row.get("score") or "").strip()
    if score:
        parts.append(f"score {score}")
    category = (row.get("category") or "").strip()
    if category:
        parts.append(category)
    website = (row.get("domain") or row.get("website") or "").strip()
    parts.append(f"website {website}" if website else "no website in the data")
    business_key = (row.get("business_key") or "").strip()
    if business_key:
        parts.append(f"key {business_key}")
    return ", ".join(parts)


def import_openleads(
    conn: sqlite3.Connection,
    rows: list[dict[str, str]],
    source: str = DEFAULT_SOURCE,
    country: str | None = None,
) -> OpenleadsImportResult:
    """Add the new openleads rows to the database and return the counts.

    - A row is a duplicate when its phone number is already saved, from an
      earlier import or from a row above it in the same file.
    - A row with no phone number is skipped: openleads has no email address.
    - When ``country`` is given, local phone numbers are saved in E.164 form
      (for example ``(540) 555-0101`` with ``US`` becomes ``+15405550101``).
      A phone that cannot be converted stays as written; ``leadloop clean``
      checks it later.

    Raises ValueError for an unsupported country code. This function commits.
    """
    country_code(country)  # fail early on an unsupported country code

    result = OpenleadsImportResult()
    existing_phones = {
        row["phone"]
        for row in conn.execute("SELECT phone FROM leads WHERE phone IS NOT NULL")
    }

    for row in rows:
        result.total_rows += 1

        if not any((row.get(column) or "").strip() for column in OPENLEADS_COLUMNS):
            result.skipped_empty += 1
            continue

        if not (row.get("phone") or "").strip():
            result.skipped_no_phone += 1
            continue

        fields, converted = map_openleads_row(row, country=country, source=source)
        if not converted:
            result.phones_not_converted += 1

        phone = fields["phone"]
        if phone in existing_phones:
            result.duplicates += 1
            continue

        lead = Lead(
            name=fields["name"],
            phone=phone,
            company=fields["company"],
            source=fields["source"],
        )
        lead_id = insert_lead(conn, lead)
        detail = describe_openleads_row(row)
        message = f"Imported from {source}"
        if detail:
            message += f" ({detail})"
        add_event(conn, lead_id, "imported", message)

        existing_phones.add(phone)
        result.added += 1
        result.lead_ids.append(lead_id)

    conn.commit()
    return result
