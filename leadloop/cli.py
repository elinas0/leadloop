"""The leadloop command-line tool."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .cleaning import clean_leads
from .db import connect, db_path_from_env, init_db
from .events import get_events
from .importer import import_leads, read_csv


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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "import":
        return cmd_import(args)
    if args.command == "clean":
        return cmd_clean(args)
    if args.command == "history":
        return cmd_history(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
