"""Real email driver: sends one plain-text email through an SMTP server.

Settings come from the environment (or a local ``.env`` file, see
``.env.example``):

- ``LEADLOOP_EMAIL_DRIVER=smtp`` turns this driver on for ``leadloop send``
- ``LEADLOOP_SMTP_HOST`` the mail server, for example ``smtp.gmail.com``
- ``LEADLOOP_SMTP_PORT`` default ``587`` (or ``465`` when security is ``ssl``)
- ``LEADLOOP_SMTP_SECURITY`` ``starttls`` (default), ``ssl`` or ``none``
- ``LEADLOOP_SMTP_USER`` and ``LEADLOOP_SMTP_PASSWORD`` login details
- ``LEADLOOP_SMTP_FROM`` sender address (default: the user name)
"""

from __future__ import annotations

import os
import smtplib
import ssl
from collections.abc import Callable, Mapping
from email.message import EmailMessage

from .base import EmailDriver, SendResult

DEFAULT_TIMEOUT = 30
SECURITY_MODES = ("starttls", "ssl", "none")


class SMTPEmailDriver(EmailDriver):
    """Sends one plain-text email through a real SMTP server."""

    name = "smtp"

    def __init__(
        self,
        host: str = "",
        port: int = 587,
        username: str = "",
        password: str = "",
        from_addr: str = "",
        security: str = "starttls",
        timeout: float = DEFAULT_TIMEOUT,
        smtp_factory: Callable[[], smtplib.SMTP] | None = None,
    ) -> None:
        host = (host or "").strip()
        security = (security or "starttls").strip().lower()
        from_addr = (from_addr or username or "").strip()

        if not host:
            raise ValueError(
                "SMTP host is missing. Set LEADLOOP_SMTP_HOST in .env or the environment."
            )
        if security not in SECURITY_MODES:
            raise ValueError(
                f"Unknown SMTP security mode: {security!r}. "
                f"Use one of: {', '.join(SECURITY_MODES)}"
            )
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise ValueError(f"SMTP port must be a number, not {port!r}.") from None
        if not 1 <= port <= 65535:
            raise ValueError(f"SMTP port must be between 1 and 65535, not {port}.")
        if not from_addr:
            raise ValueError(
                "Sender address is missing. Set LEADLOOP_SMTP_FROM or LEADLOOP_SMTP_USER."
            )

        self.host = host
        self.port = port
        self.username = username or ""
        self.password = password or ""
        self.from_addr = from_addr
        self.security = security
        self.timeout = timeout
        self._smtp_factory = smtp_factory

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        smtp_factory: Callable[[], smtplib.SMTP] | None = None,
    ) -> SMTPEmailDriver:
        """Build a driver from the LEADLOOP_SMTP_* settings."""
        values = os.environ if env is None else env
        security = (values.get("LEADLOOP_SMTP_SECURITY") or "starttls").strip().lower()
        port_text = (values.get("LEADLOOP_SMTP_PORT") or "").strip()
        if not port_text:
            port = 465 if security == "ssl" else 587
        else:
            try:
                port = int(port_text)
            except ValueError:
                raise ValueError(
                    f"LEADLOOP_SMTP_PORT must be a number, not {port_text!r}."
                ) from None
        return cls(
            host=values.get("LEADLOOP_SMTP_HOST", ""),
            port=port,
            username=values.get("LEADLOOP_SMTP_USER", ""),
            password=values.get("LEADLOOP_SMTP_PASSWORD", ""),
            from_addr=values.get("LEADLOOP_SMTP_FROM", ""),
            security=security,
            smtp_factory=smtp_factory,
        )

    def _connect(self) -> smtplib.SMTP:
        if self._smtp_factory is not None:
            return self._smtp_factory()
        context = ssl.create_default_context()
        if self.security == "ssl":
            return smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=context
            )
        return smtplib.SMTP(self.host, self.port, timeout=self.timeout)

    def build_message(self, to: str, subject: str, body: str) -> EmailMessage:
        """Make the plain-text email for one lead."""
        message = EmailMessage()
        message["From"] = self.from_addr
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        return message

    def send_email(self, to: str, subject: str, body: str) -> SendResult:
        """Send one email. A network or mail server error returns ok=False."""
        message = self.build_message(to, subject, body)
        try:
            with self._connect() as smtp:
                smtp.ehlo()
                if self.security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as exc:
            return SendResult(ok=False, detail=f"SMTP error: {exc}")
        return SendResult(ok=True, detail=f"Sent to {to} via {self.host}:{self.port}")
