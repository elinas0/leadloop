"""The leadloop command-line tool."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .cleaning import clean_leads
from .config import load_dotenv
from .connectors.openleads import DEFAULT_SOURCE, import_openleads, read_openleads_csv
from .db import connect, db_path_from_env, init_db
from .events import get_events
from .importer import import_leads, read_csv
from .drivers import make_email_driver, make_sms_driver, make_voice_driver
from .limits import limits_from_env
from .pipeline import run_calls, run_demo, send_messages


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="leadloop",
        description=(
            "Open-source lead-to-call automation: import, clean, "
            "contact, call, and track leads."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"leadloop {__version__}",
    )

    sub = parser.add_subparsers(dest="command", title="commands")

    p_import = sub.add_parser("import", help="Import leads from a CSV file.")
    p_import.add_argument("file", type=Path, help="Path to the CSV file.")
    p_import.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )
    p_import.add_argument(
        "--source",
        default="",
        help="Where the list came from (default: the CSV file name).",
    )

    p_openleads = sub.add_parser(
        "import-openleads",
        help=(
            "Import a leads.csv file made by openleads "
            "(business leads with phone numbers)."
        ),
    )
    p_openleads.add_argument(
        "file", type=Path, help="Path to the leads.csv file made by openleads."
    )
    p_openleads.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )
    p_openleads.add_argument(
        "--source",
        default=DEFAULT_SOURCE,
        help=f"Where the list came from (default: {DEFAULT_SOURCE}).",
    )
    p_openleads.add_argument(
        "--country",
        default="",
        help=(
            "Two-letter country code for local phone numbers that have no "
            "country code, for example US or NG "
            "(default: LEADLOOP_DEFAULT_COUNTRY)."
        ),
    )

    p_clean = sub.add_parser(
        "clean",
        help="Check emails and phones, make phones E.164, and flag bad rows.",
    )
    p_clean.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )
    p_clean.add_argument(
        "--country",
        default="",
        help=(
            "Two-letter country code for local phone numbers that have no "
            "country code, for example NG or US "
            "(default: LEADLOOP_DEFAULT_COUNTRY)."
        ),
    )

    p_send = sub.add_parser(
        "send",
        help=(
            "Send the first email or SMS to new leads. Demo mode by default; "
            "set LEADLOOP_EMAIL_DRIVER=smtp or LEADLOOP_SMS_DRIVER=twilio for real sending."
        ),
    )
    p_send.add_argument(
        "--channel",
        choices=("email", "sms"),
        default="email",
        help="How to reach the lead (default: email).",
    )
    p_send.add_argument(
        "--template",
        default="first_touch",
        help="Message template name (default: first_touch).",
    )
    p_send.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Most leads to try in this run (default: all new leads).",
    )
    p_send.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )

    p_call = sub.add_parser(
        "call",
        help=(
            "Call contacted leads that have a phone number. Demo mode by default; "
            "set LEADLOOP_VOICE_DRIVER=twilio for real calls."
        ),
    )
    p_call.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Most calls to start in this run (default: all contacted leads).",
    )
    p_call.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )

    p_demo = sub.add_parser(
        "demo",
        help="Run the demo: first email, then calls, with fake drivers and no cost.",
    )
    p_demo.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Most leads per step in this run (default: all).",
    )
    p_demo.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )

    p_serve = sub.add_parser(
        "serve",
        help="Start the HTTP API and the /docs page (needs the api extra).",
    )
    p_serve.add_argument("--host", default="127.0.0.1", help="Address to listen on (default: 127.0.0.1).")
    p_serve.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000).")
    p_serve.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )

    p_history = sub.add_parser("history", help="Show the history of one lead.")
    p_history.add_argument("lead_id", type=int, help="The lead number shown in the id column.")
    p_history.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the database file (default: LEADLOOP_DB or leadloop.db).",
    )
    return parser


def cmd_import(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        print(f"Error: file not found: {args.file}", file=sys.stderr)
        return 1

    try:
        rows = read_csv(args.file)
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    db_path = args.db or Path(db_path_from_env())
    conn = connect(db_path)
    try:
        init_db(conn)
        result = import_leads(conn, rows, source=args.source or args.file.stem)
    finally:
        conn.close()

    print(f"Imported {args.file} into {db_path}")
    print(f"  Rows read: {result.total_rows}")
    print(f"  Added: {result.added}")
    print(f"  Duplicates skipped: {result.duplicates}")
    if result.skipped_no_contact:
        print(f"  Skipped (no email or phone): {result.skipped_no_contact}")
    if result.skipped_empty:
        print(f"  Skipped (empty rows): {result.skipped_empty}")
    return 0


def cmd_import_openleads(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        print(f"Error: file not found: {args.file}", file=sys.stderr)
        return 1

    try:
        rows = read_openleads_csv(args.file)
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    db_path = args.db or Path(db_path_from_env())
    country = args.country or os.environ.get("LEADLOOP_DEFAULT_COUNTRY", "")
    conn = connect(db_path)
    try:
        init_db(conn)
        try:
            result = import_openleads(
                conn, rows, source=args.source, country=country or None
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    finally:
        conn.close()

    print(f"Imported openleads leads from {args.file} into {db_path}")
    print(f"  Rows read: {result.total_rows}")
    print(f"  Added: {result.added}")
    print(f"  Duplicates skipped: {result.duplicates}")
    if result.skipped_no_phone:
        print(f"  Skipped (no phone): {result.skipped_no_phone}")
    if result.skipped_empty:
        print(f"  Skipped (empty rows): {result.skipped_empty}")
    if result.phones_not_converted:
        print(
            "  Phones not converted to E.164 (kept as written): "
            f"{result.phones_not_converted}"
        )
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    db_path = args.db or Path(db_path_from_env())
    country = args.country or os.environ.get("LEADLOOP_DEFAULT_COUNTRY", "")

    conn = connect(db_path)
    try:
        init_db(conn)
        try:
            summary = clean_leads(conn, country or None)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    finally:
        conn.close()

    print(f"Cleaned leads in {db_path}")
    print(f"  Checked: {summary.checked}")
    print(f"  Clean: {summary.ok}")
    print(f"  Marked bad_data: {summary.bad_data}")
    print(f"  Emails fixed: {summary.emails_fixed}")
    print(f"  Emails removed: {summary.emails_removed}")
    print(f"  Phones fixed: {summary.phones_fixed}")
    print(f"  Phones removed: {summary.phones_removed}")
    print(f"  Rows updated: {summary.updated}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from .api import create_app
    except ImportError:
        print(
            'Error: the API needs extra packages. Run: pip install -e ".[api]"',
            file=sys.stderr,
        )
        return 1

    app = create_app(args.db)
    print(f"leadloop API on http://{args.host}:{args.port} — docs at /docs")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    db_path = args.db or Path(db_path_from_env())
    conn = connect(db_path)
    try:
        init_db(conn)
        lead = conn.execute(
            "SELECT id, name, email, phone, status FROM leads WHERE id = ?",
            (args.lead_id,),
        ).fetchone()
        if lead is None:
            print(f"Error: no lead with id {args.lead_id}", file=sys.stderr)
            return 1
        events = get_events(conn, args.lead_id)
    finally:
        conn.close()

    contacts = ", ".join(value for value in (lead["email"], lead["phone"]) if value)
    print(
        f"Lead {lead['id']} — {lead['name'] or '(no name)'} "
        f"({contacts or 'no contact details'}) [{lead['status']}]"
    )
    if not events:
        print("  No events.")
        return 0
    for event in events:
        line = f"{event.created_at}  {event.type}"
        if event.channel:
            line += f" via {event.channel}"
        if event.message:
            line += f"  {event.message}"
        print(line)
    return 0


def _print_send_summary(db_path: Path, summary) -> None:
    noun = "email address" if summary.channel == "email" else "phone number"
    mode = "demo mode" if summary.driver == "fake" else f"live, driver: {summary.driver}"
    print(f"Sent with template '{summary.template}' over {summary.channel} in {db_path} ({mode})")
    print(f"  Sent: {summary.sent}")
    print(f"  Skipped (no {noun}): {summary.skipped_no_address}")
    print(f"  Failed: {summary.failed}")
    if summary.stopped_by_limit:
        print("  Stopped by the hourly limit (LEADLOOP_MAX_MESSAGES_PER_HOUR)")


def _print_call_summary(db_path: Path, summary) -> None:
    mode = "demo mode" if summary.driver == "fake" else f"live, driver: {summary.driver}"
    print(f"Calls started in {db_path} ({mode})")
    print(f"  Calls started: {summary.called}")
    print(f"  Answered: {summary.answered}")
    print(f"  Interested: {summary.interested}")
    print(f"  Not interested: {summary.not_interested}")
    if summary.failed:
        print(f"  Failed: {summary.failed}")
    if summary.blocked_by_hours:
        print(
            "  Calls skipped: outside calling hours "
            "(LEADLOOP_CALL_START_HOUR to LEADLOOP_CALL_END_HOUR, local time)"
        )


def cmd_send(args: argparse.Namespace) -> int:
    db_path = args.db or Path(db_path_from_env())
    conn = connect(db_path)
    try:
        init_db(conn)
        try:
            if args.channel == "email":
                driver = make_email_driver()
            else:
                driver = make_sms_driver()
            summary = send_messages(
                conn,
                channel=args.channel,
                template=args.template,
                limit=args.limit,
                driver=driver,
                limits=limits_from_env(),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    finally:
        conn.close()
    _print_send_summary(db_path, summary)
    return 0


def cmd_call(args: argparse.Namespace) -> int:
    db_path = args.db or Path(db_path_from_env())
    conn = connect(db_path)
    try:
        init_db(conn)
        try:
            summary = run_calls(
                conn,
                limit=args.limit,
                driver=make_voice_driver(),
                limits=limits_from_env(),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    finally:
        conn.close()
    _print_call_summary(db_path, summary)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    db_path = args.db or Path(db_path_from_env())
    conn = connect(db_path)
    try:
        init_db(conn)
        try:
            send_summary, call_summary = run_demo(conn, limit=args.limit)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    finally:
        conn.close()
    _print_send_summary(db_path, send_summary)
    _print_call_summary(db_path, call_summary)
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "import":
        return cmd_import(args)
    if args.command == "import-openleads":
        return cmd_import_openleads(args)
    if args.command == "clean":
        return cmd_clean(args)
    if args.command == "send":
        return cmd_send(args)
    if args.command == "call":
        return cmd_call(args)
    if args.command == "demo":
        return cmd_demo(args)
    if args.command == "serve":
        return cmd_serve(args)
    if args.command == "history":
        return cmd_history(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
