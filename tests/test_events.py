"""Tests for Step 4: the events table and the history of each lead."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from leadloop.cleaning import clean_leads
from leadloop.cli import main
from leadloop.db import connect, init_db, insert_lead
from leadloop.events import EVENT_TYPES, add_event, get_events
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


def event_types(conn, lead_id: int) -> list[str]:
    return [e.type for e in get_events(conn, lead_id)]


def write_csv(tmp_path: Path, text: str, name: str = "leads.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- events module ---------------------------------------------------------

def test_add_event_saves_and_returns_id(conn):
    lead_id = insert_lead(conn, Lead(name="Ada", email="ada@example.com"))
    event_id = add_event(conn, lead_id, "note", "Called back later", channel="phone")
    conn.commit()

    assert event_id == 1
    events = get_events(conn, lead_id)
    assert len(events) == 1
    event = events[0]
    assert event.id == 1
    assert event.lead_id == lead_id
    assert event.type == "note"
    assert event.channel == "phone"
    assert event.message == "Called back later"
    assert event.created_at


def test_event_types_cover_the_plan():
    for expected in (
        "imported",
        "cleaned",
        "email_sent",
        "sms_sent",
        "call_started",
        "call_answered",
        "call_result",
        "note",
    ):
        assert expected in EVENT_TYPES


def test_add_event_rejects_unknown_type(conn):
    lead_id = insert_lead(conn, Lead(name="Ada", email="ada@example.com"))
    with pytest.raises(ValueError, match="Unknown event type"):
        add_event(conn, lead_id, "teleported")


def test_event_needs_a_real_lead(conn):
    with pytest.raises(sqlite3.IntegrityError):
        add_event(conn, 999, "note", "No such lead")


def test_get_events_is_oldest_first_and_only_for_one_lead(conn):
    ada = insert_lead(conn, Lead(name="Ada", email="ada@example.com"))
    ben = insert_lead(conn, Lead(name="Ben", email="ben@example.com"))
    add_event(conn, ada, "imported", "first")
    add_event(conn, ben, "imported", "other lead")
    add_event(conn, ada, "note", "second")
    conn.commit()

    events = get_events(conn, ada)
    assert [e.message for e in events] == ["first", "second"]
    assert [e.message for e in get_events(conn, ben)] == ["other lead"]


def test_deleting_a_lead_deletes_its_events(conn):
    lead_id = insert_lead(conn, Lead(name="Ada", email="ada@example.com"))
    add_event(conn, lead_id, "imported")
    conn.commit()

    conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
    conn.commit()
    assert get_events(conn, lead_id) == []


# --- import writes history -------------------------------------------------

def test_import_writes_one_imported_event_for_each_new_lead(conn):
    result = import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    assert result.added == 10

    events = get_events(conn, 1)
    assert len(events) == 1
    assert events[0].type == "imported"
    assert events[0].message == "Imported from example_list_a"
    assert events[0].channel == ""

    for lead_id in range(1, 11):
        assert event_types(conn, lead_id) == ["imported"]


def test_import_without_a_source_says_just_imported(conn, tmp_path):
    path = write_csv(tmp_path, "name,email\nAda Okafor,ada@example.com\n")
    import_leads(conn, read_csv(path))
    events = get_events(conn, 1)
    assert events[0].message == "Imported"


def test_import_uses_given_source_when_csv_has_none(conn, tmp_path):
    path = write_csv(tmp_path, "name,email\nAda Okafor,ada@example.com\n")
    import_leads(conn, read_csv(path), source="march_list")
    assert get_events(conn, 1)[0].message == "Imported from march_list"


def test_second_import_adds_no_events(conn):
    rows = read_csv(SAMPLE_CSV)
    import_leads(conn, rows, source="sample")
    before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    second = import_leads(conn, rows, source="sample")
    after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    assert second.added == 0
    assert after == before == 10


def test_skipped_rows_write_no_events(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,email,phone\n"
        "Ada Okafor,ada@example.com,\n"
        "Ada Again,ADA@example.com,\n"
        "No Contact,,\n",
    )
    result = import_leads(conn, read_csv(path))
    count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert result.added == 1
    assert count == 1


# --- clean writes history --------------------------------------------------

def test_clean_writes_one_event_for_each_changed_lead(conn):
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    summary = clean_leads(conn)
    assert summary.updated == 8

    events = get_events(conn, 1)
    assert [e.type for e in events] == ["imported", "cleaned"]
    assert events[1].message == "phone: +1 555 010 1001 -> +15550101001"

    # Rows 6 and 10 have email only, so clean changes nothing for them.
    assert event_types(conn, 6) == ["imported"]
    assert event_types(conn, 10) == ["imported"]


def test_second_clean_writes_no_events(conn):
    import_leads(conn, read_csv(SAMPLE_CSV), source="sample")
    clean_leads(conn)
    before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    second = clean_leads(conn)
    after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    assert second.updated == 0
    assert after == before


def test_clean_event_lists_removed_email_and_reason(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,email,phone\nAda Okafor,ada@example,+1 555 010 1001\n",
    )
    import_leads(conn, read_csv(path))
    clean_leads(conn)

    events = get_events(conn, 1)
    cleaned = [e for e in events if e.type == "cleaned"][0]
    assert cleaned.message == "email removed; phone: +1 555 010 1001 -> +15550101001 (invalid email)"


def test_clean_event_shows_status_change_to_bad_data(conn, tmp_path):
    path = write_csv(
        tmp_path,
        "name,email,phone\nBen Carter,not-an-email,12-34\n",
    )
    import_leads(conn, read_csv(path))
    clean_leads(conn)

    events = get_events(conn, 1)
    assert [e.type for e in events] == ["imported", "cleaned"]
    assert events[1].message == (
        "email removed; phone removed; status: new -> bad_data "
        "(invalid email; invalid phone)"
    )

    # A second clean keeps the history as it is.
    clean_leads(conn)
    assert len(get_events(conn, 1)) == 2


def test_clean_event_shows_duplicate_contact_reason(conn):
    conn.execute(
        "INSERT INTO leads (name, email, phone, status, created_at, updated_at) "
        "VALUES ('Ada', 'ada@example.com', '+1 555 010 1001', 'new', 'x', 'x')"
    )
    conn.execute(
        "INSERT INTO leads (name, email, phone, status, created_at, updated_at) "
        "VALUES ('Ben', 'ben@example.com', '+15550101001', 'new', 'x', 'x')"
    )
    conn.commit()
    clean_leads(conn)

    ben_cleaned = [e for e in get_events(conn, 2) if e.type == "cleaned"]
    assert len(ben_cleaned) == 1
    assert ben_cleaned[0].message == "phone removed (phone already used by another lead)"


# --- older database files --------------------------------------------------

def test_old_database_file_gets_the_events_table(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL DEFAULT '',
            email TEXT,
            phone TEXT,
            company TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO leads (name, email, status, created_at, updated_at)
        VALUES ('Ada', 'ada@example.com', 'new', 'x', 'x');
        """
    )
    old.commit()
    old.close()

    conn = connect(path)
    init_db(conn)
    lead_id = insert_lead(conn, Lead(name="Ben", email="ben@example.com"))
    add_event(conn, lead_id, "note", "Works on an old file")
    conn.commit()
    events = get_events(conn, lead_id)
    conn.close()

    assert len(events) == 1
    assert events[0].message == "Works on an old file"


# --- command line ----------------------------------------------------------

def test_cli_history_shows_lead_and_events(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    main(["clean", "--db", str(db)])
    capsys.readouterr()

    code = main(["history", "1", "--db", str(db)])
    out = capsys.readouterr().out

    assert code == 0
    assert "Lead 1 — Ada Okafor (ada.okafor@example.com, +15550101001) [new]" in out
    assert "imported" in out
    assert "Imported from example_list_a" in out
    assert "cleaned" in out
    assert "phone: +1 555 010 1001 -> +15550101001" in out
    # The import line comes before the clean line.
    assert out.index("imported") < out.index("cleaned")


def test_cli_history_unknown_lead_returns_error(tmp_path, capsys):
    db = tmp_path / "cli.db"
    main(["import", str(SAMPLE_CSV), "--db", str(db)])
    capsys.readouterr()

    code = main(["history", "999", "--db", str(db)])
    err = capsys.readouterr().err
    assert code == 1
    assert "no lead with id 999" in err
