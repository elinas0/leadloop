"""The driver interfaces: one small set of functions for each outside service."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..models import Lead


@dataclass
class SendResult:
    """What happened when an email or SMS was handed to the service."""

    ok: bool
    detail: str = ""


@dataclass
class CallResult:
    """What happened during one voice call.

    Demo drivers answer right away: ``answered`` and ``outcome`` are set.
    A real driver such as Twilio only places the call: ``in_progress`` is
    True, and the answers arrive later at the webhook. ``error`` is True
    when the call could not be placed.
    """

    answered: bool
    outcome: str = ""  # "interested", "not_interested" or "" when unknown
    answers: list[tuple[str, str]] = field(default_factory=list)  # (question, answer)
    detail: str = ""
    in_progress: bool = False
    error: bool = False


class EmailDriver(ABC):
    """Sends one email."""

    name = "base"

    @abstractmethod
    def send_email(self, to: str, subject: str, body: str) -> SendResult:
        """Send one email and return the result."""


class SMSDriver(ABC):
    """Sends one SMS."""

    name = "base"

    @abstractmethod
    def send_sms(self, to: str, body: str) -> SendResult:
        """Send one SMS and return the result."""


class VoiceDriver(ABC):
    """Starts one voice call and returns what the lead said."""

    name = "base"

    @abstractmethod
    def start_call(self, lead: Lead) -> CallResult:
        """Start a call to the lead and return the result."""
