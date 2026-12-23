"""Drivers for the outside services: email, SMS and voice calls.

Each driver has the same small set of functions. Demo mode uses the fake
drivers in ``fake.py``. The real SMTP email driver is in ``smtp_email.py``.
"""

from __future__ import annotations

import os

from .base import EmailDriver
from .fake import FakeEmailDriver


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
