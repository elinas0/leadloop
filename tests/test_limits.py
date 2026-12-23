"""Tests for the safety limits: hourly message cap and calling hours."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from leadloop.cli import main
from leadloop.db import connect, init_db
from leadloop.drivers.base import CallResult, EmailDriver, SendResult, VoiceDriver
from leadloop.drivers.fake import FakeEmailDriver, FakeVoiceDriver
from leadloop.events import add_event, get_events
from leadloop.importer import import_leads, read_csv
from leadloop.limits import (
    Limits,
    limits_from_env,
    messages_sent_in_last_hour,
    within_calling_hours,
)
from leadloop.models import Lead
from leadloop.pipeline import run_calls, send_messages

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"


@pytest.fixture()
def conn(tmp_path: Path):
    connection = connect(tmp_path / "test.db")
    init_db(connection)
    yield connection
    connection.close()


class LiveEmailDriver(EmailDriver):
    """A stand-in for a real email driver: it records each address."""

    name = "live-email"

    def __init__(self) -> None:
        self.sent_to: list[str] = []

    def send_email(self, to: str, subject: str, body: str) -> SendResult:
        self.sent_to.append(to)
        return SendResult(ok=True, detail="sent")


class LiveVoiceDriver(VoiceDriver):
    """A stand-in for a real voice driver: it only places the call."""

    name = "live-voice"

    def __init__(self) -> None:
        self.called: list[str] = []

    def start_call(self, lead: Lead) -> CallResult:
        self.called.append(lead.phone)
        return CallResult(answered=False, in_progress=True, detail="placed")


def load_sample(conn) -> None:
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")


def status_count(conn, status: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM leads WHERE status = ?", (status,)
    ).fetchone()[0]


def twenty_leads(conn, tmp_path: Path, count: int = 20) -> None:
    lines = ["name,email,phone,company"]
    for number in range(1, count + 1):
        lines.append(
            f"Lead {number},lead{number}@example.com,+1 555 010 {1000 + number},Company {number}"
        )
    path = tmp_path / "many.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_leads(conn, read_csv(path), source="many")


# --- settings --------------------------------------------------------------


def test_limits_from_env_defaults():
    limits = limits_from_env({})
    assert limits == Limits(max_messages_per_hour=30, call_start_hour=9, call_end_hour=18)


def test_limits_from_env_reads_settings():
    limits = limits_from_env(
        {
            "LEADLOOP_MAX_MESSAGES_PER_HOUR": "5",
            "LEADLOOP_CALL_START_HOUR": "10",
            "LEADLOOP_CALL_END_HOUR": "17",
        }
    )
    assert limits.max_messages_per_hour == 5
    assert limits.call_start_hour == 10
    assert limits.call_end_hour == 17
    assert limits_from_env({"LEADLOOP_MAX_MESSAGES_PER_HOUR": "0"}).max_messages_per_hour == 0


def test_limits_from_env_rejects_bad_values():
    with pytest.raises(ValueError, match="must be a number"):
        limits_from_env({"LEADLOOP_MAX_MESSAGES_PER_HOUR": "many"})
    with pytest.raises(ValueError, match="0 \\(no limit\\) or more"):
        limits_from_env({"LEADLOOP_MAX_MESSAGES_PER_HOUR": "-1"})
    with pytest.raises(ValueError, match="CALL_START_HOUR"):
        limits_from_env({"LEADLOOP_CALL_START_HOUR": "24"})
    with pytest.raises(ValueError, match="CALL_END_HOUR"):
        limits_from_env({"LEADLOOP_CALL_END_HOUR": "0"})
    with pytest.raises(ValueError, match="must be before"):
        limits_from_env(
            {"LEADLOOP_CALL_START_HOUR": "18", "LEADLOOP_CALL_END_HOUR": "9"}
        )


# --- counting messages in the last hour ------------------------------------


def test_messages_sent_in_last_hour_counts_one_channel_only(conn):
    load_sample(conn)
    now = datetime.now(timezone.utc)
    add_event(conn, 1, "email_sent", "first_touch: hello", channel="email")
    add_event(conn, 2, "email_sent", "first_touch: hello", channel="email")
    add_event(conn, 3, "sms_sent", "first_touch: hello", channel="sms")
    add_event(conn, 4, "imported", "Imported", channel="")
    # An old email is outside the 60 minute window.
    add_event(conn, 5, "email_sent", "first_touch: old", channel="email")
    conn.execute("UPDATE events SET created_at = '2026-01-01T09:00:00+00:00' WHERE lead_id = 5")
    conn.commit()

    assert messages_sent_in_last_hour(conn, "email", now=now) == 2
    assert messages_sent_in_last_hour(conn, "sms", now=now) == 1
    with pytest.raises(ValueError, match="Unknown channel"):
        messages_sent_in_last_hour(conn, "fax")


# --- the hourly limit in the pipeline --------------------------------------


def test_live_send_stops_at_the_hourly_limit(conn):
    load_sample(conn)
    driver = LiveEmailDriver()

    summary = send_messages(
        conn,
        channel="email",
        driver=driver,
        limits=Limits(max_messages_per_hour=3),
    )

    assert summary.sent == 3
    assert summary.stopped_by_limit is True
    assert len(driver.sent_to) == 3
    assert status_count(conn, "new") == 7
    assert status_count(conn, "contacted") == 3


def test_second_live_send_in_the_same_hour_sends_nothing(conn):
    load_sample(conn)
    limits = Limits(max_messages_per_hour=3)

    send_messages(conn, channel="email", driver=LiveEmailDriver(), limits=limits)
    second = send_messages(
        conn, channel="email", driver=LiveEmailDriver(), limits=limits
    )

    assert second.sent == 0
    assert second.stopped_by_limit is True
    assert second.lead_ids == []
    assert status_count(conn, "new") == 7


def test_old_sends_do_not_count_toward_the_limit(conn):
    load_sample(conn)
    driver = LiveEmailDriver()
    send_messages(conn, channel="email", driver=driver, limits=Limits(max_messages_per_hour=3))
    conn.execute("UPDATE events SET created_at = '2026-01-01T09:00:00+00:00' WHERE type = 'email_sent'")
    conn.commit()

    summary = send_messages(
        conn, channel="email", driver=driver, limits=Limits(max_messages_per_hour=3)
    )

    assert summary.sent == 3
    assert summary.stopped_by_limit is True
    assert len(driver.sent_to) == 6


def test_zero_limit_setting_means_no_limit(conn):
    load_sample(conn)
    summary = send_messages(
        conn,
        channel="email",
        driver=LiveEmailDriver(),
        limits=Limits(max_messages_per_hour=0),
    )
    assert summary.sent == 10
    assert summary.stopped_by_limit is False


def test_demo_mode_ignores_the_limit(conn, tmp_path):
    twenty_leads(conn, tmp_path, count=40)
    summary = send_messages(
        conn,
        channel="email",
        driver=FakeEmailDriver(),
        limits=Limits(max_messages_per_hour=1),
    )
    assert summary.sent == 40
    assert summary.stopped_by_limit is False


# --- calling hours ---------------------------------------------------------


def test_within_calling_hours_uses_start_and_end_hour():
    limits = Limits(call_start_hour=9, call_end_hour=18)
    assert within_calling_hours(datetime(2026, 12, 23, 8, 59), limits) is False
    assert within_calling_hours(datetime(2026, 12, 23, 9, 0), limits) is True
    assert within_calling_hours(datetime(2026, 12, 23, 17, 59), limits) is True
    assert within_calling_hours(datetime(2026, 12, 23, 18, 0), limits) is False


def test_live_calls_are_blocked_outside_calling_hours(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    driver = LiveVoiceDriver()

    summary = run_calls(
        conn,
        driver=driver,
        now=datetime(2026, 12, 23, 20, 0),
        limits=Limits(call_start_hour=9, call_end_hour=18),
    )

    assert summary.called == 0
    assert summary.blocked_by_hours is True
    assert driver.called == []
    assert status_count(conn, "contacted") == 10
    assert [event.type for event in get_events(conn, 1)] == ["imported", "email_sent"]


def test_live_calls_run_inside_calling_hours(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    driver = LiveVoiceDriver()

    summary = run_calls(
        conn,
        limit=2,
        driver=driver,
        now=datetime(2026, 12, 23, 10, 30),
        limits=Limits(call_start_hour=9, call_end_hour=18),
    )

    assert summary.called == 2
    assert summary.blocked_by_hours is False
    assert len(driver.called) == 2
    assert status_count(conn, "called") == 2


def test_demo_calls_ignore_calling_hours(conn):
    load_sample(conn)
    send_messages(conn, channel="email")

    summary = run_calls(
        conn,
        driver=FakeVoiceDriver(),
        now=datetime(2026, 12, 23, 23, 0),
        limits=Limits(call_start_hour=9, call_end_hour=18),
    )

    assert summary.called == 8
    assert summary.blocked_by_hours is False


# --- the command line ------------------------------------------------------


def test_cli_send_reports_the_hourly_limit(tmp_path, capsys, monkeypatch):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    monkeypatch.setattr("leadloop.cli.make_email_driver", lambda: LiveEmailDriver())
    monkeypatch.setenv("LEADLOOP_EMAIL_DRIVER", "smtp")
    monkeypatch.setenv("LEADLOOP_MAX_MESSAGES_PER_HOUR", "2")

    code = main(["send", "--channel", "email", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Sent: 2" in out
    assert "Stopped by the hourly limit" in out


def test_cli_send_rejects_a_bad_limit_setting(tmp_path, capsys, monkeypatch):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    monkeypatch.setattr("leadloop.cli.make_email_driver", lambda: LiveEmailDriver())
    monkeypatch.setenv("LEADLOOP_EMAIL_DRIVER", "smtp")
    monkeypatch.setenv("LEADLOOP_MAX_MESSAGES_PER_HOUR", "lots")

    code = main(["send", "--channel", "email", "--db", str(db)])
    err = capsys.readouterr().err

    assert code == 1
    assert "LEADLOOP_MAX_MESSAGES_PER_HOUR must be a number" in err


def test_cli_call_reports_calling_hours(tmp_path, capsys, monkeypatch):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    main(["send", "--channel", "email", "--db", str(db)])
    capsys.readouterr()

    driver = LiveVoiceDriver()
    monkeypatch.setattr("leadloop.cli.make_voice_driver", lambda: driver)
    monkeypatch.setattr(
        "leadloop.limits.local_now", lambda: datetime(2026, 12, 23, 21, 0)
    )

    code = main(["call", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Calls started: 0" in out
    assert "Calls skipped: outside calling hours" in out
    assert driver.called == []
