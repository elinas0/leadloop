"""Real voice driver: starts an outbound call with Twilio Programmable Voice.

Settings come from the environment (or a local ``.env`` file, see
``.env.example``):

- ``LEADLOOP_VOICE_DRIVER=twilio`` turns this driver on for ``leadloop call``
- ``LEADLOOP_TWILIO_ACCOUNT_SID`` your Twilio Account SID (starts with ``AC``)
- ``LEADLOOP_TWILIO_AUTH_TOKEN`` your Twilio Auth Token
- ``LEADLOOP_TWILIO_FROM`` your Twilio phone number in E.164 form
- ``LEADLOOP_PUBLIC_URL`` the public address of your leadloop server, for
  example an ngrok tunnel like ``https://abc123.ngrok.app``. Twilio calls
  the webhook at ``/voice/twilio`` on this address to read the questions
  and to send the answers back.

The call is placed right away. The answers come later, one by one, to the
webhook on ``leadloop serve``. There they are saved and the lead status is
set.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping

from ..models import Lead
from .base import CallResult, VoiceDriver

TWILIO_API_BASE = "https://api.twilio.com/2010-04-01"
DEFAULT_TIMEOUT = 30


def post_form(
    url: str, data: dict[str, str], headers: dict[str, str], timeout: float
) -> tuple[int, str]:
    """POST a form to the Twilio API and return (status code, reply text)."""
    body = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


class TwilioVoiceDriver(VoiceDriver):
    """Places one outbound call through the Twilio REST API."""

    name = "twilio"

    def __init__(
        self,
        account_sid: str = "",
        auth_token: str = "",
        from_number: str = "",
        public_url: str = "",
        timeout: float = DEFAULT_TIMEOUT,
        http_post: Callable[..., tuple[int, str]] | None = None,
    ) -> None:
        account_sid = (account_sid or "").strip()
        auth_token = (auth_token or "").strip()
        from_number = (from_number or "").strip()
        public_url = (public_url or "").strip().rstrip("/")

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
                "Twilio caller number is missing. Set LEADLOOP_TWILIO_FROM."
            )
        if not public_url.startswith(("http://", "https://")):
            raise ValueError(
                "Public URL is missing or wrong. Set LEADLOOP_PUBLIC_URL to an "
                "address that starts with http:// or https://."
            )

        self.account_sid = account_sid
        self.auth_token = auth_token
        self.from_number = from_number
        self.public_url = public_url
        self.timeout = timeout
        self._http_post = http_post or post_form

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        http_post: Callable[..., tuple[int, str]] | None = None,
    ) -> TwilioVoiceDriver:
        """Build a driver from the LEADLOOP_TWILIO_* settings."""
        values = os.environ if env is None else env
        return cls(
            account_sid=values.get("LEADLOOP_TWILIO_ACCOUNT_SID", ""),
            auth_token=values.get("LEADLOOP_TWILIO_AUTH_TOKEN", ""),
            from_number=values.get("LEADLOOP_TWILIO_FROM", ""),
            public_url=values.get("LEADLOOP_PUBLIC_URL", ""),
            http_post=http_post,
        )

    def voice_url(self, lead: Lead) -> str:
        """The public webhook URL that gives Twilio the call script."""
        return f"{self.public_url}/voice/twilio?lead_id={lead.id}&step=0"

    def start_call(self, lead: Lead) -> CallResult:
        """Start one outbound call. The answers arrive later at the webhook."""
        phone = (lead.phone or "").strip()
        if not phone:
            return CallResult(
                answered=False, error=True, detail="Lead has no phone number."
            )

        url = f"{TWILIO_API_BASE}/Accounts/{self.account_sid}/Calls.json"
        data = {
            "To": phone,
            "From": self.from_number,
            "Url": self.voice_url(lead),
        }
        login = base64.b64encode(
            f"{self.account_sid}:{self.auth_token}".encode("utf-8")
        ).decode("ascii")
        headers = {
            "Authorization": f"Basic {login}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        try:
            status, body = self._http_post(url, data, headers, self.timeout)
        except OSError as exc:
            return CallResult(
                answered=False, error=True, detail=f"Twilio error: {exc}"
            )

        if not 200 <= status < 300:
            short = " ".join(body.split())[:200]
            return CallResult(
                answered=False,
                error=True,
                detail=f"Twilio error: HTTP {status}: {short}",
            )
        try:
            payload = json.loads(body)
        except ValueError:
            return CallResult(
                answered=False, error=True, detail="Twilio error: the reply is not JSON."
            )

        sid = str(payload.get("sid", "")) or "unknown"
        return CallResult(
            answered=False,
            in_progress=True,
            detail=f"Call {sid} placed to {phone} via Twilio",
        )
