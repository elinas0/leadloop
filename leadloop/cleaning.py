"""Check and clean lead contact details.

- Email: trim, lower-case, and check the format.
- Phone: convert to the one standard format, E.164 (for example +2348031234567).
- Bad rows: a lead with no usable email or phone gets the status ``bad_data``
  and a short note that says why.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .events import add_event
from .models import normalize_email, utc_now_iso

# Country codes for local phone numbers that have no country code.
# The value is the dialing code without the plus sign.
COUNTRY_CODES = {
    "NG": "234",
    "US": "1",
    "CA": "1",
    "GB": "44",
    "GH": "233",
    "KE": "254",
    "ZA": "27",
    "IN": "91",
    "AU": "61",
    "DE": "49",
    "FR": "33",
    "IE": "353",
    "PH": "63",
    "PK": "92",
}

_LOCAL_PART_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
_DOMAIN_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_PHONE_SEPARATORS_RE = re.compile(r"[\s().\-/]")


@dataclass
class CleanSummary:
    """What happened during one clean run."""

    checked: int = 0          # leads with status new or bad_data
    ok: int = 0               # leads that have a usable email or phone (status new)
    bad_data: int = 0         # leads with no usable contact (status bad_data)
    emails_fixed: int = 0     # valid email, but written in a different way
    emails_removed: int = 0   # invalid email cleared
    phones_fixed: int = 0     # valid phone, but written in a different way
    phones_removed: int = 0   # invalid phone cleared
    updated: int = 0          # lead rows changed in the database


def country_code(value: str | None) -> str | None:
    """Return the dialing code for a two-letter country code, or None.

    Raises ValueError for a country code that is not supported.
    """
    if value is None or not str(value).strip():
        return None
    code = str(value).strip().upper()
    if code not in COUNTRY_CODES:
        raise ValueError(
            f"Unsupported country: {value!r}. "
            f"Use one of: {', '.join(sorted(COUNTRY_CODES))}."
        )
    return COUNTRY_CODES[code]


def is_valid_email(value: str) -> bool:
    """True if the text looks like a usable email address.

    This checks the format only. It does not contact a mail server.
    """
    value = normalize_email(value)
    if not value or len(value) > 254 or ".." in value:
        return False
    if value.count("@") != 1:
        return False

    local, domain = value.split("@")
    if not local or len(local) > 64 or not _LOCAL_PART_RE.match(local):
        return False
    if local.startswith(".") or local.endswith("."):
        return False

    labels = domain.split(".")
    if len(labels) < 2:
        return False
    if not all(_DOMAIN_LABEL_RE.match(label) for label in labels):
        return False
    # The last part (the top-level domain) must be letters only, at least 2 of them.
    return len(labels[-1]) >= 2 and labels[-1].isalpha()


def _valid_e164(candidate: str) -> str | None:
    """Check one candidate in the form +digits and return it, or None."""
    digits = candidate[1:]
    if not digits.isdigit():
        return None
    if digits[0] == "0":
        return None
    if not (8 <= len(digits) <= 15):
        return None
    return candidate


def normalize_phone(value: str, default_country: str | None = None) -> str | None:
    """Return the phone number in E.164 form (for example +2348031234567), or None.

    Accepted input:
    - numbers that start with +, or with 00, in any common separator style;
    - local numbers, when ``default_country`` is given as a two-letter code
      such as ``NG`` or ``US``. A leading 0 is removed, and numbers that
      already start with the country code are kept as they are.

    Returns None when the value is empty, has letters, or has a bad length.
    Raises ValueError for an unsupported country code.
    """
    raw = (value or "").strip()
    if not raw:
        return None

    code = country_code(default_country)
    text = raw

    # 00 is another way to write the + sign.
    if text.startswith("00"):
        text = "+" + text[2:]

    if text.startswith("+"):
        digits = _PHONE_SEPARATORS_RE.sub("", text[1:])
        if not digits.isdigit():
            return None
        return _valid_e164("+" + digits)

    digits = _PHONE_SEPARATORS_RE.sub("", text)
    if not digits.isdigit() or code is None:
        return None

    if digits.startswith(code) and len(digits) >= len(code) + 7:
        candidate = "+" + digits
    else:
        national = digits[1:] if digits.startswith("0") else digits
        candidate = "+" + code + national
    return _valid_e164(candidate)


def clean_leads(conn: sqlite3.Connection, default_country: str | None = None) -> CleanSummary:
    """Check and clean all leads with status ``new`` or ``bad_data``.

    - Valid emails are lower-cased. Invalid ones are cleared, with a note.
    - Valid phones are changed to E.164. Invalid ones are cleared, with a note.
    - If an email or phone is already used by another lead, it is cleared,
      with a note, so that one contact belongs to one lead.
    - A lead with no usable email and no usable phone gets status ``bad_data``.
    - Leads with other statuses are not touched.

    This function commits.
    """
    summary = CleanSummary()
    country_code(default_country)  # fail early on an unsupported country code

    rows = conn.execute(
        "SELECT id, email, phone, status, clean_note FROM leads "
        "WHERE status IN ('new', 'bad_data') ORDER BY id"
    ).fetchall()

    # Contacts held by leads outside this clean run (for example, contacted
    # leads), plus contacts claimed by leads already checked in this run.
    # Raw values on leads not checked yet are not conflicts; the lower id
    # keeps the contact, and the other lead is cleaned next.
    scope_ids = {r["id"] for r in rows}
    taken_emails = {
        r["email"]: r["id"]
        for r in conn.execute("SELECT id, email FROM leads WHERE email IS NOT NULL")
        if r["id"] not in scope_ids
    }
    taken_phones = {
        r["phone"]: r["id"]
        for r in conn.execute("SELECT id, phone FROM leads WHERE phone IS NOT NULL")
        if r["id"] not in scope_ids
    }

    plan: list[tuple[int, str | None, str | None, str, str, bool, str]] = []

    for row in rows:
        summary.checked += 1
        lead_id = row["id"]
        old_email = row["email"] or ""
        old_phone = row["phone"] or ""
        notes: list[str] = []

        # --- email ---
        new_email: str | None = None
        if old_email:
            candidate = normalize_email(old_email)
            if not is_valid_email(candidate):
                notes.append("invalid email")
            elif taken_emails.get(candidate, lead_id) != lead_id:
                notes.append("email already used by another lead")
            else:
                new_email = candidate

        # --- phone ---
        new_phone: str | None = None
        phone_text = old_phone.strip()
        if phone_text:
            candidate_phone = normalize_phone(phone_text, default_country)
            if candidate_phone is None:
                notes.append("invalid phone")
            elif taken_phones.get(candidate_phone, lead_id) != lead_id:
                notes.append("phone already used by another lead")
            else:
                new_phone = candidate_phone

        # Keep this lead's good values for the leads checked after it.
        if new_email:
            taken_emails[new_email] = lead_id
        if new_phone:
            taken_phones[new_phone] = lead_id

        status = "new" if (new_email or new_phone) else "bad_data"
        note = "; ".join(notes)
        if status == "bad_data" and not note:
            # Keep an earlier reason (for example "invalid email; invalid phone")
            # when the bad values have already been cleared.
            note = row["clean_note"] or "no email or phone"

        # --- counts ---
        if status == "bad_data":
            summary.bad_data += 1
        else:
            summary.ok += 1
        if old_email and new_email is None:
            summary.emails_removed += 1
        elif new_email is not None and new_email != old_email:
            summary.emails_fixed += 1
        if old_phone and new_phone is None:
            summary.phones_removed += 1
        elif new_phone is not None and new_phone != old_phone:
            summary.phones_fixed += 1

        changed = (
            (new_email or "") != old_email
            or (new_phone or "") != old_phone
            or status != row["status"]
            or note != row["clean_note"]
        )
        if changed:
            summary.updated += 1

        # A short history line for each change, for example:
        # "phone: +1 555 010 1001 -> +15550101001".
        changes: list[str] = []
        if (new_email or "") != old_email:
            changes.append(f"email: {old_email} -> {new_email}" if new_email else "email removed")
        if (new_phone or "") != old_phone:
            changes.append(f"phone: {old_phone} -> {new_phone}" if new_phone else "phone removed")
        if status != row["status"]:
            changes.append(f"status: {row['status']} -> {status}")
        event_message = "; ".join(changes)
        if notes:
            event_message = f"{event_message} ({'; '.join(notes)})" if event_message else f"({'; '.join(notes)})"
        plan.append((lead_id, new_email, new_phone, status, note, changed, event_message))

    # Save in two steps. First clear the in-scope rows, so a phone or email
    # that moves from one spelling to another never breaks the unique index.
    # Then write the clean values.
    conn.executemany(
        "UPDATE leads SET email = NULL, phone = NULL WHERE id = ?",
        [(lead_id,) for lead_id, *_ in plan],
    )
    for lead_id, new_email, new_phone, status, note, changed, event_message in plan:
        if changed:
            conn.execute(
                "UPDATE leads SET email = ?, phone = ?, status = ?, clean_note = ?, updated_at = ? "
                "WHERE id = ?",
                (new_email, new_phone, status, note, utc_now_iso(), lead_id),
            )
            add_event(conn, lead_id, "cleaned", event_message)
        else:
            conn.execute(
                "UPDATE leads SET email = ?, phone = ? WHERE id = ?",
                (new_email, new_phone, lead_id),
            )

    conn.commit()
    return summary
