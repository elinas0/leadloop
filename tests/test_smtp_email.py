"""Tests for Step 7: the real SMTP email driver and .env settings."""

from __future__ import annotations

import os
import smtplib
from pathlib import Path

import pytest

from leadloop.cli import main
from leadloop.config import load_dotenv, parse_dotenv
from leadloop.db import connect, init_db
from leadloop.drivers import make_email_driver
from leadloop.drivers.base import SendResult
from leadloop.drivers.fake import FakeEmailDriver
from leadloop.drivers.smtp_email import SMTPEmailDriver
from leadloop.events import get_events
from leadloop.importer import import_leads, read_csv
from leadloop.pipeline import send_messages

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
    """Restore the environment after a test that changes it."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


class FakeSMTP:
    """Stand-in for smtplib.SMTP that records each call."""

    def __init__(self, calls, fail_on_send=None, fail_on_connect=None):
        self.calls = calls
        self.fail_on_send = fail_on_send
        self.fail_on_connect = fail_on_connect
        self.messages = []

    def __enter__(self):
        self.calls.append("enter")
        return self

    def __exit__(self, *exc_info):
        self.calls.append("exit")
        return False

    def ehlo(self):
        if self.fail_on_connect is not None:
            raise self.fail_on_connect
        self.calls.append("ehlo")

    def starttls(self, context=None):
        self.calls.append("starttls")
        assert context is not None

    def login(self, username, password):
        self.calls.append(("login", username, password))

    def send_message(self, message):
        if self.fail_on_send is not None:
            raise self.fail_on_send
        self.calls.append("send")
        self.messages.append(message)


def make_driver(calls, **kwargs):
    settings = dict(
        host="smtp.example.com",
        port=587,
        username="bot@example.com",
        password="app-password",
        from_addr="Elisha <bot@example.com>",
    )
    settings.update(kwargs)
    fake = FakeSMTP(calls, **{
        key: settings.pop(key)
        for key in ("fail_on_send", "fail_on_connect")
        if key in settings
    })
    driver = SMTPEmailDriver(smtp_factory=lambda: fake, **settings)
    return driver, fake


# --- the driver ------------------------------------------------------------

def test_smtp_driver_uses_starttls_login_and_sends():
    calls = []
    driver, fake = make_driver(calls)

    result = driver.send_email("ada@example.com", "Hello Ada", "Body text")

    assert result == SendResult(
        ok=True, detail="Sent to ada@example.com via smtp.example.com:587"
    )
    assert calls == [
        "enter",
        "ehlo",
        "starttls",
        "ehlo",
        ("login", "bot@example.com", "app-password"),
        "send",
        "exit",
    ]


def test_smtp_driver_builds_a_plain_text_email():
    driver, _ = make_driver([])
    message = driver.build_message("ada@example.com", "Hello Ada", "Body text")

    assert message["From"] == "Elisha <bot@example.com>"
    assert message["To"] == "ada@example.com"
    assert message["Subject"] == "Hello Ada"
    assert message.get_content_type() == "text/plain"
    assert message.get_content().strip() == "Body text"


def test_smtp_driver_ssl_mode_skips_starttls_and_login_when_no_user():
    calls = []
    driver, _ = make_driver(calls, port=465, security="ssl", username="")

    result = driver.send_email("ada@example.com", "Hello", "Body")

    assert result.ok is True
    assert calls == ["enter", "ehlo", "send", "exit"]


def test_smtp_driver_none_security_skips_starttls():
    calls = []
    driver, _ = make_driver(calls, port=25, security="none")

    result = driver.send_email("ada@example.com", "Hello", "Body")

    assert result.ok is True
    assert calls == [
        "enter",
        "ehlo",
        ("login", "bot@example.com", "app-password"),
        "send",
        "exit",
    ]


def test_smtp_driver_returns_ok_false_on_mail_server_error():
    calls = []
    driver, _ = make_driver(
        calls, fail_on_send=smtplib.SMTPRecipientsRefused({})
    )

    result = driver.send_email("ada@example.com", "Hello", "Body")

    assert result.ok is False
    assert result.detail.startswith("SMTP error:")
    assert "app-password" not in result.detail


def test_smtp_driver_returns_ok_false_when_server_is_unreachable():
    calls = []
    driver, _ = make_driver(
        calls, fail_on_connect=ConnectionRefusedError("connection refused")
    )

    result = driver.send_email("ada@example.com", "Hello", "Body")

    assert result.ok is False
    assert "connection refused" in result.detail
    assert "exit" in calls  # the connection was closed


def test_smtp_driver_rejects_bad_settings():
    with pytest.raises(ValueError, match="SMTP host is missing"):
        SMTPEmailDriver(host="", from_addr="bot@example.com")
    with pytest.raises(ValueError, match="Sender address is missing"):
        SMTPEmailDriver(host="smtp.example.com")
    with pytest.raises(ValueError, match="Unknown SMTP security mode"):
        SMTPEmailDriver(host="smtp.example.com", from_addr="a@b.com", security="tls")
    with pytest.raises(ValueError, match="port"):
        SMTPEmailDriver(host="smtp.example.com", from_addr="a@b.com", port=0)
    with pytest.raises(ValueError, match="port"):
        SMTPEmailDriver(host="smtp.example.com", from_addr="a@b.com", port="abc")


# --- settings from the environment -----------------------------------------

def test_from_env_reads_all_settings():
    driver = SMTPEmailDriver.from_env(
        {
            "LEADLOOP_SMTP_HOST": "smtp.example.com",
            "LEADLOOP_SMTP_PORT": "2525",
            "LEADLOOP_SMTP_SECURITY": "none",
            "LEADLOOP_SMTP_USER": "bot@example.com",
            "LEADLOOP_SMTP_PASSWORD": "secret",
            "LEADLOOP_SMTP_FROM": "Elisha <bot@example.com>",
        }
    )
    assert driver.host == "smtp.example.com"
    assert driver.port == 2525
    assert driver.security == "none"
    assert driver.username == "bot@example.com"
    assert driver.password == "secret"
    assert driver.from_addr == "Elisha <bot@example.com>"


def test_from_env_defaults_port_and_sender():
    starttls = SMTPEmailDriver.from_env(
        {"LEADLOOP_SMTP_HOST": "smtp.example.com", "LEADLOOP_SMTP_USER": "bot@example.com"}
    )
    assert starttls.port == 587
    assert starttls.security == "starttls"
    assert starttls.from_addr == "bot@example.com"

    ssl_driver = SMTPEmailDriver.from_env(
        {
            "LEADLOOP_SMTP_HOST": "smtp.example.com",
            "LEADLOOP_SMTP_SECURITY": "ssl",
            "LEADLOOP_SMTP_USER": "bot@example.com",
        }
    )
    assert ssl_driver.port == 465


def test_from_env_rejects_missing_host_and_bad_port():
    with pytest.raises(ValueError, match="SMTP host is missing"):
        SMTPEmailDriver.from_env({"LEADLOOP_SMTP_USER": "bot@example.com"})
    with pytest.raises(ValueError, match="LEADLOOP_SMTP_PORT"):
        SMTPEmailDriver.from_env(
            {
                "LEADLOOP_SMTP_HOST": "smtp.example.com",
                "LEADLOOP_SMTP_USER": "bot@example.com",
                "LEADLOOP_SMTP_PORT": "abc",
            }
        )


def test_make_email_driver_defaults_to_fake(clean_env):
    os.environ.pop("LEADLOOP_EMAIL_DRIVER", None)
    assert isinstance(make_email_driver(), FakeEmailDriver)
    assert isinstance(make_email_driver("demo"), FakeEmailDriver)
    assert isinstance(make_email_driver("fake"), FakeEmailDriver)


def test_make_email_driver_builds_smtp_driver_from_env(clean_env):
    os.environ["LEADLOOP_SMTP_HOST"] = "smtp.example.com"
    os.environ["LEADLOOP_SMTP_USER"] = "bot@example.com"
    os.environ["LEADLOOP_SMTP_PASSWORD"] = "secret"

    driver = make_email_driver("smtp")
    assert isinstance(driver, SMTPEmailDriver)
    assert driver.host == "smtp.example.com"

    os.environ["LEADLOOP_EMAIL_DRIVER"] = "smtp"
    assert isinstance(make_email_driver(), SMTPEmailDriver)


def test_make_email_driver_rejects_unknown_name_and_missing_host(clean_env):
    with pytest.raises(ValueError, match="Unknown email driver"):
        make_email_driver("carrier-pigeon")
    os.environ.pop("LEADLOOP_SMTP_HOST", None)
    with pytest.raises(ValueError, match="SMTP host is missing"):
        make_email_driver("smtp")


# --- the pipeline with the SMTP driver -------------------------------------

def test_send_messages_with_smtp_driver_sends_one_email_per_lead(conn):
    calls = []
    driver, fake = make_driver(calls)
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")

    summary = send_messages(conn, channel="email", template="first_touch", driver=driver)

    assert summary.sent == 10
    assert summary.failed == 0
    assert summary.driver == "smtp"
    assert len(fake.messages) == 10
    first = fake.messages[0]
    assert first["To"] == "ada.okafor@example.com"
    assert first["Subject"] == "Quick question for Northwind Dental"
    assert "Hi Ada Okafor," in first.get_content()
    assert conn.execute(
        "SELECT COUNT(*) FROM leads WHERE status = 'contacted'"
    ).fetchone()[0] == 10
    events = get_events(conn, 1)
    assert events[-1].type == "email_sent"
    assert events[-1].channel == "email"


def test_smtp_failure_leaves_leads_new(conn):
    calls = []
    driver, _ = make_driver(calls, fail_on_send=smtplib.SMTPServerDisconnected("gone"))
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")

    summary = send_messages(conn, channel="email", driver=driver)

    assert summary.sent == 0
    assert summary.failed == 10
    assert conn.execute(
        "SELECT COUNT(*) FROM leads WHERE status = 'new'"
    ).fetchone()[0] == 10
    assert [event.type for event in get_events(conn, 1)] == ["imported"]


# --- the command line sends live only when the setting asks for it ---------

def test_cli_send_uses_fake_driver_by_default(tmp_path, capsys, clean_env):
    os.environ.pop("LEADLOOP_EMAIL_DRIVER", None)
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["send", "--channel", "email", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(demo mode)" in out
    assert "Sent: 10" in out


def test_cli_send_with_smtp_setting_sends_real_email(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    sent = []
    fake = FakeSMTP(sent)

    def connect(host, port, timeout=None):
        fake.host = host
        fake.port = port
        return fake

    monkeypatch.setattr("leadloop.drivers.smtp_email.smtplib.SMTP", connect)
    monkeypatch.setenv("LEADLOOP_EMAIL_DRIVER", "smtp")
    monkeypatch.setenv("LEADLOOP_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("LEADLOOP_SMTP_USER", "bot@example.com")
    monkeypatch.setenv("LEADLOOP_SMTP_PASSWORD", "secret")

    code = main(["send", "--channel", "email", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(live, driver: smtp)" in out
    assert "Sent: 10" in out
    assert len(fake.messages) == 10
    assert fake.host == "smtp.example.com"
    assert fake.port == 587


def test_cli_send_reports_missing_smtp_settings(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    monkeypatch.setenv("LEADLOOP_EMAIL_DRIVER", "smtp")
    monkeypatch.delenv("LEADLOOP_SMTP_HOST", raising=False)

    code = main(["send", "--channel", "email", "--db", str(db)])
    err = capsys.readouterr().err

    assert code == 1
    assert "SMTP host is missing" in err


def test_cli_send_reads_settings_from_dotenv(tmp_path, capsys, monkeypatch, clean_env):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    (tmp_path / ".env").write_text(
        "LEADLOOP_EMAIL_DRIVER=smtp\n"
        "LEADLOOP_SMTP_HOST=smtp.example.com\n"
        "LEADLOOP_SMTP_USER=bot@example.com\n"
        "LEADLOOP_SMTP_PASSWORD=secret\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if key.startswith(("LEADLOOP_SMTP_", "LEADLOOP_EMAIL_DRIVER")):
            monkeypatch.delenv(key, raising=False)

    fake = FakeSMTP([])
    monkeypatch.setattr(
        "leadloop.drivers.smtp_email.smtplib.SMTP",
        lambda host, port, timeout=None: fake,
    )

    code = main(["send", "--channel", "email", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "(live, driver: smtp)" in out
    assert "Sent: 10" in out
    assert len(fake.messages) == 10
    assert os.environ["LEADLOOP_SMTP_HOST"] == "smtp.example.com"


# --- .env parsing ----------------------------------------------------------

def test_parse_dotenv_handles_comments_quotes_and_export():
    values = parse_dotenv(
        "# comment\n"
        "\n"
        "LEADLOOP_SMTP_HOST=smtp.example.com\n"
        "export LEADLOOP_SMTP_PORT=587\n"
        'LEADLOOP_SMTP_PASSWORD="app secret"\n'
        "LEADLOOP_SMTP_FROM='bot@example.com'\n"
        "not a setting\n"
        "=nokey\n"
    )
    assert values == {
        "LEADLOOP_SMTP_HOST": "smtp.example.com",
        "LEADLOOP_SMTP_PORT": "587",
        "LEADLOOP_SMTP_PASSWORD": "app secret",
        "LEADLOOP_SMTP_FROM": "bot@example.com",
    }


def test_load_dotenv_does_nothing_when_file_is_missing(tmp_path):
    assert load_dotenv(tmp_path / "missing.env") == {}


def test_load_dotenv_keeps_existing_environment_values(tmp_path, clean_env):
    os.environ["LEADLOOP_SMTP_HOST"] = "from-env.example.com"
    os.environ.pop("LEADLOOP_SMTP_USER", None)
    path = tmp_path / ".env"
    path.write_text(
        "LEADLOOP_SMTP_HOST=from-file.example.com\n"
        "LEADLOOP_SMTP_USER=bot@example.com\n",
        encoding="utf-8",
    )

    applied = load_dotenv(path)

    assert applied == {"LEADLOOP_SMTP_USER": "bot@example.com"}
    assert os.environ["LEADLOOP_SMTP_HOST"] == "from-env.example.com"
    assert os.environ["LEADLOOP_SMTP_USER"] == "bot@example.com"
