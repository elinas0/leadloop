"""Tests for the openleads connector: read, map and import an openleads leads.csv."""

from __future__ import annotations

from pathlib import Path

import pytest

from leadloop.cleaning import clean_leads
from leadloop.cli import main
from leadloop.connectors.openleads import (
    describe_openleads_row,
    import_openleads,
    map_openleads_row,
    read_openleads_csv,
)
from leadloop.db import connect, init_db, insert_lead
from leadloop.events import get_events
from leadloop.models import Lead
from leadloop.pipeline import run_calls, send_messages

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"
OPENLEADS_CSV = REPO_ROOT / "examples" / "openleads_leads.csv"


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


def count_leads(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]


# --- reading the file -------------------------------------------------------

def test_read_openleads_sample_file():
    rows = read_openleads_csv(OPENLEADS_CSV)
    assert len(rows) == 4
    assert rows[0]["name"] == "Blue Ridge Roofing LLC"
    assert rows[0]["phone"] == "(540) 555-0101"
    assert rows[0]["owner_first_name"] == "Dana"
    assert rows[0]["score"] == "80"
    assert rows[3]["owner_first_name"] == ""


def test_read_openleads_fills_missing_optional_columns(tmp_path):
    path = write_csv(
        tmp_path,
        "Name,Phone,Business_Key\nBlue Ridge Roofing LLC,(540) 555-0101,abc123\n",
    )
    rows = read_openleads_csv(path)
    assert rows[0]["name"] == "Blue Ridge Roofing LLC"
    assert rows[0]["business_key"] == "abc123"
    assert rows[0]["score"] == ""
    assert rows[0]["category"] == ""


def test_read_openleads_rejects_plain_leadloop_csv():
    with pytest.raises(ValueError, match="not an openleads leads.csv file"):
        read_openleads_csv(SAMPLE_CSV)


def test_read_openleads_rejects_empty_file(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        read_openleads_csv(write_csv(tmp_path, ""))


# --- mapping one row --------------------------------------------------------

def test_map_openleads_row_makes_company_from_business_name():
    row = {
        "name": "Blue Ridge Roofing LLC",
        "category": "roofing",
        "phone": "(540) 555-0101",
        "owner_first_name": "Dana",
        "business_key": "943ce766df298627",
        "score": "80",
    }
    fields, converted = map_openleads_row(row, country="US")
    assert fields == {
        "name": "Dana",
        "email": "",
        "phone": "+15405550101",
        "company": "Blue Ridge Roofing LLC",
        "role": "",
        "source": "openleads",
    }
    assert converted is True


def test_map_openleads_row_without_country_keeps_phone_as_written():
    row = {"name": "Summit Plumbing", "phone": "540 555 0103", "owner_first_name": ""}
    fields, converted = map_openleads_row(row)
    assert fields["name"] == ""
    assert fields["company"] == "Summit Plumbing"
    assert fields["phone"] == "540 555 0103"
    assert converted is False


def test_map_openleads_row_uses_given_source_and_rejects_bad_country():
    row = {"name": "Summit Plumbing", "phone": "+15405550103"}
    fields, converted = map_openleads_row(row, source="market_list")
    assert fields["source"] == "market_list"
    assert fields["phone"] == "+15405550103"
    assert converted is True

    with pytest.raises(ValueError, match="Unsupported country"):
        map_openleads_row(row, country="XX")


def test_describe_openleads_row_has_score_site_and_key():
    text = describe_openleads_row(
        {
            "category": "roofing",
            "score": "80",
            "business_key": "943ce766df298627",
            "domain": "",
            "website": "",
        }
    )
    assert text == "score 80, roofing, no website in the data, key 943ce766df298627"

    text = describe_openleads_row(
        {
            "category": "tree service",
            "score": "65",
            "business_key": "72b9ebb90098f9e1",
            "domain": "valleytree-example.invalid",
        }
    )
    assert text == (
        "score 65, tree service, website valleytree-example.invalid, "
        "key 72b9ebb90098f9e1"
    )


# --- importing --------------------------------------------------------------

def test_import_openleads_maps_fields_and_writes_history(conn):
    rows = read_openleads_csv(OPENLEADS_CSV)
    result = import_openleads(conn, rows, country="US")

    assert result.total_rows == 4
    assert result.added == 4
    assert result.duplicates == 0
    assert result.phones_not_converted == 0
    assert count_leads(conn) == 4

    lead = conn.execute("SELECT * FROM leads WHERE id = 1").fetchone()
    assert lead["name"] == "Dana"
    assert lead["company"] == "Blue Ridge Roofing LLC"
    assert lead["phone"] == "+15405550101"
    assert lead["email"] is None
    assert lead["source"] == "openleads"
    assert lead["status"] == "new"

    events = get_events(conn, 1)
    assert len(events) == 1
    assert events[0].type == "imported"
    assert events[0].message == (
        "Imported from openleads (score 80, roofing, no website in the data, "
        "key 943ce766df298627)"
    )

    # The last sample row has no owner name: the company name is still set.
    lead = conn.execute("SELECT * FROM leads WHERE id = 4").fetchone()
    assert lead["name"] == ""
    assert lead["company"] == "Summit Plumbing"


def test_import_openleads_uses_given_source(conn):
    import_openleads(conn, read_openleads_csv(OPENLEADS_CSV), source="roanoke_run")
    row = conn.execute("SELECT source FROM leads WHERE id = 1").fetchone()
    assert row["source"] == "roanoke_run"
    assert get_events(conn, 1)[0].message.startswith("Imported from roanoke_run (")


def test_import_openleads_twice_adds_nothing_the_second_time(conn):
    rows = read_openleads_csv(OPENLEADS_CSV)
    first = import_openleads(conn, rows, country="US")
    second = import_openleads(conn, rows, country="US")

    assert first.added == 4
    assert second.added == 0
    assert second.duplicates == 4
    assert count_leads(conn) == 4


def test_import_openleads_skips_phone_already_saved_in_another_form(conn):
    # A lead that was already cleaned: the phone is saved in E.164 form.
    insert_lead(conn, Lead(name="Dana", phone="+15405550101"))
    conn.commit()

    result = import_openleads(conn, read_openleads_csv(OPENLEADS_CSV), country="US")
    assert result.added == 3
    assert result.duplicates == 1
    assert count_leads(conn) == 4


def test_import_openleads_skips_rows_with_no_phone_and_empty_rows(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,phone,owner_first_name,business_key\n"
        "Blue Ridge Roofing LLC,(540) 555-0101,Dana,key1\n"
        "No Phone LLC,,Sam,key2\n"
        ",,,\n"
        "Valley Tree Care,540-555-0102,Marcus,key4\n",
    )
    result = import_openleads(conn, read_openleads_csv(path), country="US")
    assert result.total_rows == 4
    assert result.added == 2
    assert result.skipped_no_phone == 1
    assert result.skipped_empty == 1
    assert count_leads(conn) == 2


def test_import_openleads_counts_phones_kept_as_written(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,phone,owner_first_name,business_key\n"
        "Blue Ridge Roofing LLC,(540) 555-0101,Dana,key1\n"
        "Valley Tree Care,+15405550102,Marcus,key2\n",
    )
    # No country: the local number stays as written, the E.164 number is kept.
    result = import_openleads(conn, read_openleads_csv(path))
    assert result.added == 2
    assert result.phones_not_converted == 1

    stored = {
        row["phone"] for row in conn.execute("SELECT phone FROM leads")
    }
    assert stored == {"(540) 555-0101", "+15405550102"}


def test_import_openleads_rejects_bad_country(conn):
    with pytest.raises(ValueError, match="Unsupported country"):
        import_openleads(conn, read_openleads_csv(OPENLEADS_CSV), country="XX")
    assert count_leads(conn) == 0


# --- the whole flow ---------------------------------------------------------

def test_openleads_leads_clean_without_changes_and_run_the_demo(conn):
    import_openleads(conn, read_openleads_csv(OPENLEADS_CSV), country="US")

    summary = clean_leads(conn, "US")
    assert summary.checked == 4
    assert summary.ok == 4
    assert summary.bad_data == 0
    assert summary.updated == 0

    # openleads has no emails, so first contact goes by SMS in demo mode.
    sent = send_messages(conn, channel="sms", template="first_touch")
    assert sent.sent == 4
    calls = run_calls(conn)
    assert calls.called == 4

    statuses = {
        row["status"] for row in conn.execute("SELECT status FROM leads")
    }
    assert statuses <= {"interested", "not_interested"}


# --- command line -----------------------------------------------------------

def test_cli_import_openleads_prints_summary_and_saves(tmp_path, capsys):
    db = tmp_path / "cli.db"
    code = main(
        ["import-openleads", str(OPENLEADS_CSV), "--db", str(db), "--country", "US"]
    )
    out = capsys.readouterr().out

    assert code == 0
    assert f"Imported openleads leads from {OPENLEADS_CSV} into {db}" in out
    assert "Rows read: 4" in out
    assert "Added: 4" in out
    assert "Duplicates skipped: 0" in out
    assert "Phones not converted" not in out

    code = main(
        ["import-openleads", str(OPENLEADS_CSV), "--db", str(db), "--country", "US"]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "Added: 0" in out
    assert "Duplicates skipped: 4" in out


def test_cli_import_openleads_without_country_reports_unconverted_phones(
    tmp_path, capsys
):
    db = tmp_path / "cli.db"
    code = main(["import-openleads", str(OPENLEADS_CSV), "--db", str(db)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Added: 4" in out
    assert "Phones not converted to E.164 (kept as written): 4" in out


def test_cli_import_openleads_missing_file_returns_error(tmp_path, capsys):
    code = main(
        ["import-openleads", str(tmp_path / "nope.csv"), "--db", str(tmp_path / "x.db")]
    )
    err = capsys.readouterr().err
    assert code == 1
    assert "file not found" in err.lower()


def test_cli_import_openleads_plain_csv_returns_error(tmp_path, capsys):
    code = main(
        ["import-openleads", str(SAMPLE_CSV), "--db", str(tmp_path / "x.db")]
    )
    err = capsys.readouterr().err
    assert code == 1
    assert "not an openleads leads.csv file" in err
    assert "leadloop import" in err


def test_cli_import_openleads_bad_country_returns_error(tmp_path, capsys):
    db = tmp_path / "cli.db"
    code = main(
        ["import-openleads", str(OPENLEADS_CSV), "--db", str(db), "--country", "XX"]
    )
    err = capsys.readouterr().err
    assert code == 1
    assert "Unsupported country" in err
