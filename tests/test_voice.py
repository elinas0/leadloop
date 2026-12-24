"""Tests for Step 8: real voice driver (Twilio), call script, status from answers."""

from __future__ import annotations

import base64
import os
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from leadloop.api import create_app
from leadloop.cli import main
from leadloop.db import connect, init_db
from leadloop.drivers import make_voice_driver
from leadloop.drivers.base import CallResult
from leadloop.drivers.fake import FakeVoiceDriver
from leadloop.drivers.twilio_voice import TwilioVoiceDriver
from leadloop.events import get_events
from leadloop.importer import import_leads, read_csv
from leadloop.models import Lead
from leadloop.pipeline import run_calls, send_messages
from leadloop.voice import (
    DEFAULT_SCRIPT_PATH,
    VoiceScript,
    closing_twiml,
    load_script,
    outcome_from_answers,
    parse_script,
    question_twiml,
    twilio_signature,
    verify_twilio_signature,
    voice_reply,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"


@pytest.fixture()
def conn(tmp_path: Path):
    connection = connect(tmp_path / "test.db")
    init_db(connection)
    yield connection
    connection.close()


@pytest.fixture()
def clean_env():
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


def script_for_tests() -> VoiceScript:
    return VoiceScript(greeting="Hello from {company}.", questions=("Question one?", "Question two?"))


def status_of(conn, lead_id: int) -> str:
    return conn.execute("SELECT status FROM leads WHERE id = ?", (lead_id,)).fetchone()[0]


def event_types(conn, lead_id: int) -> list[str]:
    return [event.type for event in get_events(conn, lead_id)]


def contacted_leads(conn) -> None:
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    send_messages(conn, channel="email")


# --- call script -----------------------------------------------------------

def test_default_call_script_loads_with_questions():
    script = load_script()
    assert len(script.questions) >= 2
    assert "yes" in script.interested_words
    assert "no" in script.not_interested_words
    assert DEFAULT_SCRIPT_PATH.is_file()


def test_parse_script_rejects_bad_content():
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_script("{nope")
    with pytest.raises(ValueError, match="JSON object"):
        parse_script("[]")
    with pytest.raises(ValueError, match="questions"):
        parse_script('{"questions": []}')
    with pytest.raises(ValueError, match="questions"):
        parse_script('{"questions": [""]}')
    with pytest.raises(ValueError, match="interested_words"):
        parse_script('{"questions": ["Hi?"], "interested_words": "yes"}')


def test_load_script_reports_missing_file(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        load_script(tmp_path / "missing.json")


def test_parse_script_uses_defaults_for_optional_fields():
    script = parse_script('{"questions": ["Are you still looking?"]}')
    assert script.greeting == ""
    assert script.closing == "Thank you for your time. Goodbye."
    assert script.interested_words == ("yes", "yeah", "yep", "sure")
    assert "not interested" in script.not_interested_words


# --- outcome from answers --------------------------------------------------

def test_outcome_from_first_answer_yes_is_interested():
    script = load_script()
    assert outcome_from_answers(script, ["Yes, we are still looking.", "Yes", "Yes"]) == "interested"
    assert outcome_from_answers(script, ["sure, tell me more"]) == "interested"


def test_outcome_from_first_answer_no_is_not_interested():
    script = load_script()
    assert outcome_from_answers(script, ["No, we already have a solution."]) == "not_interested"
    assert outcome_from_answers(script, ["I am not interested, thanks."]) == "not_interested"


def test_outcome_checks_not_interested_before_interested():
    script = VoiceScript(greeting="", questions=("Q?",), interested_words=("yes",), not_interested_words=("no",))
    assert outcome_from_answers(script, ["no, not yes"]) == "not_interested"


def test_outcome_uses_word_boundaries_and_ignores_other_questions():
    script = VoiceScript(greeting="", questions=("Q?",), interested_words=("yes",), not_interested_words=("no",))
    assert outcome_from_answers(script, ["yesterday was fine"]) == ""
    assert outcome_from_answers(script, ["maybe later"]) == ""
    # Only the first answer sets the outcome.
    assert outcome_from_answers(script, ["maybe", "no"]) == ""


def test_outcome_is_empty_without_answers():
    script = load_script()
    assert outcome_from_answers(script, []) == ""
    assert outcome_from_answers(script, ["", "Yes"]) == ""


# --- TwiML -----------------------------------------------------------------

def test_question_twiml_says_greeting_and_question_and_posts_back():
    script = script_for_tests()
    lead = Lead(id=1, name="Ada", company="Northwind Dental")
    xml = question_twiml(script, lead, 0, "https://example.com/voice/twilio?lead_id=1&step=1")

    root = ElementTree.fromstring(xml)
    says = [node.text for node in root.iter("Say")]
    assert says[0] == "Hello from Northwind Dental."
    assert says[1] == "Question one?"

    gather = root.find("Gather")
    assert gather is not None
    assert gather.get("input") == "speech"
    assert gather.get("method") == "POST"
    assert gather.get("actionOnEmptyResult") == "true"
    assert gather.get("action") == "https://example.com/voice/twilio?lead_id=1&step=1"


def test_question_twiml_uses_friendly_text_when_fields_are_empty():
    script = script_for_tests()
    xml = question_twiml(script, Lead(id=2), 0, "https://example.com/x")
    assert "Hello from your team." in xml


def test_question_twiml_escapes_text_and_skips_greeting_after_first_question():
    script = VoiceScript(greeting="Hi & welcome", questions=("Ready <now>?", "Next?"))
    xml = question_twiml(script, Lead(id=1), 1, "https://example.com/x")
    assert "&lt;now&gt;" not in xml  # question 1 is "Next?"
    assert "Next?" in xml
    assert "welcome" not in xml
    first = question_twiml(script, Lead(id=1), 0, "https://example.com/x")
    assert "Ready &lt;now&gt;?" in first
    assert "Hi &amp; welcome" in first


def test_closing_twiml_says_goodbye_and_hangs_up():
    xml = closing_twiml(script_for_tests(), Lead(id=1))
    assert "<Hangup/>" in xml
    assert "Thank you for your time. Goodbye." in xml


# --- voice_reply: the webhook logic ----------------------------------------

def test_voice_reply_asks_questions_then_saves_answers_and_status(conn):
    script = script_for_tests()
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    lead = Lead(id=1, name="Ada Okafor", company="Northwind Dental")

    start = voice_reply(conn, script, lead, step=0, speech="", base_url="https://x.test/voice/twilio")
    assert "Question one?" in start
    assert "step=1" in start
    assert event_types(conn, 1) == ["imported"]

    second = voice_reply(
        conn, script, lead, step=1, speech="Yes, we are still looking.",
        base_url="https://x.test/voice/twilio",
    )
    assert "Question two?" in second
    assert "step=2" in second
    assert event_types(conn, 1) == ["imported", "call_answered"]
    assert status_of(conn, 1) == "new"

    closing = voice_reply(
        conn, script, lead, step=2, speech="Yes, tomorrow works.",
        base_url="https://x.test/voice/twilio",
    )
    assert "<Hangup/>" in closing
    assert event_types(conn, 1) == ["imported", "call_answered", "call_result"]
    result_event = get_events(conn, 1)[-1]
    assert result_event.channel == "voice"
    assert result_event.message == (
        "Outcome: interested. Answers: Question one? -> Yes, we are still looking.; "
        "Question two? -> Yes, tomorrow works."
    )
    assert status_of(conn, 1) == "interested"
    assert conn.execute("SELECT COUNT(*) FROM call_answers").fetchone()[0] == 0


def test_voice_reply_sets_not_interested_for_no_answer(conn):
    script = script_for_tests()
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    lead = Lead(id=3, name="Ben Carter")

    voice_reply(conn, script, lead, step=1, speech="No, we already have a tool.", base_url="https://x.test/voice/twilio")
    voice_reply(conn, script, lead, step=2, speech="", base_url="https://x.test/voice/twilio")

    assert status_of(conn, 3) == "not_interested"


def test_voice_reply_without_clear_answer_keeps_lead_called(conn):
    script = script_for_tests()
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    lead = Lead(id=5, name="Dara")

    voice_reply(conn, script, lead, step=1, speech="", base_url="https://x.test/voice/twilio")
    voice_reply(conn, script, lead, step=2, speech="", base_url="https://x.test/voice/twilio")

    assert status_of(conn, 5) == "called"
    assert get_events(conn, 5)[-1].message.startswith("Outcome: unknown.")


def test_voice_reply_rejects_bad_step(conn):
    script = script_for_tests()
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    lead = Lead(id=1, name="Ada")
    with pytest.raises(ValueError, match="step"):
        voice_reply(conn, script, lead, step=-1, speech="", base_url="https://x.test")
    with pytest.raises(ValueError, match="step"):
        voice_reply(conn, script, lead, step=5, speech="", base_url="https://x.test")


# --- Twilio webhook signature ----------------------------------------------

def test_twilio_signature_matches_the_twilio_python_test_vector():
    # Same URL, parameters, token and expected signature as the Twilio
    # Python helper library test (tests/unit/test_request_validator.py).
    token = "12345"
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
        "Caller": "+14158675309",
    }
    expected = "RSOYDt4T1cUTdK1PDd93/VVr8B8="
    assert twilio_signature(token, url, params) == expected
    assert verify_twilio_signature(token, url, params, expected)
    assert not verify_twilio_signature(token, url, params, "wrong")
    assert not verify_twilio_signature(token, url, params, "")


# --- Twilio driver ---------------------------------------------------------

def twilio_driver(calls, reply=(201, '{"sid": "CA999"}')):
    def http_post(url, data, headers, timeout):
        calls.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
        if isinstance(reply, Exception):
            raise reply
        return reply

    return TwilioVoiceDriver(
        account_sid="AC123",
        auth_token="token-secret",
        from_number="+15550109999",
        public_url="https://abc.ngrok.app/",
        timeout=15,
        http_post=http_post,
    )


def test_twilio_driver_places_a_call():
    calls = []
    driver = twilio_driver(calls)
    lead = Lead(id=7, phone="+15550101001")

    result = driver.start_call(lead)

    assert result.in_progress is True
    assert result.error is False
    assert result.answered is False
    assert result.detail == "Call CA999 placed to +15550101001 via Twilio"
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://api.twilio.com/2010-04-01/Accounts/AC123/Calls.json"
    assert call["data"] == {
        "To": "+15550101001",
        "From": "+15550109999",
        "Url": "https://abc.ngrok.app/voice/twilio?lead_id=7&step=0",
    }
    assert call["timeout"] == 15
    expected_login = base64.b64encode(b"AC123:token-secret").decode()
    assert call["headers"]["Authorization"] == f"Basic {expected_login}"
    assert call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"


def test_twilio_driver_reports_http_error_without_leaking_token():
    calls = []
    driver = twilio_driver(calls, reply=(401, '{"message": "Authenticate"}'))
    result = driver.start_call(Lead(id=1, phone="+15550101001"))

    assert result.error is True
    assert result.in_progress is False
    assert result.detail == 'Twilio error: HTTP 401: {"message": "Authenticate"}'
    assert "token-secret" not in result.detail


def test_twilio_driver_reports_network_error_and_bad_json():
    driver = twilio_driver([], reply=OSError("network down"))
    result = driver.start_call(Lead(id=1, phone="+15550101001"))
    assert result.error is True
    assert "network down" in result.detail

    driver = twilio_driver([], reply=(200, "not json"))
    result = driver.start_call(Lead(id=1, phone="+15550101001"))
    assert result.error is True
    assert "not JSON" in result.detail


def test_twilio_driver_refuses_a_lead_without_phone():
    calls = []
    driver = twilio_driver(calls)
    result = driver.start_call(Lead(id=1, phone=""))

    assert result.error is True
    assert "no phone" in result.detail
    assert calls == []


def test_twilio_driver_rejects_bad_settings():
    good = dict(
        account_sid="AC123",
        auth_token="token",
        from_number="+15550109999",
        public_url="https://abc.ngrok.app",
    )
    for key, message in [
        ("account_sid", "Account SID"),
        ("auth_token", "Auth Token"),
        ("from_number", "caller number"),
        ("public_url", "Public URL"),
    ]:
        bad = dict(good)
        bad[key] = ""
        with pytest.raises(ValueError, match=message):
            TwilioVoiceDriver(**bad)
    with pytest.raises(ValueError, match="must start with 'AC'"):
        TwilioVoiceDriver(**{**good, "account_sid": "XX123"})
    with pytest.raises(ValueError, match="Public URL"):
        TwilioVoiceDriver(**{**good, "public_url": "abc.ngrok.app"})


def test_twilio_driver_from_env_reads_settings():
    driver = TwilioVoiceDriver.from_env(
        {
            "LEADLOOP_TWILIO_ACCOUNT_SID": "AC123",
            "LEADLOOP_TWILIO_AUTH_TOKEN": "token",
            "LEADLOOP_TWILIO_FROM": "+15550109999",
            "LEADLOOP_PUBLIC_URL": "https://abc.ngrok.app/",
        }
    )
    assert driver.account_sid == "AC123"
    assert driver.public_url == "https://abc.ngrok.app"
    assert driver.voice_url(Lead(id=4)) == "https://abc.ngrok.app/voice/twilio?lead_id=4&step=0"


def test_make_voice_driver_defaults_to_fake_and_builds_twilio(clean_env):
    os.environ.pop("LEADLOOP_VOICE_DRIVER", None)
    assert isinstance(make_voice_driver(), FakeVoiceDriver)
    assert isinstance(make_voice_driver("demo"), FakeVoiceDriver)

    os.environ["LEADLOOP_VOICE_DRIVER"] = "twilio"
    os.environ["LEADLOOP_TWILIO_ACCOUNT_SID"] = "AC123"
    os.environ["LEADLOOP_TWILIO_AUTH_TOKEN"] = "token"
    os.environ["LEADLOOP_TWILIO_FROM"] = "+15550109999"
    os.environ["LEADLOOP_PUBLIC_URL"] = "https://abc.ngrok.app"
    assert isinstance(make_voice_driver(), TwilioVoiceDriver)

    with pytest.raises(ValueError, match="Unknown voice driver"):
        make_voice_driver("smoke-signals")


# --- pipeline: status from answers and real (async) calls ------------------

def test_fake_calls_set_status_from_answers(conn):
    contacted_leads(conn)
    summary = run_calls(conn)

    assert summary.driver == "fake"
    assert summary.called == 8
    assert summary.answered == 8
    assert summary.interested == 6
    assert summary.not_interested == 2
    assert summary.failed == 0
    assert status_of(conn, 1) == "interested"
    assert status_of(conn, 2) == "interested"
    assert status_of(conn, 3) == "not_interested"
    assert status_of(conn, 6) == "contacted"  # email only, not called
    assert status_of(conn, 9) == "not_interested"
    assert event_types(conn, 1) == [
        "imported", "email_sent", "call_started", "call_answered", "call_result"
    ]


def test_twilio_calls_are_placed_and_lead_stays_called_until_webhook(conn):
    contacted_leads(conn)
    calls = []
    driver = twilio_driver(calls)

    # Inside the default calling hours (9:00 to 18:00), whatever the clock says.
    summary = run_calls(conn, driver=driver, now=datetime(2026, 12, 23, 10, 0))

    assert summary.driver == "twilio"
    assert summary.called == 8
    assert summary.answered == 0
    assert summary.failed == 0
    assert len(calls) == 8
    assert status_of(conn, 1) == "called"
    assert status_of(conn, 6) == "contacted"
    assert event_types(conn, 1) == ["imported", "email_sent", "call_started"]
    assert get_events(conn, 1)[-1].message == "Ringing +1 555 010 1001 (twilio)"


def test_failed_real_call_leaves_lead_contacted(conn):
    contacted_leads(conn)
    driver = twilio_driver([], reply=(500, "server error"))

    summary = run_calls(conn, driver=driver, now=datetime(2026, 12, 23, 10, 0))

    assert summary.called == 0
    assert summary.failed == 8
    assert status_of(conn, 1) == "contacted"
    events = get_events(conn, 1)
    assert [event.type for event in events] == [
        "imported", "email_sent", "call_started", "call_result"
    ]
    assert events[-1].message == "Call failed: Twilio error: HTTP 500: server error"

    # A later run can try the same leads again.
    retry = run_calls(
        conn,
        driver=twilio_driver([], reply=(201, '{"sid": "CA1"}')),
        now=datetime(2026, 12, 23, 10, 0),
    )
    assert retry.called == 8


# --- webhook over HTTP -----------------------------------------------------

@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(tmp_path / "api.db")
    with TestClient(app) as test_client:
        yield test_client


def ready_client(client) -> None:
    data = SAMPLE_CSV.read_bytes()
    assert client.post("/leads/import", files={"file": ("sample_leads.csv", data, "text/csv")}).status_code == 200
    assert client.post("/send", json={"channel": "email"}).status_code == 200


def answer_call(client, lead_id: int, answers: list[str]):
    assert client.post(f"/voice/twilio?lead_id={lead_id}&step=0").status_code == 200
    response = None
    for number, answer in enumerate(answers, start=1):
        response = client.post(
            f"/voice/twilio?lead_id={lead_id}&step={number}",
            data={"SpeechResult": answer},
        )
        assert response.status_code == 200
    return response


def test_twilio_webhook_runs_a_whole_call_for_interested_lead(client):
    ready_client(client)

    start = client.post("/voice/twilio?lead_id=1&step=0")
    assert start.status_code == 200
    assert start.headers["content-type"].startswith("application/xml")
    first = ElementTree.fromstring(start.text)
    assert "Are you still looking for help with new leads?" in start.text
    assert "Northwind Dental" in start.text
    assert first.find("Gather").get("action").endswith("/voice/twilio?lead_id=1&step=1")

    second = client.post("/voice/twilio?lead_id=1&step=1", data={"SpeechResult": "Yes, we are still looking."})
    assert second.status_code == 200
    assert "Is tomorrow afternoon a good time for a short call?" in second.text

    third = client.post("/voice/twilio?lead_id=1&step=2", data={"SpeechResult": "Yes, tomorrow works."})
    assert "Is this phone number the best way to reach you?" in third.text

    last = client.post("/voice/twilio?lead_id=1&step=3", data={"SpeechResult": "Yes, email is fine."})
    assert last.status_code == 200
    assert "<Hangup/>" in last.text

    detail = client.get("/leads/1").json()
    assert detail["status"] == "interested"
    assert [event["type"] for event in detail["events"]] == [
        "imported", "email_sent", "call_answered", "call_result"
    ]
    result = detail["events"][-1]
    assert result["channel"] == "voice"
    assert result["message"].startswith("Outcome: interested.")
    assert "Are you still looking for help with new leads? -> Yes, we are still looking." in result["message"]
    assert "Is this phone number the best way to reach you? -> Yes, email is fine." in result["message"]


def test_twilio_webhook_sets_not_interested_from_no_answer(client):
    ready_client(client)

    answer_call(client, 3, ["No, we already have a tool.", "No", "No"])

    assert client.get("/leads/3").json()["status"] == "not_interested"


def test_twilio_webhook_keeps_called_for_unclear_answers(client):
    ready_client(client)

    response = answer_call(client, 5, ["", "", ""])

    assert response.status_code == 200
    detail = client.get("/leads/5").json()
    assert detail["status"] == "called"
    assert detail["events"][-1]["message"].startswith("Outcome: unknown.")


def test_twilio_webhook_errors(client):
    ready_client(client)
    assert client.post("/voice/twilio?lead_id=999&step=0").status_code == 404
    bad_step = client.post("/voice/twilio?lead_id=1&step=9", data={"SpeechResult": "Yes"})
    assert bad_step.status_code == 400


def test_twilio_webhook_checks_the_signature_when_auth_token_is_set(client, monkeypatch):
    ready_client(client)
    token = "1234567890"
    public = "https://abc.ngrok.app"
    monkeypatch.setenv("LEADLOOP_TWILIO_AUTH_TOKEN", token)
    monkeypatch.setenv("LEADLOOP_PUBLIC_URL", public)

    path = "/voice/twilio?lead_id=2&step=0"
    params = {"CallSid": "CA123", "From": "+15550101002", "To": "+15550109999"}

    assert client.post(path, data=params).status_code == 403

    bad = client.post(path, data=params, headers={"X-Twilio-Signature": "wrong"})
    assert bad.status_code == 403
    assert "signature" in bad.json()["detail"]

    signature = twilio_signature(token, f"{public}{path}", params)
    ok = client.post(path, data=params, headers={"X-Twilio-Signature": signature})
    assert ok.status_code == 200
    assert "Are you still looking" in ok.text


# --- command line with the real driver -------------------------------------

def test_cli_call_with_twilio_driver_places_calls(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    main(["send", "--channel", "email", "--db", str(db)])
    capsys.readouterr()

    posted = []

    def fake_post(url, data, headers, timeout):
        posted.append((url, data))
        return 201, '{"sid": "CA777"}'

    monkeypatch.setattr("leadloop.drivers.twilio_voice.post_form", fake_post)
    monkeypatch.setenv("LEADLOOP_VOICE_DRIVER", "twilio")
    monkeypatch.setenv("LEADLOOP_TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("LEADLOOP_TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setenv("LEADLOOP_TWILIO_FROM", "+15550109999")
    monkeypatch.setenv("LEADLOOP_PUBLIC_URL", "https://abc.ngrok.app")
    monkeypatch.delenv("LEADLOOP_EMAIL_DRIVER", raising=False)
    # Inside the default calling hours (9:00 to 18:00), whatever the clock says.
    monkeypatch.setattr(
        "leadloop.limits.local_now", lambda: datetime(2026, 12, 23, 10, 0)
    )

    code = main(["call", "--limit", "2", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(live, driver: twilio)" in out
    assert "Calls started: 2" in out
    assert len(posted) == 2
    assert posted[0][1]["Url"] == "https://abc.ngrok.app/voice/twilio?lead_id=1&step=0"
    assert posted[0][1]["To"] == "+1 555 010 1001"

    conn = connect(db)
    try:
        assert conn.execute("SELECT status FROM leads WHERE id = 1").fetchone()[0] == "called"
        assert conn.execute("SELECT status FROM leads WHERE id = 3").fetchone()[0] == "contacted"
    finally:
        conn.close()


def test_cli_call_reports_missing_twilio_settings(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    main(["send", "--channel", "email", "--db", str(db)])
    capsys.readouterr()

    monkeypatch.setenv("LEADLOOP_VOICE_DRIVER", "twilio")
    for key in list(os.environ):
        if key.startswith(("LEADLOOP_TWILIO_", "LEADLOOP_PUBLIC_URL")):
            monkeypatch.delenv(key, raising=False)

    code = main(["call", "--db", str(db)])
    err = capsys.readouterr().err

    assert code == 1
    assert "Account SID" in err


def test_custom_driver_result_with_error_is_recorded(conn):
    class BrokenDriver(FakeVoiceDriver):
        def start_call(self, lead):
            return CallResult(answered=False, error=True, detail="boom")

    contacted_leads(conn)
    summary = run_calls(conn, driver=BrokenDriver())
    assert summary.failed == 8
    assert status_of(conn, 1) == "contacted"
    assert get_events(conn, 1)[-1].message == "Call failed: boom"
