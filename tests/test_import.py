"""Tests for the lead model, the database, and CSV import."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from leadloop import __version__
from leadloop.cli import main
from leadloop.db import connect, init_db, insert_lead
from leadloop.importer import import_leads, read_csv
from leadloop.models import Lead

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"


@pytest.fixture()
def conn(tmp_path: Path):
    connection = connect(tmp_path / "test.db")
    init_db(connection)
    yield connection
    connection.close()


def write_csv(tmp_path: Path, text: str, name: str = "leads.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def csv_dir(conn) -> Path:
    """Return the folder that holds the test database file."""
    return Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent


def count_leads(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]


# --- model -----------------------------------------------------------------

def test_version_is_set():
    assert __version__ == "0.1.0"


def test_lead_normalizes_email_and_trims_text():
    lead = Lead(name="  Ada Okafor ", email=" Ada.Okafor@Example.COM ", phone=" +1 555 010 1001 ")
    assert lead.name == "Ada Okafor"
    assert lead.email == "ada.okafor@example.com"
    assert lead.phone == "+1 555 010 1001"
    assert lead.status == "new"
    assert lead.has_contact() is True


def test_lead_without_contact_has_no_contact():
    assert Lead(name="No Contact").has_contact() is False


def test_lead_rejects_unknown_status():
    with pytest.raises(ValueError, match="Unknown lead status"):
        Lead(name="Ada", status="maybe")


# --- database --------------------------------------------------------------

def test_insert_lead_sets_id_and_timestamps(conn):
    lead = Lead(name="Ada Okafor", email="ada@example.com", company="Northwind")
    lead_id = insert_lead(conn, lead)
    conn.commit()

    assert lead_id == 1
    assert lead.id == 1
    assert lead.created_at
    assert lead.updated_at

    row = conn.execute("SELECT * FROM leads WHERE id = 1").fetchone()
    assert row["name"] == "Ada Okafor"
    assert row["email"] == "ada@example.com"
    assert row["status"] == "new"


def test_email_and_phone_are_unique(conn):
    insert_lead(conn, Lead(name="Ada", email="ada@example.com"))
    with pytest.raises(sqlite3.IntegrityError):
        insert_lead(conn, Lead(name="Other", email="ada@example.com"))

    insert_lead(conn, Lead(name="Ben", phone="+1 555 010 1002"))
    with pytest.raises(sqlite3.IntegrityError):
        insert_lead(conn, Lead(name="Other", phone="+1 555 010 1002"))


def test_empty_email_and_phone_can_repeat(conn):
    insert_lead(conn, Lead(name="One"))
    insert_lead(conn, Lead(name="Two"))
    conn.commit()
    assert count_leads(conn) == 2


# --- CSV reading -----------------------------------------------------------

def test_read_sample_csv():
    rows = read_csv(SAMPLE_CSV)
    assert len(rows) == 10
    assert rows[0]["name"] == "Ada Okafor"
    assert rows[0]["email"] == "ada.okafor@example.com"
    assert set(rows[0]) == {"name", "email", "phone", "company", "role", "source"}


def test_read_csv_accepts_other_header_names_and_ignores_extra_columns(tmp_path):
    path = write_csv(
        tmp_path,
        "Full Name,E-mail,Mobile,Company Name,Job Title,Notes\n"
        "Ada Okafor,Ada@Example.com,+1 555 010 1001,Northwind,Owner,call after lunch\n",
    )
    rows = read_csv(path)
    assert rows == [
        {
            "name": "Ada Okafor",
            "email": "Ada@Example.com",
            "phone": "+1 555 010 1001",
            "company": "Northwind",
            "role": "Owner",
            "source": "",
        }
    ]


def test_read_csv_missing_columns_are_empty(tmp_path):
    path = write_csv(tmp_path, "name,email\nAda Okafor,ada@example.com\n")
    row = read_csv(path)[0]
    assert row["name"] == "Ada Okafor"
    assert row["phone"] == ""
    assert row["company"] == ""


def test_read_csv_rejects_header_with_no_known_columns(tmp_path):
    path = write_csv(tmp_path, "colour,size\nblue,large\n")
    with pytest.raises(ValueError, match="none of these columns"):
        read_csv(path)


def test_read_csv_rejects_empty_file(tmp_path):
    path = write_csv(tmp_path, "")
    with pytest.raises(ValueError, match="empty"):
        read_csv(path)


# --- import ----------------------------------------------------------------

def test_import_sample_adds_all_rows(conn):
    result = import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    assert result.total_rows == 10
    assert result.added == 10
    assert result.duplicates == 0
    assert count_leads(conn) == 10

    row = conn.execute(
        "SELECT source, status FROM leads WHERE email = 'ada.okafor@example.com'"
    ).fetchone()
    assert row["source"] == "example_list_a"  # the value from the CSV file
    assert row["status"] == "new"


def test_import_same_file_twice_adds_nothing_the_second_time(conn):
    rows = read_csv(SAMPLE_CSV)
    first = import_leads(conn, rows, source="sample")
    second = import_leads(conn, rows, source="sample")

    assert first.added == 10
    assert second.added == 0
    assert second.duplicates == 10
    assert count_leads(conn) == 10


def test_import_skips_duplicates_inside_one_file(conn):
    path = write_csv(
        Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent,
        "name,email,phone\n"
        "Ada Okafor,ada@example.com,+1 555 010 1001\n"
        "Ada O.,ADA@example.com,+1 555 010 9999\n"
        "Ben Carter,ben@example.com,+1 555 010 1002\n"
        "Chidi Nwosu,chidi@example.com,\n",
    )
    result = import_leads(conn, read_csv(path))
    assert result.added == 3
    assert result.duplicates == 1


def test_import_skips_rows_with_no_contact_and_empty_rows(conn):
    path = write_csv(
        Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent,
        "name,email,phone,company\n"
        "Ada Okafor,ada@example.com,,Northwind\n"
        "No Contact,,,,Summit\n"
        ",,,,\n",
    )
    result = import_leads(conn, read_csv(path))
    assert result.total_rows == 3
    assert result.added == 1
    assert result.skipped_no_contact == 1
    assert result.skipped_empty == 1
    assert count_leads(conn) == 1


def test_import_source_given_is_used_when_csv_has_no_source_column(conn):
    path = csv_dir(conn) / "march_list.csv"
    path.write_text("name,email\nAda Okafor,ada@example.com\n", encoding="utf-8")
    result = import_leads(conn, read_csv(path), source="march_list")
    assert result.added == 1
    row = conn.execute("SELECT source FROM leads").fetchone()
    assert row["source"] == "march_list"


# --- command line ----------------------------------------------------------

def test_cli_import_prints_summary_and_saves(tmp_path, capsys):
    db = tmp_path / "cli.db"
    code = main(["import", str(SAMPLE_CSV), "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Rows read: 10" in out
    assert "Added: 10" in out
    assert "Duplicates skipped: 0" in out
    assert db.is_file()

    code = main(["import", str(SAMPLE_CSV), "--db", str(db)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Added: 0" in out
    assert "Duplicates skipped: 10" in out


def test_cli_import_missing_file_returns_error(tmp_path, capsys):
    code = main(["import", str(tmp_path / "nope.csv"), "--db", str(tmp_path / "x.db")])
    err = capsys.readouterr().err
    assert code == 1
    assert "file not found" in err.lower()
