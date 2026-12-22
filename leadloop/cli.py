"""The leadloop command-line tool."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .db import connect, db_path_from_env, init_db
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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "import":
        return cmd_import(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
