"""Fake drivers for demo mode.

They do not contact any outside service and cost nothing. They return a
fixed, repeatable result, so the whole pipeline can run and be tested.
"""

from __future__ import annotations

from ..models import Lead
from .base import CallResult, EmailDriver, SendResult, SMSDriver, VoiceDriver

# The questions the fake voice agent "asks".
SAMPLE_QUESTIONS = (
    "Are you still looking for help with this?",
    "Is tomorrow afternoon a good time for a short call?",
    "Is this email still the best way to reach you?",
)

_INTERESTED_ANSWERS = (
    "Yes, we are still looking.",
    "Yes, tomorrow afternoon works.",
    "Yes, email is fine.",
)

_NOT_INTERESTED_ANSWERS = (
    "No, we already have a solution.",
    "No, no call is needed.",
    "No, please do not call again.",
)


class FakeEmailDriver(EmailDriver):
    """Pretends to send an email. It always succeeds."""

    name = "fake"

    def send_email(self, to: str, subject: str, body: str) -> SendResult:
        return SendResult(ok=True, detail=f"Demo email to {to} (not really sent)")


class FakeSMSDriver(SMSDriver):
    """Pretends to send an SMS. It always succeeds."""

    name = "fake"

    def send_sms(self, to: str, body: str) -> SendResult:
        return SendResult(ok=True, detail=f"Demo SMS to {to} (not really sent)")


class FakeVoiceDriver(VoiceDriver):
    """Pretends to place a call. It always rings, answers and gives answers.

    The outcome is repeatable: every third lead (by id) is not interested,
    the other leads are interested. This gives a mix of results in a demo.
    """

    name = "fake"

    def __init__(self, questions: tuple[str, ...] = SAMPLE_QUESTIONS) -> None:
        self.questions = tuple(questions)

    def start_call(self, lead: Lead) -> CallResult:
        interested = bool(lead.id) and lead.id % 3 != 0
        outcome = "interested" if interested else "not_interested"
        sample = _INTERESTED_ANSWERS if interested else _NOT_INTERESTED_ANSWERS
        answers = [
            (question, sample[index % len(sample)])
            for index, question in enumerate(self.questions)
        ]
        return CallResult(
            answered=True,
            outcome=outcome,
            answers=answers,
            detail=f"Demo call to {lead.phone or 'the lead'} (not really placed)",
        )
