"""Safety limits: an hourly message cap and calling hours.

These limits apply to **real** drivers only. Demo mode (fake drivers) is
never limited, so a demo works at any time and with any number of leads.

Settings (environment or a local ``.env`` file):

- ``LEADLOOP_MAX_MESSAGES_PER_HOUR`` emails or SMS messages in the last
  60 minutes, per channel. Default 30. Set 0 for no limit.
- ``LEADLOOP_CALL_START_HOUR`` first local hour when real calls may start.
  Default 9 (9:00 local time).
- ``LEADLOOP_CALL_END_HOUR`` local hour when real calls must stop (the
  call run does nothing from this hour on). Default 18 (6:00 pm local time).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DEFAULT_MAX_MESSAGES_PER_HOUR = 30
DEFAULT_CALL_START_HOUR = 9
DEFAULT_CALL_END_HOUR = 18

MESSAGE_EVENT_TYPES = {"email": "email_sent", "sms": "sms_sent"}


@dataclass(frozen=True)
class Limits:
    """The safety limits for real sends and real calls."""

    max_messages_per_hour: int = DEFAULT_MAX_MESSAGES_PER_HOUR
    call_start_hour: int = DEFAULT_CALL_START_HOUR
    call_end_hour: int = DEFAULT_CALL_END_HOUR


def _env_int(values: Mapping[str, str], key: str, default: int) -> int:
    text = (values.get(key) or "").strip()
    if not text:
        return default
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"{key} must be a number, not {text!r}.") from None


def limits_from_env(env: Mapping[str, str] | None = None) -> Limits:
    """Build the limits from the LEADLOOP_* settings. Bad values raise ValueError."""
    values = os.environ if env is None else env
    limits = Limits(
        max_messages_per_hour=_env_int(
            values, "LEADLOOP_MAX_MESSAGES_PER_HOUR", DEFAULT_MAX_MESSAGES_PER_HOUR
        ),
        call_start_hour=_env_int(
            values, "LEADLOOP_CALL_START_HOUR", DEFAULT_CALL_START_HOUR
        ),
        call_end_hour=_env_int(
            values, "LEADLOOP_CALL_END_HOUR", DEFAULT_CALL_END_HOUR
        ),
    )
    if limits.max_messages_per_hour < 0:
        raise ValueError(
            "LEADLOOP_MAX_MESSAGES_PER_HOUR must be 0 (no limit) or more."
        )
    if not 0 <= limits.call_start_hour < 24:
        raise ValueError("LEADLOOP_CALL_START_HOUR must be between 0 and 23.")
    if not 1 <= limits.call_end_hour <= 24:
        raise ValueError("LEADLOOP_CALL_END_HOUR must be between 1 and 24.")
    if limits.call_start_hour >= limits.call_end_hour:
        raise ValueError(
            "LEADLOOP_CALL_START_HOUR must be before LEADLOOP_CALL_END_HOUR."
        )
    return limits


def local_now() -> datetime:
    """Return the current local time on this computer."""
    return datetime.now()


def messages_sent_in_last_hour(
    conn,
    channel: str,
    now: datetime | None = None,
) -> int:
    """Count the emails or SMS messages sent on one channel in the last 60 minutes."""
    event_type = MESSAGE_EVENT_TYPES.get(channel)
    if event_type is None:
        raise ValueError(f"Unknown channel: {channel!r}. Use 'email' or 'sms'.")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    cutoff = (
        moment.astimezone(timezone.utc) - timedelta(hours=1)
    ).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    count = conn.execute(
        "SELECT COUNT(*) FROM events "
        "WHERE type = ? AND channel = ? AND created_at >= ?",
        (event_type, channel, cutoff),
    ).fetchone()[0]
    return int(count)


def within_calling_hours(now: datetime | None = None, limits: Limits | None = None) -> bool:
    """True when the local time is inside the calling hours.

    The start hour is allowed; the end hour is not. For example, with the
    defaults 9 and 18, calls may start at 9:00 through 17:59 local time.
    """
    active = limits or Limits()
    moment = now or local_now()
    return active.call_start_hour <= moment.hour < active.call_end_hour
