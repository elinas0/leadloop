"""The HTTP API for leadloop, built with FastAPI.

Start it with ``leadloop serve``, then open http://127.0.0.1:8000/docs
to try every route from the browser.

All routes use the same pipeline as the command-line tool. With no real
driver yet, send and call run in demo mode (fake drivers, no cost).
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Iterator, Literal

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .connectors.openleads import (
    DEFAULT_SOURCE,
    import_openleads,
    read_openleads_text,
)
from .db import connect, db_path_from_env, init_db
from .events import get_events
from .importer import import_leads, read_csv_text
from .models import STATUSES, Lead
from .pipeline import run_calls, send_messages
from .voice import script_from_env, verify_twilio_signature, voice_reply


# --- response and request shapes -------------------------------------------

class LeadOut(BaseModel):
    id: int
    name: str
    email: str | None = None
    phone: str | None = None
    company: str = ""
    role: str = ""
    source: str = ""
    status: str
    clean_note: str = ""
    created_at: str
    updated_at: str


class EventOut(BaseModel):
    id: int
    lead_id: int
    type: str
    channel: str = ""
    message: str = ""
    created_at: str


class LeadDetail(LeadOut):
    events: list[EventOut]


class ImportOut(BaseModel):
    rows_read: int
    added: int
    duplicates: int
    skipped_no_contact: int
    skipped_empty: int


class OpenleadsImportOut(BaseModel):
    rows_read: int
    added: int
    duplicates: int
    skipped_no_phone: int
    skipped_empty: int
    phones_not_converted: int


class SendIn(BaseModel):
    channel: Literal["email", "sms"] = "email"
    template: str = "first_touch"
    limit: int | None = Field(default=None, ge=1)


class SendOut(BaseModel):
    channel: str
    template: str
    sent: int
    skipped_no_address: int
    failed: int
    lead_ids: list[int]


class CallIn(BaseModel):
    limit: int | None = Field(default=None, ge=1)


class CallOut(BaseModel):
    called: int
    answered: int
    interested: int
    not_interested: int
    lead_ids: list[int]


class SummaryOut(BaseModel):
    total: int
    new: int
    bad_data: int
    contacted: int
    called: int
    interested: int
    not_interested: int
    do_not_call: int


# --- helpers ---------------------------------------------------------------

def _lead_out(row: sqlite3.Row) -> LeadOut:
    return LeadOut(**dict(row))


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """Open one database connection for one request, and close it after."""
    db_path = request.app.state.db_path or Path(db_path_from_env())

    # The connection lives for one request only. FastAPI may run the
    # dependency and the endpoint on different worker threads, so the
    # same-thread check is turned off for this request-scoped connection.
    conn = connect(db_path, check_same_thread=False)
    try:
        init_db(conn)
        yield conn
    finally:
        conn.close()


# --- the app ---------------------------------------------------------------

def create_app(
    db_path: str | Path | None = None,
    web_dir: str | Path | None = None,
) -> FastAPI:
    """Make the FastAPI app.

    ``db_path`` defaults to LEADLOOP_DB or leadloop.db.
    ``web_dir`` is the built dashboard folder; it defaults to ``web/dist`` in
    the repo, and is served at ``/`` when it exists (after ``npm run build``).
    """
    app = FastAPI(
        title="leadloop",
        version=__version__,
        description=(
            "Open-source lead-to-call automation. Send and call run in demo "
            "mode (fake drivers, no cost) until real drivers are added."
        ),
    )
    app.state.db_path = Path(db_path) if db_path is not None else None

    @app.get("/health")
    def health() -> dict[str, str]:
        """Check that the API is awake."""
        return {"status": "ok", "version": __version__}

    @app.get("/summary", response_model=SummaryOut)
    def summary(conn: sqlite3.Connection = Depends(get_conn)) -> SummaryOut:
        """Counts for the dashboard: leads by status, plus call outcomes."""
        counts = {
            row["status"]: row["n"]
            for row in conn.execute(
                "SELECT status, COUNT(*) AS n FROM leads GROUP BY status"
            )
        }
        interested = conn.execute(
            "SELECT COUNT(DISTINCT lead_id) FROM events "
            "WHERE type = 'call_result' AND message LIKE 'Outcome: interested.%'"
        ).fetchone()[0]
        not_interested = conn.execute(
            "SELECT COUNT(DISTINCT lead_id) FROM events "
            "WHERE type = 'call_result' AND message LIKE 'Outcome: not_interested.%'"
        ).fetchone()[0]
        return SummaryOut(
            total=sum(counts.values()),
            new=counts.get("new", 0),
            bad_data=counts.get("bad_data", 0),
            contacted=counts.get("contacted", 0),
            called=counts.get("called", 0),
            interested=interested,
            not_interested=not_interested,
            do_not_call=counts.get("do_not_call", 0),
        )

    @app.get("/leads", response_model=list[LeadOut])
    def list_leads(
        conn: sqlite3.Connection = Depends(get_conn),
        status: str | None = Query(None, description="Only leads with this status."),
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ) -> list[LeadOut]:
        """List leads, oldest first. Filter by status with ?status=called."""
        if status is not None and status not in STATUSES:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unknown status: {status!r}. "
                    f"Use one of: {', '.join(STATUSES)}"
                ),
            )
        if status is None:
            rows = conn.execute(
                "SELECT * FROM leads ORDER BY id LIMIT ? OFFSET ?", (limit, offset)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM leads WHERE status = ? ORDER BY id LIMIT ? OFFSET ?",
                (status, limit, offset),
            ).fetchall()
        return [_lead_out(row) for row in rows]

    @app.get("/leads/{lead_id}", response_model=LeadDetail)
    def get_lead(
        lead_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> LeadDetail:
        """Get one lead and its full history (events), oldest first."""
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"No lead with id {lead_id}")
        events = [EventOut(**vars(event)) for event in get_events(conn, lead_id)]
        return LeadDetail(**dict(row), events=events)

    @app.post("/leads/import", response_model=ImportOut)
    async def import_file(
        file: UploadFile = File(..., description="A CSV file of leads."),
        source: str | None = Query(None, description="Where the list came from."),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> ImportOut:
        """Import leads from a CSV upload. Duplicate rows are skipped."""
        data = await file.read()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="The file must be CSV text saved as UTF-8.",
            )
        try:
            rows = read_csv_text(text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        file_source = source or (Path(file.filename).stem if file.filename else "")
        result = import_leads(conn, rows, source=file_source)
        return ImportOut(
            rows_read=result.total_rows,
            added=result.added,
            duplicates=result.duplicates,
            skipped_no_contact=result.skipped_no_contact,
            skipped_empty=result.skipped_empty,
        )

    @app.post("/leads/import-openleads", response_model=OpenleadsImportOut)
    async def import_openleads_file(
        file: UploadFile = File(..., description="The leads.csv file made by openleads."),
        source: str | None = Query(
            None, description="Where the list came from (default: openleads)."
        ),
        country: str | None = Query(
            None,
            description=(
                "Two-letter country code for local phone numbers, for example US "
                "(default: LEADLOOP_DEFAULT_COUNTRY)."
            ),
        ),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> OpenleadsImportOut:
        """Import the leads.csv file made by openleads. Duplicate phones are skipped."""
        data = await file.read()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="The file must be CSV text saved as UTF-8.",
            )
        try:
            rows = read_openleads_text(text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        active_country = (
            country or os.environ.get("LEADLOOP_DEFAULT_COUNTRY", "")
        ).strip() or None
        try:
            result = import_openleads(
                conn,
                rows,
                source=source or DEFAULT_SOURCE,
                country=active_country,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return OpenleadsImportOut(
            rows_read=result.total_rows,
            added=result.added,
            duplicates=result.duplicates,
            skipped_no_phone=result.skipped_no_phone,
            skipped_empty=result.skipped_empty,
            phones_not_converted=result.phones_not_converted,
        )

    @app.post("/send", response_model=SendOut)
    def send(
        payload: SendIn,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> SendOut:
        """Send the first email or SMS to new leads (demo mode: fake driver)."""
        try:
            summary = send_messages(
                conn,
                channel=payload.channel,
                template=payload.template,
                limit=payload.limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return SendOut(
            channel=summary.channel,
            template=summary.template,
            sent=summary.sent,
            skipped_no_address=summary.skipped_no_address,
            failed=summary.failed,
            lead_ids=summary.lead_ids,
        )

    @app.post("/calls", response_model=CallOut)
    def calls(
        payload: CallIn | None = None,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> CallOut:
        """Call contacted leads with a phone (demo mode: fake driver).

        Real calls use the command line: ``leadloop call`` with
        LEADLOOP_VOICE_DRIVER=twilio. Twilio then posts the answers to
        ``POST /voice/twilio``.
        """
        limit = payload.limit if payload is not None else None
        try:
            summary = run_calls(conn, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return CallOut(
            called=summary.called,
            answered=summary.answered,
            interested=summary.interested,
            not_interested=summary.not_interested,
            lead_ids=summary.lead_ids,
        )

    @app.post("/voice/twilio")
    async def twilio_voice(
        request: Request,
        lead_id: int = Query(..., description="The lead number to call."),
        step: int = Query(0, ge=0, description="0 starts the call; N is the answer to question N - 1."),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        """Twilio voice webhook: returns the next question, saves each answer.

        Twilio calls this URL to get the TwiML script, then posts the speech
        result of each question. When no auth token is set, the request is
        not checked. When LEADLOOP_TWILIO_AUTH_TOKEN is set, the request must
        have a valid X-Twilio-Signature made with that token.
        """
        form = await request.form()
        params = {key: str(value) for key, value in form.items()}

        auth_token = os.environ.get("LEADLOOP_TWILIO_AUTH_TOKEN", "")
        if auth_token:
            public_url = os.environ.get("LEADLOOP_PUBLIC_URL", "").rstrip("/")
            if not public_url:
                raise HTTPException(
                    status_code=500,
                    detail="Set LEADLOOP_PUBLIC_URL to check the Twilio signature.",
                )
            url = f"{public_url}{request.url.path}"
            if request.url.query:
                url = f"{url}?{request.url.query}"
            signature = request.headers.get("X-Twilio-Signature", "")
            if not verify_twilio_signature(auth_token, url, params, signature):
                raise HTTPException(status_code=403, detail="Bad Twilio signature.")

        row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"No lead with id {lead_id}")

        try:
            script = script_from_env()
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc))

        lead = Lead(
            id=row["id"],
            name=row["name"],
            email=row["email"] or "",
            phone=row["phone"] or "",
            company=row["company"],
            role=row["role"],
            source=row["source"],
            status=row["status"],
        )
        base_url = f"{str(request.base_url).rstrip('/')}/voice/twilio"
        try:
            twiml = voice_reply(
                conn,
                script,
                lead,
                step=step,
                speech=params.get("SpeechResult", ""),
                base_url=base_url,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return Response(content=twiml, media_type="application/xml")

    # When the dashboard is built (web/dist), serve it at / so that one
    # server runs everything. The API routes stay at their own paths.
    dist = (
        Path(web_dir)
        if web_dir is not None
        else Path(__file__).resolve().parent.parent / "web" / "dist"
    )
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="dashboard")

    return app


app = create_app()
