"""The pipeline: send first contact, then run voice calls, and save the results.

Demo mode uses the fake drivers, so the whole pipeline runs with no keys
and no cost.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from .drivers.base import EmailDriver, SMSDriver, VoiceDriver
from .drivers.fake import FakeEmailDriver, FakeSMSDriver, FakeVoiceDriver
from .events import add_event
from .limits import (
    Limits,
    limits_from_env,
    messages_sent_in_last_hour,
    within_calling_hours,
)
from .models import Lead, utc_now_iso
from .voice import OUTCOME_STATUSES, format_call_result

# Email and SMS templates. Use {name}, {company} and {role} as placeholders.
TEMPLATES = {
    "first_touch": {
        "subject": "Quick question for {company}",
        "body": (
            "Hi {name},\n\n"
            "I am reaching out to {company} about following up with new leads "
            "by email and AI voice calls.\n\n"
            "Is that something you are looking at this quarter? "
            "If it is useful, reply with a time and I will show you a short demo.\n\n"
            "Thanks,\nElisha"
        ),
    },
}


class _Placeholders(dict):
    """Fills an unknown placeholder with empty text instead of failing."""

    def __missing__(self, key: str) -> str:
        return ""


def render_template(template_name: str, lead: Lead) -> tuple[str, str]:
    """Return the (subject, body) for one lead, with the placeholders filled."""
    if template_name not in TEMPLATES:
        raise ValueError(
            f"Unknown template: {template_name!r}. "
            f"Use one of: {', '.join(sorted(TEMPLATES))}"
        )
    values = _Placeholders(
        name=lead.name or "there",
        company=lead.company or "your team",
        role=lead.role or "",
        email=lead.email,
        phone=lead.phone,
    )
    template = TEMPLATES[template_name]
    return (
        template["subject"].format_map(values),
        template["body"].format_map(values),
    )


def _lead_from_row(row: sqlite3.Row) -> Lead:
    return Lead(
        id=row["id"],
        name=row["name"],
        email=row["email"] or "",
        phone=row["phone"] or "",
        company=row["company"],
        role=row["role"],
        source=row["source"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _check_limit(limit: int | None) -> None:
    if limit is not None and limit < 1:
        raise ValueError("--limit must be 1 or more.")


@dataclass
class SendSummary:
    """What happened during one send run."""

    channel: str
    template: str
    driver: str = "fake"
    sent: int = 0
    skipped_no_address: int = 0
    failed: int = 0
    stopped_by_limit: bool = False
    lead_ids: list[int] = field(default_factory=list)


@dataclass
class CallSummary:
    """What happened during one call run."""

    driver: str = "fake"
    called: int = 0
    answered: int = 0
    interested: int = 0
    not_interested: int = 0
    failed: int = 0
    blocked_by_hours: bool = False
    lead_ids: list[int] = field(default_factory=list)


def send_messages(
    conn: sqlite3.Connection,
    channel: str = "email",
    template: str = "first_touch",
    limit: int | None = None,
    driver: EmailDriver | SMSDriver | None = None,
    limits: Limits | None = None,
    now: datetime | None = None,
) -> SendSummary:
    """Send the first email or SMS to leads with status ``new``.

    - Only leads that have the needed address are sent (email or phone).
    - Each sent lead gets an ``email_sent`` or ``sms_sent`` event and status
      ``contacted``.
    - ``limit`` is the most leads to try in this run.
    - With no driver, the fake driver is used (demo mode).
    - With a real driver, the hourly message limit is checked
      (``LEADLOOP_MAX_MESSAGES_PER_HOUR``). Demo mode is never limited.

    This function commits.
    """
    if channel not in ("email", "sms"):
        raise ValueError(f"Unknown channel: {channel!r}. Use 'email' or 'sms'.")
    _check_limit(limit)
    if template not in TEMPLATES:
        raise ValueError(
            f"Unknown template: {template!r}. "
            f"Use one of: {', '.join(sorted(TEMPLATES))}"
        )
    if driver is None:
        driver = FakeEmailDriver() if channel == "email" else FakeSMSDriver()

    summary = SendSummary(channel=channel, template=template, driver=driver.name)
    event_type = "email_sent" if channel == "email" else "sms_sent"

    remaining: int | None = None
    if driver.name != "fake":
        active_limits = limits or limits_from_env()
        if active_limits.max_messages_per_hour > 0:
            already = messages_sent_in_last_hour(conn, channel, now=now)
            remaining = max(0, active_limits.max_messages_per_hour - already)

    rows = conn.execute(
        "SELECT * FROM leads WHERE status = 'new' ORDER BY id"
    ).fetchall()

    for row in rows:
        if limit is not None and (summary.sent + summary.failed) >= limit:
            break

        lead = _lead_from_row(row)
        address = lead.email if channel == "email" else lead.phone
        if not address:
            summary.skipped_no_address += 1
            continue

        if remaining is not None and (summary.sent + summary.failed) >= remaining:
            summary.stopped_by_limit = True
            break

        subject, body = render_template(template, lead)
        if channel == "email":
            result = driver.send_email(address, subject, body)  # type: ignore[union-attr]
            message = f"{template}: {subject}"
        else:
            result = driver.send_sms(address, body)  # type: ignore[union-attr]
            message = f"{template}: {body.splitlines()[0]}"

        if not result.ok:
            summary.failed += 1
            continue

        conn.execute(
            "UPDATE leads SET status = 'contacted', updated_at = ? WHERE id = ?",
            (utc_now_iso(), lead.id),
        )
        add_event(conn, lead.id, event_type, message, channel=channel)
        summary.sent += 1
        summary.lead_ids.append(int(lead.id))

    conn.commit()
    return summary


def run_calls(
    conn: sqlite3.Connection,
    limit: int | None = None,
    driver: VoiceDriver | None = None,
    limits: Limits | None = None,
    now: datetime | None = None,
) -> CallSummary:
    """Call leads with status ``contacted`` that have a phone number.

    For each lead:
    - write a ``call_started`` event and start the call;
    - demo drivers answer right away: write ``call_answered`` (when the lead
      answers) and ``call_result`` events;
    - set the lead status from the answers: ``interested``,
      ``not_interested``, or ``called`` when there is no clear answer;
    - a real driver such as Twilio only places the call: the lead becomes
      ``called``, and the webhook saves the answers and sets the final
      status when the call ends;
    - when a call cannot be placed, write a ``call_result`` event with the
      error and leave the lead ``contacted``.

    ``limit`` is the most leads to try in this run. With no driver, the fake
    voice driver is used (demo mode). A real driver only runs inside the
    calling hours (``LEADLOOP_CALL_START_HOUR`` to ``LEADLOOP_CALL_END_HOUR``,
    local time); demo mode always runs. This function commits.
    """
    _check_limit(limit)
    if driver is None:
        driver = FakeVoiceDriver()

    mode = "demo mode" if driver.name == "fake" else driver.name
    summary = CallSummary(driver=driver.name)

    if driver.name != "fake":
        active_limits = limits or limits_from_env()
        if not within_calling_hours(now, active_limits):
            summary.blocked_by_hours = True
            return summary

    rows = conn.execute(
        "SELECT * FROM leads WHERE status = 'contacted' AND phone IS NOT NULL ORDER BY id"
    ).fetchall()

    for row in rows:
        if limit is not None and (summary.called + summary.failed) >= limit:
            break

        lead = _lead_from_row(row)
        add_event(
            conn,
            lead.id,
            "call_started",
            f"Ringing {lead.phone} ({mode})",
            channel="voice",
        )
        result = driver.start_call(lead)

        if result.error:
            add_event(
                conn,
                lead.id,
                "call_result",
                f"Call failed: {result.detail}",
                channel="voice",
            )
            summary.failed += 1
            continue

        if result.in_progress:
            conn.execute(
                "UPDATE leads SET status = 'called', updated_at = ? WHERE id = ?",
                (utc_now_iso(), lead.id),
            )
            summary.called += 1
            summary.lead_ids.append(int(lead.id))
            continue

        if result.answered:
            add_event(conn, lead.id, "call_answered", "Call answered", channel="voice")

        add_event(
            conn,
            lead.id,
            "call_result",
            format_call_result(result.outcome, result.answers),
            channel="voice",
        )

        status = result.outcome if result.outcome in OUTCOME_STATUSES else "called"
        conn.execute(
            "UPDATE leads SET status = ?, updated_at = ? WHERE id = ?",
            (status, utc_now_iso(), lead.id),
        )

        summary.called += 1
        summary.lead_ids.append(int(lead.id))
        if result.answered:
            summary.answered += 1
        if result.outcome == "interested":
            summary.interested += 1
        elif result.outcome == "not_interested":
            summary.not_interested += 1

    conn.commit()
    return summary


def run_demo(
    conn: sqlite3.Connection,
    limit: int | None = None,
) -> tuple[SendSummary, CallSummary]:
    """Run the whole demo with fake drivers: first email, then calls.

    ``limit`` applies to the send run and to the call run separately.
    This function commits.
    """
    send_summary = send_messages(
        conn, channel="email", template="first_touch", limit=limit
    )
    call_summary = run_calls(conn, limit=limit)
    return send_summary, call_summary
