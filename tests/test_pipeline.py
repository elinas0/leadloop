"""Tests for Step 5: fake drivers and demo mode."""

from __future__ import annotations

from pathlib import Path

import pytest

from leadloop.cli import main
from leadloop.db import connect, init_db
from leadloop.drivers.fake import (
    SAMPLE_QUESTIONS,
    FakeEmailDriver,
    FakeSMSDriver,
    FakeVoiceDriver,
)
from leadloop.events import get_events
from leadloop.importer import import_leads, read_csv
from leadloop.models import Lead
from leadloop.pipeline import render_template, run_calls, run_demo, send_messages

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"


@pytest.fixture()
def conn(tmp_path: Path):
    connection = connect(tmp_path / "test.db")
    init_db(connection)
    yield connection
    connection.close()


def status_of(conn, lead_id: int) -> str:
    return conn.execute("SELECT status FROM leads WHERE id = ?", (lead_id,)).fetchone()[0]


def event_types(conn, lead_id: int) -> list[str]:
    return [event.type for event in get_events(conn, lead_id)]


def load_sample(conn) -> None:
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")


def write_csv(tmp_path: Path, text: str, name: str = "leads.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def twenty_leads_csv(tmp_path: Path) -> Path:
    lines = ["name,email,phone,company"]
    for number in range(1, 21):
        lines.append(
            f"Lead {number},lead{number}@example.com,+1 555 010 {1000 + number},Company {number}"
        )
    return write_csv(tmp_path, "\n".join(lines) + "\n", name="twenty.csv")


# --- fake drivers ----------------------------------------------------------

def test_fake_email_driver_always_succeeds():
    result = FakeEmailDriver().send_email("ada@example.com", "Hello", "Body text")
    assert result.ok is True
    assert "ada@example.com" in result.detail
    assert "not really sent" in result.detail


def test_fake_sms_driver_always_succeeds():
    result = FakeSMSDriver().send_sms("+15550101001", "Hello")
    assert result.ok is True
    assert "+15550101001" in result.detail
    assert "not really sent" in result.detail


def test_fake_voice_driver_gives_same_result_every_time():
    driver = FakeVoiceDriver()
    lead = Lead(id=1, name="Ada", phone="+15550101001")

    first = driver.start_call(lead)
    second = driver.start_call(lead)

    assert first == second
    assert first.answered is True
    assert first.outcome == "interested"
    assert len(first.answers) == len(SAMPLE_QUESTIONS) == 3
    assert [question for question, _ in first.answers] == list(SAMPLE_QUESTIONS)
    assert all(answer for _, answer in first.answers)


def test_fake_voice_driver_gives_a_mix_of_outcomes():
    driver = FakeVoiceDriver()
    outcomes = [
        driver.start_call(Lead(id=lead_id, phone="+15550101001")).outcome
        for lead_id in range(1, 7)
    ]
    assert outcomes == [
        "interested",
        "interested",
        "not_interested",
        "interested",
        "interested",
        "not_interested",
    ]


def test_fake_voice_driver_uses_lead_answers_for_not_interested():
    result = FakeVoiceDriver().start_call(Lead(id=3, phone="+15550101003"))
    assert result.outcome == "not_interested"
    assert result.answers[0] == (
        "Are you still looking for help with this?",
        "No, we already have a solution.",
    )


# --- templates -------------------------------------------------------------

def test_render_template_fills_name_and_company():
    lead = Lead(name="Ada Okafor", company="Northwind Dental", role="Owner")
    subject, body = render_template("first_touch", lead)

    assert subject == "Quick question for Northwind Dental"
    assert body.startswith("Hi Ada Okafor,")
    assert "Northwind Dental" in body


def test_render_template_uses_friendly_words_when_fields_are_empty():
    subject, body = render_template("first_touch", Lead())
    assert subject == "Quick question for your team"
    assert body.startswith("Hi there,")


def test_render_template_rejects_unknown_template():
    with pytest.raises(ValueError, match="Unknown template"):
        render_template("does_not_exist", Lead())


# --- send ------------------------------------------------------------------

def test_send_email_contacts_every_new_lead(conn):
    load_sample(conn)
    summary = send_messages(conn, channel="email", template="first_touch")

    assert summary.sent == 10
    assert summary.skipped_no_address == 0
    assert summary.failed == 0
    assert summary.lead_ids == list(range(1, 11))

    for lead_id in range(1, 11):
        assert status_of(conn, lead_id) == "contacted"
        assert event_types(conn, lead_id) == ["imported", "email_sent"]

    event = get_events(conn, 1)[1]
    assert event.channel == "email"
    assert event.message == "first_touch: Quick question for Northwind Dental"


def test_send_email_twice_does_not_contact_the_same_lead_again(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    second = send_messages(conn, channel="email")

    assert second.sent == 0
    assert second.skipped_no_address == 0
    assert event_types(conn, 1) == ["imported", "email_sent"]


def test_send_respects_limit(conn):
    load_sample(conn)
    summary = send_messages(conn, channel="email", limit=3)

    assert summary.sent == 3
    assert summary.lead_ids == [1, 2, 3]
    assert status_of(conn, 1) == "contacted"
    assert status_of(conn, 4) == "new"
    assert event_types(conn, 4) == ["imported"]


def test_send_sms_skips_leads_without_a_phone(conn):
    load_sample(conn)
    summary = send_messages(conn, channel="sms")

    # The sample file has 8 leads with a phone number and 2 with email only.
    assert summary.sent == 8
    assert summary.skipped_no_address == 2
    assert summary.lead_ids == [1, 2, 3, 4, 5, 7, 8, 9]

    assert status_of(conn, 1) == "contacted"
    assert status_of(conn, 6) == "new"
    sms_event = get_events(conn, 1)[1]
    assert sms_event.type == "sms_sent"
    assert sms_event.channel == "sms"
    assert sms_event.message.startswith("first_touch: Hi Ada Okafor,")


def test_send_skips_bad_data_leads(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,email,phone\nAda Okafor,ada@example.com,\nBen Carter,not-an-email,12-34\n",
    )
    import_leads(conn, read_csv(path))
    conn.execute("UPDATE leads SET status = 'bad_data' WHERE id = 2")
    conn.commit()

    summary = send_messages(conn, channel="email")
    assert summary.sent == 1
    assert summary.lead_ids == [1]
    assert status_of(conn, 2) == "bad_data"
    assert event_types(conn, 2) == ["imported"]


def test_send_rejects_unknown_channel_template_and_bad_limit(conn):
    load_sample(conn)
    with pytest.raises(ValueError, match="Unknown channel"):
        send_messages(conn, channel="fax")
    with pytest.raises(ValueError, match="Unknown template"):
        send_messages(conn, template="nope")
    with pytest.raises(ValueError, match="--limit"):
        send_messages(conn, limit=0)


def test_failed_send_leaves_lead_new(conn):
    class FailingEmailDriver(FakeEmailDriver):
        def send_email(self, to, subject, body):
            from leadloop.drivers.base import SendResult

            return SendResult(ok=False, detail="Mailbox full")

    load_sample(conn)
    summary = send_messages(conn, channel="email", driver=FailingEmailDriver())

    assert summary.sent == 0
    assert summary.failed == 10
    assert status_of(conn, 1) == "new"
    assert event_types(conn, 1) == ["imported"]


# --- calls -----------------------------------------------------------------

def test_calls_reach_called_status_with_fake_results(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    summary = run_calls(conn)

    # 8 leads have a phone; the 2 email-only leads stay contacted.
    assert summary.called == 8
    assert summary.answered == 8
    assert summary.interested == 6
    assert summary.not_interested == 2
    assert summary.lead_ids == [1, 2, 3, 4, 5, 7, 8, 9]

    for lead_id in (1, 2, 3, 4, 5, 7, 8, 9):
        expected = "not_interested" if lead_id % 3 == 0 else "interested"
        assert status_of(conn, lead_id) == expected
        assert event_types(conn, lead_id) == [
            "imported",
            "email_sent",
            "call_started",
            "call_answered",
            "call_result",
        ]
    for lead_id in (6, 10):
        assert status_of(conn, lead_id) == "contacted"
        assert event_types(conn, lead_id) == ["imported", "email_sent"]


def test_call_events_have_channel_message_and_answers(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    run_calls(conn, limit=1)

    events = get_events(conn, 1)
    started, answered, result = events[2], events[3], events[4]

    assert started.channel == "voice"
    assert started.message == "Ringing +1 555 010 1001 (demo mode)"
    assert answered.channel == "voice"
    assert answered.message == "Call answered"
    assert result.channel == "voice"
    assert result.message.startswith("Outcome: interested.")
    assert "Are you still looking for help with this? -> Yes, we are still looking." in result.message
    assert len(get_events(conn, 2)) == 2  # not called: limit was 1


def test_calls_respect_limit_and_skip_leads_not_contacted(conn):
    load_sample(conn)
    send_messages(conn, channel="email", limit=4)
    summary = run_calls(conn, limit=2)

    assert summary.called == 2
    assert summary.lead_ids == [1, 2]
    assert status_of(conn, 3) == "contacted"
    assert status_of(conn, 4) == "contacted"
    assert status_of(conn, 5) == "new"


def test_calls_twice_do_not_call_a_lead_again(conn):
    load_sample(conn)
    send_messages(conn, channel="email")
    run_calls(conn)
    second = run_calls(conn)
    assert second.called == 0
    assert len(get_events(conn, 1)) == 5


def test_calls_reject_bad_limit(conn):
    with pytest.raises(ValueError, match="--limit"):
        run_calls(conn, limit=0)


# --- full demo -------------------------------------------------------------

def test_demo_takes_twenty_leads_from_new_to_called(conn, tmp_path):
    path = twenty_leads_csv(tmp_path)
    assert import_leads(conn, read_csv(path)).added == 20

    send_summary, call_summary = run_demo(conn)

    assert send_summary.sent == 20
    assert call_summary.called == 20
    assert call_summary.interested + call_summary.not_interested == 20

    for lead_id in range(1, 21):
        expected = "not_interested" if lead_id % 3 == 0 else "interested"
        assert status_of(conn, lead_id) == expected
        assert event_types(conn, lead_id) == [
            "imported",
            "email_sent",
            "call_started",
            "call_answered",
            "call_result",
        ]


def test_demo_with_limit(conn, tmp_path):
    import_leads(conn, read_csv(twenty_leads_csv(tmp_path)))
    send_summary, call_summary = run_demo(conn, limit=5)

    assert send_summary.sent == 5
    assert call_summary.called == 5
    assert status_of(conn, 5) == "interested"
    assert status_of(conn, 6) == "new"


# --- command line ----------------------------------------------------------

def test_cli_send_and_call_commands(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["send", "--channel", "email", "--template", "first_touch", "--db", str(db)])
    out = capsys.readouterr().out
    assert code == 0
    assert "(demo mode)" in out
    assert "Sent: 10" in out
    assert "Skipped (no email address): 0" in out

    code = main(["call", "--limit", "10", "--db", str(db)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Calls started: 8" in out
    assert "Answered: 8" in out
    assert "Interested: 6" in out
    assert "Not interested: 2" in out


def test_cli_demo_command_takes_twenty_leads_to_called(tmp_path, capsys):
    db = tmp_path / "cli.db"
    csv_path = twenty_leads_csv(tmp_path)
    main(["import", str(csv_path), "--db", str(db)])
    capsys.readouterr()

    code = main(["demo", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Sent: 20" in out
    assert "Calls started: 20" in out

    conn = connect(db)
    statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM leads")}
    conn.close()
    assert statuses == {"interested", "not_interested"}


def test_cli_send_unknown_template_returns_error(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["send", "--template", "nope", "--db", str(db)])
    err = capsys.readouterr().err
    assert code == 1
    assert "Unknown template" in err


def test_cli_send_bad_limit_returns_error(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["send", "--limit", "0", "--db", str(db)])
    err = capsys.readouterr().err
    assert code == 1
    assert "--limit must be 1 or more" in err
