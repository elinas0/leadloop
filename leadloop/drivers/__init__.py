"""Drivers for the outside services: email, SMS and voice calls.

Each driver has the same small set of functions. Demo mode uses the fake
drivers in ``fake.py``. The real SMTP email driver is in ``smtp_email.py``,
the real Twilio SMS driver is in ``twilio_sms.py`` and the real Twilio voice
driver is in ``twilio_voice.py``.
"""

from __future__ import annotations

import os

from .base import EmailDriver, SMSDriver, VoiceDriver
from .fake import FakeEmailDriver, FakeSMSDriver, FakeVoiceDriver


def make_email_driver(name: str | None = None) -> EmailDriver:
    """Return the email driver to use.

    ``name`` defaults to the ``LEADLOOP_EMAIL_DRIVER`` setting. ``fake`` (or
    empty) is demo mode. ``smtp`` uses the real SMTP driver and reads the
    ``LEADLOOP_SMTP_*`` settings.
    """
    if name is None:
        name = os.environ.get("LEADLOOP_EMAIL_DRIVER") or "fake"
    key = name.strip().lower()
    if key in ("", "fake", "demo"):
        return FakeEmailDriver()
    if key == "smtp":
        from .smtp_email import SMTPEmailDriver

        return SMTPEmailDriver.from_env()
    raise ValueError(f"Unknown email driver: {name!r}. Use 'fake' or 'smtp'.")


def make_sms_driver(name: str | None = None) -> SMSDriver:
    """Return the SMS driver to use.

    ``name`` defaults to the ``LEADLOOP_SMS_DRIVER`` setting. ``fake`` (or
    empty) is demo mode. ``twilio`` uses the real Twilio SMS driver and reads
    the ``LEADLOOP_TWILIO_*`` settings.
    """
    if name is None:
        name = os.environ.get("LEADLOOP_SMS_DRIVER") or "fake"
    key = name.strip().lower()
    if key in ("", "fake", "demo"):
        return FakeSMSDriver()
    if key == "twilio":
        from .twilio_sms import TwilioSMSDriver

        return TwilioSMSDriver.from_env()
    raise ValueError(f"Unknown SMS driver: {name!r}. Use 'fake' or 'twilio'.")


def make_voice_driver(name: str | None = None) -> VoiceDriver:
    """Return the voice driver to use.

    ``name`` defaults to the ``LEADLOOP_VOICE_DRIVER`` setting. ``fake`` (or
    empty) is demo mode. ``twilio`` uses the real Twilio driver and reads the
    ``LEADLOOP_TWILIO_*`` and ``LEADLOOP_PUBLIC_URL`` settings.
    """
    if name is None:
        name = os.environ.get("LEADLOOP_VOICE_DRIVER") or "fake"
    key = name.strip().lower()
    if key in ("", "fake", "demo"):
        return FakeVoiceDriver()
    if key == "twilio":
        from .twilio_voice import TwilioVoiceDriver

        return TwilioVoiceDriver.from_env()
    raise ValueError(f"Unknown voice driver: {name!r}. Use 'fake' or 'twilio'.")
