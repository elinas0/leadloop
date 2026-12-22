"""The lead model: one record for one person or company to contact."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

# The only statuses a lead may have.
STATUSES = (
    "new",            # imported, not contacted yet
    "bad_data",       # missing or unusable contact details
    "contacted",      # first email or SMS sent
    "called",         # voice call started
    "interested",     # lead said yes to a next step
    "not_interested", # lead said no
    "do_not_call",    # must not be contacted again
)


def utc_now_iso() -> str:
    """Return the current time in UTC as a text string, for example 2026-12-22T20:30:00+00:00."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_email(value: str) -> str:
    """Trim spaces and use lower-case letters, so the same address always looks the same."""
    return (value or "").strip().lower()


@dataclass
class Lead:
    """One lead. All text fields may be empty, except status."""

    name: str = ""
    email: str = ""
    phone: str = ""
    company: str = ""
    role: str = ""
    source: str = ""
    status: str = "new"
    id: int | None = None
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        self.name = (self.name or "").strip()
        self.email = normalize_email(self.email)
        self.phone = (self.phone or "").strip()
        self.company = (self.company or "").strip()
        self.role = (self.role or "").strip()
        self.source = (self.source or "").strip()
        if self.status not in STATUSES:
            raise ValueError(
                f"Unknown lead status: {self.status!r}. "
                f"Use one of: {', '.join(STATUSES)}"
            )

    def has_contact(self) -> bool:
        """True if the lead has an email address or a phone number."""
        return bool(self.email or self.phone)
