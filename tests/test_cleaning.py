"""Tests for Step 3: email check, phone check, phone format, and bad-row flagging."""

from __future__ import annotations

from pathlib import Path

import pytest

from leadloop.cleaning import (
    clean_leads,
    country_code,
    is_valid_email,
    normalize_phone,
)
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


def lead_row(conn, lead_id: int):
    return conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()


def add_leads(conn, csv_text: str):
    path = Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent / "leads.csv"
    path.write_text(csv_text, encoding="utf-8")
    result = import_leads(conn, read_csv(path))
    assert result.added == result.total_rows
    return result.added


# --- email check -----------------------------------------------------------

@pytest.mark.parametrize(
    "value",
    [
        "ada.okafor@example.com",
        "ADA@EXAMPLE.COM",
        "  ada@example.org  ",
        "ben+leads@example.co.uk",
        "first_last-1@sub.example.net",
    ],
)
def test_valid_emails(value):
    assert is_valid_email(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "",
        "ada",
        "ada@",
        "@example.com",
        "ada@example",
        "ada@@example.com",
        "ada okafor@example.com",
        "ada..okafor@example.com",
        ".ada@example.com",
        "ada.@example.com",
        "ada@example..com",
        "ada@-example.com",
        "ada@example.c",
        "ada@example.123",
        "ada@example .com",
    ],
)
def test_invalid_emails(value):
    assert is_valid_email(value) is False


# --- phone check and E.164 format -----------------------------------------

@pytest.mark.parametrize(
    "value,expected",
    [
        ("+1 555 010 1001", "+15550101001"),
        ("+1 (555) 010-1002", "+15550101002"),
        ("+234 803 123 4567", "+2348031234567"),
        ("001-555-010-1003", "+15550101003"),
        ("  +447911123456  ", "+447911123456"),
    ],
)
def test_phone_with_country_code_becomes_e164(value, expected):
    assert normalize_phone(value) == expected


@pytest.mark.parametrize(
    "value,country,expected",
    [
        ("08031234567", "NG", "+2348031234567"),
        ("0803 123 4567", "ng", "+2348031234567"),
        ("2348031234567", "NG", "+2348031234567"),
        ("8031234567", "NG", "+2348031234567"),
        ("(555) 010-1002", "US", "+15550101002"),
        ("5550101002", "US", "+15550101002"),
        ("15550101002", "US", "+15550101002"),
        ("07911 123456", "GB", "+447911123456"),
    ],
)
def test_local_phone_uses_default_country(value, country, expected):
    assert normalize_phone(value, country) == expected


def test_local_phone_without_country_is_not_valid():
    assert normalize_phone("08031234567") is None
    assert normalize_phone("5550101002") is None


@pytest.mark.parametrize(
    "value",
    [
        "not a phone",
        "0803-CALL-NOW",
        "+12345",             # too short
        "+1234567890123456",  # too long (16 digits)
        "+0123456789",        # country code cannot start with 0
        "++15550101001",
        "",
        "   ",
    ],
)
def test_bad_phones_return_none(value):
    assert normalize_phone(value, "NG") is None


def test_unknown_country_raises():
    with pytest.raises(ValueError, match="Unsupported country"):
        normalize_phone("08031234567", "XX")
    with pytest.raises(ValueError, match="Unsupported country"):
        country_code("XX")


def test_country_code_accepts_lower_case_and_empty():
    assert country_code("ng") == "234"
    assert country_code("") is None
    assert country_code(None) is None


# --- clean_leads -----------------------------------------------------------

def test_clean_sample_file_standardises_all_phones(conn):
    add_leads(conn, SAMPLE_CSV.read_text(encoding="utf-8"))
    summary = clean_leads(conn)

    assert summary.checked == 10
    assert summary.ok == 10
    assert summary.bad_data == 0
    assert summary.phones_fixed == 8   # 8 rows have a phone; 2 rows have email only
    assert summary.emails_fixed == 0
    assert summary.emails_removed == 0
    assert summary.phones_removed == 0
    assert summary.updated == 8

    row = lead_row(conn, 1)
    assert row["phone"] == "+15550101001"
    assert row["status"] == "new"
    assert row["clean_note"] == ""


def test_second_clean_changes_nothing(conn):
    add_leads(conn, SAMPLE_CSV.read_text(encoding="utf-8"))
    clean_leads(conn)
    second = clean_leads(conn)

    assert second.checked == 10
    assert second.ok == 10
    assert second.phones_fixed == 0
    assert second.updated == 0


def test_clean_fixes_email_case_and_local_phone(conn):
    # A row saved by an older tool, with a mixed-case email and a local phone.
    conn.execute(
        "INSERT INTO leads (name, email, phone, status, created_at, updated_at) "
        "VALUES ('Ada Okafor', ' ADA.Okafor@Example.COM ', '08031234567', 'new', 'x', 'x')"
    )
    conn.commit()
    summary = clean_leads(conn, "NG")
    row = lead_row(conn, 1)

    assert summary.ok == 1
    assert summary.emails_fixed == 1
    assert summary.phones_fixed == 1
    assert row["email"] == "ada.okafor@example.com"
    assert row["phone"] == "+2348031234567"
    assert row["status"] == "new"
    assert row["clean_note"] == ""


def test_invalid_email_is_removed_and_lead_kept_with_phone(conn):
    add_leads(
        conn,
        "name,email,phone\n"
        "Ada Okafor,ada@example,+1 555 010 1001\n",
    )
    summary = clean_leads(conn)
    row = lead_row(conn, 1)

    assert summary.ok == 1
    assert summary.emails_removed == 1
    assert row["email"] is None
    assert row["phone"] == "+15550101001"
    assert row["status"] == "new"
    assert row["clean_note"] == "invalid email"


def test_bad_email_and_bad_phone_marks_bad_data(conn):
    add_leads(
        conn,
        "name,email,phone\n"
        "Ada Okafor,not-an-email,12-34\n",
    )
    summary = clean_leads(conn)
    row = lead_row(conn, 1)

    assert summary.ok == 0
    assert summary.bad_data == 1
    assert summary.emails_removed == 1
    assert summary.phones_removed == 1
    assert row["email"] is None
    assert row["phone"] is None
    assert row["status"] == "bad_data"
    assert row["clean_note"] == "invalid email; invalid phone"

    # A second clean keeps the reason, and changes nothing.
    second = clean_leads(conn)
    row = lead_row(conn, 1)
    assert second.bad_data == 1
    assert second.updated == 0
    assert row["clean_note"] == "invalid email; invalid phone"


def test_lead_with_no_contact_is_marked_bad_data(conn):
    insert_lead(conn, Lead(name="No Contact"))
    conn.commit()
    summary = clean_leads(conn)
    row = lead_row(conn, 1)

    assert summary.bad_data == 1
    assert row["status"] == "bad_data"
    assert row["clean_note"] == "no email or phone"


def test_bad_data_lead_becomes_new_after_clean(conn, tmp_path):
    # A lead that an earlier run marked bad_data, now with a good phone.
    insert_lead(conn, Lead(name="Ada", phone="+1 555 010 1001", status="bad_data"))
    conn.commit()
    clean_leads(conn)
    row = lead_row(conn, 1)

    assert row["status"] == "new"
    assert row["phone"] == "+15550101001"
    assert row["clean_note"] == ""


def test_phone_used_by_another_lead_is_cleared(conn):
    # Two different spellings of the same number are unique as text,
    # but they become the same number after cleaning.
    add_leads(
        conn,
        "name,email,phone\n"
        "Ada Okafor,ada@example.com,+1 555 010 1001\n"
        "Ben Carter,ben@example.com,+15550101001\n"
        "Chidi Nwosu,chidi@example.com,+1 (555) 010-1001\n",
    )

    summary = clean_leads(conn)
    ada = lead_row(conn, 1)
    ben = lead_row(conn, 2)
    chidi = lead_row(conn, 3)

    assert ada["phone"] == "+15550101001"
    assert ben["phone"] is None
    assert ben["status"] == "new"            # still has a good email
    assert ben["clean_note"] == "phone already used by another lead"
    assert chidi["phone"] is None
    assert chidi["status"] == "new"
    assert summary.phones_removed == 2


def test_duplicate_phone_with_no_other_contact_becomes_bad_data(conn):
    insert_lead(conn, Lead(name="Ada", phone="+1 555 010 1001"))
    insert_lead(conn, Lead(name="Ben", phone="+15550101001"))
    conn.commit()

    summary = clean_leads(conn)
    ben = lead_row(conn, 2)

    assert ben["status"] == "bad_data"
    assert ben["phone"] is None
    assert ben["clean_note"] == "phone already used by another lead"
    assert summary.bad_data == 1


def test_email_used_by_another_lead_is_cleared(conn):
    # Two spellings of the same email, saved before the import check existed.
    conn.execute(
        "INSERT INTO leads (name, email, phone, status, created_at, updated_at) "
        "VALUES ('Ada Okafor', 'ada@example.com', '+1 555 010 1001', 'new', 'x', 'x')"
    )
    conn.execute(
        "INSERT INTO leads (name, email, phone, status, created_at, updated_at) "
        "VALUES ('Ben Carter', 'Ada@Example.com', '+1 555 010 1002', 'new', 'x', 'x')"
    )
    conn.commit()
    clean_leads(conn)
    ada = lead_row(conn, 1)
    ben = lead_row(conn, 2)

    assert ada["email"] == "ada@example.com"
    assert ben["email"] is None
    assert ben["phone"] == "+15550101002"
    assert ben["status"] == "new"
    assert ben["clean_note"] == "email already used by another lead"


def test_clean_does_not_touch_contacted_leads(conn):
    insert_lead(conn, Lead(name="Ada", email="ada@example.com", phone="08031234567", status="contacted"))
    conn.commit()
    summary = clean_leads(conn, "NG")
    row = lead_row(conn, 1)

    assert summary.checked == 0
    assert row["phone"] == "08031234567"
    assert row["status"] == "contacted"


def test_clean_with_bad_country_code_changes_nothing(conn):
    add_leads(conn, SAMPLE_CSV.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="Unsupported country"):
        clean_leads(conn, "XX")
    row = lead_row(conn, 1)
    assert row["phone"] == "+1 555 010 1001"
    assert row["status"] == "new"


# --- command line ----------------------------------------------------------

def test_cli_clean_prints_summary(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["clean", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Checked: 10" in out
    assert "Clean: 10" in out
    assert "Marked bad_data: 0" in out
    assert "Phones fixed: 8" in out
    assert "Rows updated: 8" in out


def test_cli_clean_uses_country_option(tmp_path, capsys):
    db = tmp_path / "cli.db"
    csv_path = tmp_path / "ng.csv"
    csv_path.write_text(
        "name,email,phone\nAda Okafor,ada@example.com,08031234567\n", encoding="utf-8"
    )
    main(["import", str(csv_path), "--db", str(db)])
    capsys.readouterr()

    code = main(["clean", "--db", str(db), "--country", "NG"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Clean: 1" in out
    assert "Phones fixed: 1" in out

    conn = connect(db)
    row = conn.execute("SELECT phone, status FROM leads").fetchone()
    conn.close()
    assert row["phone"] == "+2348031234567"
    assert row["status"] == "new"


def test_cli_clean_rejects_unknown_country(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["clean", "--db", str(db), "--country", "XX"])
    err = capsys.readouterr().err
    assert code == 1
    assert "Unsupported country" in err
