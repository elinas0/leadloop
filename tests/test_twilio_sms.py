"""Tests for the real Twilio SMS driver and the SMS driver setting."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from leadloop.cli import main
from leadloop.db import connect, init_db
from leadloop.drivers import make_sms_driver
from leadloop.drivers.base import SendResult
from leadloop.drivers.fake import FakeSMSDriver
from leadloop.drivers.twilio_sms import TwilioSMSDriver
from leadloop.events import get_events
from leadloop.importer import import_leads, read_csv
from leadloop.pipeline import send_messages

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"

SETTINGS = {
    "LEADLOOP_TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
    "LEADLOOP_TWILIO_AUTH_TOKEN": "secret-token",
    "LEADLOOP_TWILIO_FROM": "+15550109999",
}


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


class FakePost:
    """Stand-in for the HTTP POST helper: records each call."""

    def __init__(self, status: int = 201, body: str = '{"sid": "SM123"}', error=None):
        self.status = status
        self.body = body
        self.error = error
        self.calls: list[dict] = []

    def __call__(self, url, data, headers, timeout):
        self.calls.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
        if self.error is not None:
            raise self.error
        return self.status, self.body


def make_driver(post=None, **overrides):
    settings = dict(
        account_sid=SETTINGS["LEADLOOP_TWILIO_ACCOUNT_SID"],
        auth_token=SETTINGS["LEADLOOP_TWILIO_AUTH_TOKEN"],
        from_number=SETTINGS["LEADLOOP_TWILIO_FROM"],
        http_post=post or FakePost(),
    )
    settings.update(overrides)
    return TwilioSMSDriver(**settings)


# --- the driver ------------------------------------------------------------


def test_twilio_sms_driver_posts_message_to_the_api():
    post = FakePost()
    driver = make_driver(post)

    result = driver.send_sms("+15550101001", "Hello Ada")

    assert result == SendResult(ok=True, detail="Sent to +15550101001 via Twilio")
    assert len(post.calls) == 1
    call = post.calls[0]
    assert call["url"] == (
        f"https://api.twilio.com/2010-04-01/Accounts/{SETTINGS['LEADLOOP_TWILIO_ACCOUNT_SID']}/Messages.json"
    )
    assert call["data"] == {
        "To": "+15550101001",
        "From": "+15550109999",
        "Body": "Hello Ada",
    }
    login = base64.b64encode(
        f"{SETTINGS['LEADLOOP_TWILIO_ACCOUNT_SID']}:secret-token".encode()
    ).decode()
    assert call["headers"]["Authorization"] == f"Basic {login}"
    assert call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"


def test_twilio_sms_driver_returns_error_on_http_error():
    post = FakePost(status=400, body='{"message": "The To number is not valid"}')
    result = make_driver(post).send_sms("+15550101001", "Hi")

    assert result.ok is False
    assert result.detail.startswith("Twilio error: HTTP 400:")
    assert "secret-token" not in result.detail


def test_twilio_sms_driver_returns_error_on_network_problem():
    post = FakePost(error=OSError("network down"))
    result = make_driver(post).send_sms("+15550101001", "Hi")

    assert result.ok is False
    assert "network down" in result.detail


def test_twilio_sms_driver_rejects_a_lead_without_phone():
    post = FakePost()
    result = make_driver(post).send_sms("", "Hi")

    assert result.ok is False
    assert "no phone number" in result.detail
    assert post.calls == []


def test_twilio_sms_driver_rejects_bad_settings():
    with pytest.raises(ValueError, match="Account SID is missing"):
        make_driver(account_sid="")
    with pytest.raises(ValueError, match="must start with 'AC'"):
        make_driver(account_sid="XX123")
    with pytest.raises(ValueError, match="Auth Token is missing"):
        make_driver(auth_token="")
    with pytest.raises(ValueError, match="SMS number is missing"):
        make_driver(from_number="")


def test_from_env_reads_settings_and_falls_back_to_the_voice_number():
    driver = TwilioSMSDriver.from_env(SETTINGS)
    assert driver.account_sid == SETTINGS["LEADLOOP_TWILIO_ACCOUNT_SID"]
    assert driver.auth_token == "secret-token"
    assert driver.from_number == "+15550109999"

    own = TwilioSMSDriver.from_env({**SETTINGS, "LEADLOOP_TWILIO_SMS_FROM": "+15550108888"})
    assert own.from_number == "+15550108888"


# --- choosing the driver ---------------------------------------------------


def test_make_sms_driver_defaults_to_fake(clean_env):
    os.environ.pop("LEADLOOP_SMS_DRIVER", None)
    assert isinstance(make_sms_driver(), FakeSMSDriver)
    assert isinstance(make_sms_driver("demo"), FakeSMSDriver)
    assert isinstance(make_sms_driver("fake"), FakeSMSDriver)


def test_make_sms_driver_builds_twilio_driver_from_env(clean_env):
    for key, value in SETTINGS.items():
        os.environ[key] = value

    assert isinstance(make_sms_driver("twilio"), TwilioSMSDriver)

    os.environ["LEADLOOP_SMS_DRIVER"] = "twilio"
    driver = make_sms_driver()
    assert isinstance(driver, TwilioSMSDriver)
    assert driver.from_number == "+15550109999"


def test_make_sms_driver_rejects_unknown_name(clean_env):
    with pytest.raises(ValueError, match="Unknown SMS driver"):
        make_sms_driver("carrier-pigeon")


# --- the pipeline and the command line -------------------------------------


def test_send_messages_with_twilio_sms_driver_sends_one_text_per_lead(conn):
    post = FakePost()
    driver = make_driver(post)
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")

    summary = send_messages(conn, channel="sms", template="first_touch", driver=driver)

    # The sample file has 8 leads with a phone number and 2 with email only.
    assert summary.sent == 8
    assert summary.skipped_no_address == 2
    assert summary.failed == 0
    assert summary.driver == "twilio"
    assert len(post.calls) == 8
    first = post.calls[0]
    assert first["data"]["To"] == "+1 555 010 1001"
    assert first["data"]["Body"].startswith("Hi Ada Okafor,")
    events = get_events(conn, 1)
    assert events[-1].type == "sms_sent"
    assert events[-1].channel == "sms"


def test_twilio_sms_failure_leaves_leads_new(conn):
    post = FakePost(status=500, body="server error")
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")

    summary = send_messages(conn, channel="sms", driver=make_driver(post))

    assert summary.sent == 0
    assert summary.failed == 8
    assert conn.execute(
        "SELECT COUNT(*) FROM leads WHERE status = 'new'"
    ).fetchone()[0] == 10
    assert [event.type for event in get_events(conn, 1)] == ["imported"]


def test_cli_send_uses_fake_sms_driver_by_default(tmp_path, capsys, clean_env):
    os.environ.pop("LEADLOOP_SMS_DRIVER", None)
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["send", "--channel", "sms", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(demo mode)" in out
    assert "Sent: 8" in out


def test_cli_send_with_sms_setting_sends_real_sms(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    post = FakePost()
    monkeypatch.setattr("leadloop.drivers.twilio_sms.post_form", post)
    monkeypatch.setenv("LEADLOOP_SMS_DRIVER", "twilio")
    for key, value in SETTINGS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("LEADLOOP_MAX_MESSAGES_PER_HOUR", "3")

    code = main(["send", "--channel", "sms", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(live, driver: twilio)" in out
    assert "Sent: 3" in out
    assert "Stopped by the hourly limit" in out
    assert len(post.calls) == 3


def test_cli_send_reports_missing_sms_settings(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    monkeypatch.setenv("LEADLOOP_SMS_DRIVER", "twilio")
    for key in ("LEADLOOP_TWILIO_ACCOUNT_SID", "LEADLOOP_TWILIO_AUTH_TOKEN", "LEADLOOP_TWILIO_FROM", "LEADLOOP_TWILIO_SMS_FROM"):
        monkeypatch.delenv(key, raising=False)

    code = main(["send", "--channel", "sms", "--db", str(db)])
    err = capsys.readouterr().err

    assert code == 1
    assert "Twilio Account SID is missing" in err
