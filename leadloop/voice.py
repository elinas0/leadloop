"""Voice call script, answer check, and TwiML helpers for real voice calls.

The script is a small JSON file (see ``examples/call_script.json``). Edit
the greeting, questions and closing text to change what the voice agent
says. The lead status after a call comes from the first answer:

- an answer with a "not interested" word -> ``not_interested``
- an answer with an "interested" word -> ``interested``
- no clear answer -> the lead stays ``called``
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .events import add_event
from .models import Lead, utc_now_iso

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCRIPT_PATH = REPO_ROOT / "examples" / "call_script.json"

DEFAULT_CLOSING = "Thank you for your time. Goodbye."
DEFAULT_INTERESTED_WORDS = ("yes", "yeah", "yep", "sure")
DEFAULT_NOT_INTERESTED_WORDS = ("no", "not interested", "do not call")

OUTCOME_STATUSES = ("interested", "not_interested")


@dataclass(frozen=True)
class VoiceScript:
    """What the voice agent says on a call."""

    greeting: str
    questions: tuple[str, ...]
    closing: str = DEFAULT_CLOSING
    interested_words: tuple[str, ...] = DEFAULT_INTERESTED_WORDS
    not_interested_words: tuple[str, ...] = DEFAULT_NOT_INTERESTED_WORDS


def _word_list(data: dict, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ValueError(f"Call script: {key!r} must be a list of words.")
    return tuple(item.strip().lower() for item in value)


def parse_script(text: str) -> VoiceScript:
    """Read a call script from JSON text. Raise ValueError when it is not valid."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Call script is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("Call script must be a JSON object.")

    questions = data.get("questions")
    if (
        not isinstance(questions, list)
        or not questions
        or not all(isinstance(item, str) and item.strip() for item in questions)
    ):
        raise ValueError("Call script: 'questions' must be a list of one or more sentences.")

    greeting = data.get("greeting", "")
    closing = data.get("closing", DEFAULT_CLOSING)
    if not isinstance(greeting, str) or not isinstance(closing, str):
        raise ValueError("Call script: 'greeting' and 'closing' must be text.")

    return VoiceScript(
        greeting=greeting.strip(),
        questions=tuple(item.strip() for item in questions),
        closing=closing.strip(),
        interested_words=_word_list(data, "interested_words", DEFAULT_INTERESTED_WORDS),
        not_interested_words=_word_list(
            data, "not_interested_words", DEFAULT_NOT_INTERESTED_WORDS
        ),
    )


def load_script(path: str | Path | None = None) -> VoiceScript:
    """Load the call script file. Raise ValueError when it is missing or bad."""
    file_path = Path(path) if path is not None else DEFAULT_SCRIPT_PATH
    if not file_path.is_file():
        raise ValueError(f"Call script file not found: {file_path}")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"Cannot read call script {file_path}: {exc}") from None
    return parse_script(text)


def script_from_env(env: Mapping[str, str] | None = None) -> VoiceScript:
    """Load the script named by LEADLOOP_CALL_SCRIPT, or the default script."""
    values = os.environ if env is None else env
    path = (values.get("LEADLOOP_CALL_SCRIPT") or "").strip()
    return load_script(path or None)


def _fill(text: str, lead: Lead | None) -> str:
    """Fill {name}, {company} and {role} with friendly text when empty."""

    class _Placeholders(dict):
        def __missing__(self, key: str) -> str:
            return ""

    values = _Placeholders(
        name=(lead.name if lead and lead.name else "there"),
        company=(lead.company if lead and lead.company else "your team"),
        role=(lead.role if lead else ""),
    )
    try:
        return text.format_map(values)
    except (ValueError, IndexError):
        return text


def outcome_from_answers(script: VoiceScript, answers: list[str] | tuple[str, ...]) -> str:
    """Return ``interested``, ``not_interested`` or ``""`` from the first answer."""
    first = " ".join((answers[0] if answers else "").lower().split())
    if not first:
        return ""

    def has(words: tuple[str, ...]) -> bool:
        return any(
            re.search(r"\b" + re.escape(word.lower()) + r"\b", first) for word in words
        )

    if has(script.not_interested_words):
        return "not_interested"
    if has(script.interested_words):
        return "interested"
    return ""


def format_call_result(
    outcome: str, answers: list[tuple[str, str]] | tuple[tuple[str, str], ...]
) -> str:
    """Make the text for the ``call_result`` event."""
    answers_text = "; ".join(f"{question} -> {answer}" for question, answer in answers)
    message = f"Outcome: {outcome or 'unknown'}."
    if answers_text:
        message += f" Answers: {answers_text}"
    return message


def _say(text: str) -> str:
    return f"<Say>{escape(text)}</Say>"


def _xml(body: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + body + "</Response>"


def question_twiml(
    script: VoiceScript, lead: Lead | None, index: int, action_url: str
) -> str:
    """TwiML for one question: say it, then collect speech and post it back."""
    parts: list[str] = []
    if index == 0 and script.greeting:
        parts.append(_say(_fill(script.greeting, lead)))
    parts.append(
        '<Gather input="speech" action='
        + quoteattr(action_url)
        + ' method="POST" speechTimeout="auto" timeout="8" actionOnEmptyResult="true">'
        + _say(_fill(script.questions[index], lead))
        + "</Gather>"
    )
    return _xml("".join(parts))


def closing_twiml(script: VoiceScript, lead: Lead | None) -> str:
    """TwiML for the end of the call: say goodbye and hang up."""
    body = _say(_fill(script.closing, lead)) if script.closing else ""
    return _xml(body + "<Hangup/>")


def voice_reply(
    conn: sqlite3.Connection,
    script: VoiceScript,
    lead: Lead,
    step: int,
    speech: str,
    base_url: str,
) -> str:
    """Handle one Twilio voice webhook and return the TwiML reply.

    ``step = 0`` is the start of the call: say the greeting and question 0.
    ``step = N`` (1 or more) carries the answer to question ``N - 1`` in
    ``speech``. The answer is saved, the next question is asked, or (after
    the last question) the call result is saved and the lead status is set.
    ``base_url`` is the public URL of the webhook, for example
    ``https://example.com/voice/twilio``. This function commits.
    """
    if step < 0:
        raise ValueError("step must be 0 or more.")

    def action_url(next_step: int) -> str:
        return f"{base_url.rstrip('/')}?lead_id={lead.id}&step={next_step}"

    if step == 0:
        return question_twiml(script, lead, 0, action_url(1))

    answer_index = step - 1
    if answer_index >= len(script.questions):
        raise ValueError("step is past the last question.")

    answer = (speech or "").strip()
    conn.execute(
        "INSERT INTO call_answers (lead_id, question_index, answer, created_at) "
        "VALUES (?, ?, ?, ?)",
        (lead.id, answer_index, answer, utc_now_iso()),
    )
    if step == 1:
        add_event(conn, lead.id, "call_answered", "Call answered", channel="voice")

    if step < len(script.questions):
        conn.commit()
        return question_twiml(script, lead, step, action_url(step + 1))

    rows = conn.execute(
        "SELECT answer FROM call_answers WHERE lead_id = ? ORDER BY id", (lead.id,)
    ).fetchall()
    answers = [row["answer"] for row in rows]
    outcome = outcome_from_answers(script, answers)
    pairs = list(zip(script.questions, answers))
    add_event(conn, lead.id, "call_result", format_call_result(outcome, pairs), channel="voice")
    status = outcome if outcome in OUTCOME_STATUSES else "called"
    conn.execute(
        "UPDATE leads SET status = ?, updated_at = ? WHERE id = ?",
        (status, utc_now_iso(), lead.id),
    )
    conn.execute("DELETE FROM call_answers WHERE lead_id = ?", (lead.id,))
    conn.commit()
    return closing_twiml(script, lead)


# --- Twilio webhook signature ---------------------------------------------

def twilio_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    """Return the X-Twilio-Signature value for one webhook request."""
    data = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(
        auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(
    auth_token: str, url: str, params: Mapping[str, str], signature: str
) -> bool:
    """True when the signature matches the request (same rules as Twilio)."""
    if not signature:
        return False
    expected = twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)
