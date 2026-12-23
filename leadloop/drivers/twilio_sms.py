"""Real SMS driver: sends one text message with Twilio Programmable Messaging.

Settings come from the environment (or a local ``.env`` file, see
``.env.example``):

- ``LEADLOOP_SMS_DRIVER=twilio`` turns this driver on for ``leadloop send --channel sms``
- ``LEADLOOP_TWILIO_ACCOUNT_SID`` your Twilio Account SID (starts with ``AC``)
- ``LEADLOOP_TWILIO_AUTH_TOKEN`` your Twilio Auth Token
- ``LEADLOOP_TWILIO_SMS_FROM`` your Twilio SMS number in E.164 form
  (falls back to ``LEADLOOP_TWILIO_FROM``, the same number can send SMS and
  place calls)
"""

from __future__ import annotations

import base64
import os
from collections.abc import Callable, Mapping

from .base import SMSDriver, SendResult
from .twilio_voice import TWILIO_API_BASE, post_form

DEFAULT_TIMEOUT = 30


class TwilioSMSDriver(SMSDriver):
    """Sends one SMS through the Twilio REST API."""

    name = "twilio"

    def __init__(
        self,
        account_sid: str = "",
        auth_token: str = "",
        from_number: str = "",
        timeout: float = DEFAULT_TIMEOUT,
        http_post: Callable[..., tuple[int, str]] | None = None,
    ) -> None:
        account_sid = (account_sid or "").strip()
        auth_token = (auth_token or "").strip()
        from_number = (from_number or "").strip()

        if not account_sid:
            raise ValueError(
                "Twilio Account SID is missing. Set LEADLOOP_TWILIO_ACCOUNT_SID."
            )
        if not account_sid.startswith("AC"):
            raise ValueError("Twilio Account SID must start with 'AC'.")
        if not auth_token:
            raise ValueError("Twilio Auth Token is missing. Set LEADLOOP_TWILIO_AUTH_TOKEN.")
        if not from_number:
            raise ValueError(
                "Twilio SMS number is missing. Set LEADLOOP_TWILIO_SMS_FROM or LEADLOOP_TWILIO_FROM."
            )

        self.account_sid = account_sid
        self.auth_token = auth_token
        self.from_number = from_number
        self.timeout = timeout
        self._http_post = http_post or post_form

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        http_post: Callable[..., tuple[int, str]] | None = None,
    ) -> TwilioSMSDriver:
        """Build a driver from the LEADLOOP_TWILIO_* settings."""
        values = os.environ if env is None else env
        from_number = values.get("LEADLOOP_TWILIO_SMS_FROM") or values.get(
            "LEADLOOP_TWILIO_FROM", ""
        )
        return cls(
            account_sid=values.get("LEADLOOP_TWILIO_ACCOUNT_SID", ""),
            auth_token=values.get("LEADLOOP_TWILIO_AUTH_TOKEN", ""),
            from_number=from_number,
            http_post=http_post,
        )

    def send_sms(self, to: str, body: str) -> SendResult:
        """Send one SMS. A network or Twilio error returns ok=False."""
        to = (to or "").strip()
        if not to:
            return SendResult(ok=False, detail="Lead has no phone number.")

        url = f"{TWILIO_API_BASE}/Accounts/{self.account_sid}/Messages.json"
        data = {"To": to, "From": self.from_number, "Body": body}
        login = base64.b64encode(
            f"{self.account_sid}:{self.auth_token}".encode("utf-8")
        ).decode("ascii")
        headers = {
            "Authorization": f"Basic {login}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        try:
            status, reply = self._http_post(url, data, headers, self.timeout)
        except OSError as exc:
            return SendResult(ok=False, detail=f"Twilio error: {exc}")

        if not 200 <= status < 300:
            short = " ".join(reply.split())[:200]
            return SendResult(ok=False, detail=f"Twilio error: HTTP {status}: {short}")
        return SendResult(ok=True, detail=f"Sent to {to} via Twilio")
