"""Tests for Step 9: the FastAPI routes for leads, history, import, send and calls."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadloop import __version__
from leadloop.api import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = REPO_ROOT / "examples" / "sample_leads.csv"
OPENLEADS_CSV = REPO_ROOT / "examples" / "openleads_leads.csv"


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(tmp_path / "api.db")
    with TestClient(app) as test_client:
        yield test_client


def upload_sample(client: TestClient, name: str = "sample_leads.csv"):
    data = SAMPLE_CSV.read_bytes()
    return client.post(
        "/leads/import", files={"file": (name, data, "text/csv")}
    )


def import_sample(client: TestClient) -> None:
    response = upload_sample(client)
    assert response.status_code == 200
    assert response.json()["added"] == 10


# --- health ----------------------------------------------------------------

def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_docs_page_is_available(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "swagger" in response.text.lower()


def test_openapi_lists_the_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) >= {
        "/health",
        "/summary",
        "/leads",
        "/leads/{lead_id}",
        "/leads/import",
        "/leads/import-openleads",
        "/send",
        "/calls",
    }


# --- summary ---------------------------------------------------------------

def test_summary_is_zero_at_first(client):
    response = client.get("/summary")
    assert response.status_code == 200
    assert response.json() == {
        "total": 0,
        "new": 0,
        "bad_data": 0,
        "contacted": 0,
        "called": 0,
        "interested": 0,
        "not_interested": 0,
        "do_not_call": 0,
    }


def test_summary_follows_the_demo_flow(client):
    import_sample(client)
    assert client.get("/summary").json()["new"] == 10
    assert client.get("/summary").json()["total"] == 10

    client.post("/send", json={"channel": "email"})
    after_send = client.get("/summary").json()
    assert after_send["new"] == 0
    assert after_send["contacted"] == 10
    assert after_send["called"] == 0

    client.post("/calls", json={})
    after_calls = client.get("/summary").json()
    assert after_calls["contacted"] == 2
    assert after_calls["called"] == 0
    assert after_calls["interested"] == 6
    assert after_calls["not_interested"] == 2
    assert after_calls["total"] == 10


# --- list leads ------------------------------------------------------------

def test_list_leads_is_empty_at_first(client):
    response = client.get("/leads")
    assert response.status_code == 200
    assert response.json() == []


def test_list_leads_returns_all_fields(client):
    import_sample(client)
    response = client.get("/leads")
    assert response.status_code == 200
    leads = response.json()
    assert len(leads) == 10
    first = leads[0]
    assert first["id"] == 1
    assert first["name"] == "Ada Okafor"
    assert first["email"] == "ada.okafor@example.com"
    assert set(first) == {
        "id",
        "name",
        "email",
        "phone",
        "company",
        "role",
        "source",
        "status",
        "clean_note",
        "created_at",
        "updated_at",
    }
    assert first["status"] == "new"
    assert first["source"] == "example_list_a"


def test_list_leads_limit_and_offset(client):
    import_sample(client)
    page = client.get("/leads", params={"limit": 3, "offset": 2}).json()
    assert [lead["id"] for lead in page] == [3, 4, 5]


def test_list_leads_filters_by_status(client):
    import_sample(client)
    assert len(client.get("/leads", params={"status": "new"}).json()) == 10
    assert client.get("/leads", params={"status": "called"}).json() == []

    client.post("/send", json={"channel": "email"})
    assert len(client.get("/leads", params={"status": "new"}).json()) == 0
    assert len(client.get("/leads", params={"status": "contacted"}).json()) == 10


def test_list_leads_rejects_unknown_status(client):
    response = client.get("/leads", params={"status": "sleeping"})
    assert response.status_code == 400
    assert "Unknown status" in response.json()["detail"]


def test_list_leads_validates_limit(client):
    assert client.get("/leads", params={"limit": 0}).status_code == 422
    assert client.get("/leads", params={"limit": 5000}).status_code == 422


# --- one lead with its history --------------------------------------------

def test_get_lead_returns_lead_and_history(client):
    import_sample(client)
    response = client.get("/leads/1")
    assert response.status_code == 200
    lead = response.json()

    assert lead["id"] == 1
    assert lead["name"] == "Ada Okafor"
    assert [event["type"] for event in lead["events"]] == ["imported"]
    event = lead["events"][0]
    assert event["lead_id"] == 1
    assert event["message"] == "Imported from example_list_a"
    assert event["channel"] == ""
    assert event["created_at"]


def test_get_unknown_lead_returns_404(client):
    response = client.get("/leads/999")
    assert response.status_code == 404
    assert "No lead with id 999" in response.json()["detail"]


# --- import ----------------------------------------------------------------

def test_import_upload_adds_rows_and_history(client):
    response = upload_sample(client)
    assert response.status_code == 200
    assert response.json() == {
        "rows_read": 10,
        "added": 10,
        "duplicates": 0,
        "skipped_no_contact": 0,
        "skipped_empty": 0,
    }
    detail = client.get("/leads/1").json()
    assert [event["type"] for event in detail["events"]] == ["imported"]


def test_import_upload_uses_file_name_as_source(client):
    upload_sample(client, name="march_list.csv")
    assert client.get("/leads/1").json()["source"] == "example_list_a"

    small = "name,email\nAda Okafor,ada@example.com\n"
    response = client.post(
        "/leads/import",
        files={"file": ("april_list.csv", small.encode(), "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["added"] == 1
    assert client.get("/leads/11").json()["source"] == "april_list"


def test_import_upload_can_set_source(client):
    small = "name,email\nAda Okafor,ada@example.com\n"
    response = client.post(
        "/leads/import",
        params={"source": "tradeshow"},
        files={"file": ("leads.csv", small.encode(), "text/csv")},
    )
    assert response.status_code == 200
    assert client.get("/leads/1").json()["source"] == "tradeshow"


def test_import_same_file_twice_skips_duplicates(client):
    upload_sample(client)
    second = upload_sample(client)
    assert second.status_code == 200
    assert second.json()["added"] == 0
    assert second.json()["duplicates"] == 10
    assert len(client.get("/leads").json()) == 10


def test_import_bad_header_returns_400(client):
    response = client.post(
        "/leads/import",
        files={"file": ("bad.csv", b"colour,size\nblue,large\n", "text/csv")},
    )
    assert response.status_code == 400
    assert "none of these columns" in response.json()["detail"]


def test_import_empty_file_returns_400(client):
    response = client.post(
        "/leads/import",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_import_non_utf8_file_returns_400(client):
    response = client.post(
        "/leads/import",
        files={"file": ("binary.csv", b"\xff\xfe\x00\x01", "text/csv")},
    )
    assert response.status_code == 400
    assert "UTF-8" in response.json()["detail"]


# --- openleads import -------------------------------------------------------

def upload_openleads(client: TestClient, params=None, name: str = "leads.csv"):
    data = OPENLEADS_CSV.read_bytes()
    return client.post(
        "/leads/import-openleads",
        params=params or {},
        files={"file": (name, data, "text/csv")},
    )


def test_import_openleads_upload_adds_rows_and_history(client):
    response = upload_openleads(client, params={"country": "US"})
    assert response.status_code == 200
    assert response.json() == {
        "rows_read": 4,
        "added": 4,
        "duplicates": 0,
        "skipped_no_phone": 0,
        "skipped_empty": 0,
        "phones_not_converted": 0,
    }

    leads = client.get("/leads").json()
    assert len(leads) == 4
    first = leads[0]
    assert first["name"] == "Dana"
    assert first["company"] == "Blue Ridge Roofing LLC"
    assert first["phone"] == "+15405550101"
    assert first["email"] is None
    assert first["source"] == "openleads"

    history = client.get("/leads/1").json()["events"]
    assert [event["type"] for event in history] == ["imported"]
    assert history[0]["message"].startswith("Imported from openleads (score 80,")


def test_import_openleads_upload_without_country_reports_unconverted(client):
    response = upload_openleads(client)
    assert response.status_code == 200
    body = response.json()
    assert body["added"] == 4
    assert body["phones_not_converted"] == 4
    assert client.get("/leads/1").json()["phone"] == "(540) 555-0101"


def test_import_openleads_upload_uses_env_country(client, monkeypatch):
    monkeypatch.setenv("LEADLOOP_DEFAULT_COUNTRY", "US")
    response = upload_openleads(client)
    assert response.status_code == 200
    assert response.json()["phones_not_converted"] == 0
    assert client.get("/leads/1").json()["phone"] == "+15405550101"


def test_import_openleads_upload_can_set_source(client):
    response = upload_openleads(client, params={"source": "roanoke_run"})
    assert response.status_code == 200
    assert client.get("/leads/1").json()["source"] == "roanoke_run"


def test_import_openleads_same_file_twice_skips_duplicates(client):
    upload_openleads(client, params={"country": "US"})
    second = upload_openleads(client, params={"country": "US"})
    assert second.status_code == 200
    assert second.json()["added"] == 0
    assert second.json()["duplicates"] == 4
    assert len(client.get("/leads").json()) == 4


def test_import_openleads_plain_csv_returns_400(client):
    response = client.post(
        "/leads/import-openleads",
        files={"file": ("sample_leads.csv", SAMPLE_CSV.read_bytes(), "text/csv")},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "not an openleads leads.csv file" in detail
    assert "leadloop import" in detail


def test_import_openleads_bad_country_returns_400(client):
    response = upload_openleads(client, params={"country": "XX"})
    assert response.status_code == 400
    assert "Unsupported country" in response.json()["detail"]


def test_import_openleads_empty_file_returns_400(client):
    response = client.post(
        "/leads/import-openleads",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_import_openleads_non_utf8_file_returns_400(client):
    response = client.post(
        "/leads/import-openleads",
        files={"file": ("binary.csv", b"\xff\xfe\x00\x01", "text/csv")},
    )
    assert response.status_code == 400
    assert "UTF-8" in response.json()["detail"]


def test_import_openleads_demo_flow_over_http(client):
    assert upload_openleads(client, params={"country": "US"}).json()["added"] == 4
    assert client.post("/send", json={"channel": "sms"}).json()["sent"] == 4
    assert client.post("/calls", json={}).json()["called"] == 4
    assert client.get("/summary").json()["total"] == 4


# --- send ------------------------------------------------------------------

def test_send_email_marks_leads_contacted(client):
    import_sample(client)
    response = client.post("/send", json={"channel": "email", "template": "first_touch"})
    assert response.status_code == 200
    body = response.json()

    assert body["channel"] == "email"
    assert body["template"] == "first_touch"
    assert body["sent"] == 10
    assert body["skipped_no_address"] == 0
    assert body["failed"] == 0
    assert body["lead_ids"] == list(range(1, 11))

    detail = client.get("/leads/1").json()
    assert detail["status"] == "contacted"
    assert [event["type"] for event in detail["events"]] == ["imported", "email_sent"]
    assert detail["events"][1]["channel"] == "email"


def test_send_defaults_to_first_touch_email(client):
    import_sample(client)
    response = client.post("/send", json={})
    assert response.status_code == 200
    assert response.json()["channel"] == "email"
    assert response.json()["sent"] == 10


def test_send_sms_skips_leads_without_a_phone(client):
    import_sample(client)
    response = client.post("/send", json={"channel": "sms"})
    assert response.status_code == 200
    body = response.json()
    assert body["sent"] == 8
    assert body["skipped_no_address"] == 2
    assert body["lead_ids"] == [1, 2, 3, 4, 5, 7, 8, 9]


def test_send_respects_limit(client):
    import_sample(client)
    body = client.post("/send", json={"limit": 3}).json()
    assert body["sent"] == 3
    assert body["lead_ids"] == [1, 2, 3]
    assert client.get("/leads/4").json()["status"] == "new"


def test_send_twice_sends_nothing_the_second_time(client):
    import_sample(client)
    client.post("/send", json={})
    second = client.post("/send", json={}).json()
    assert second["sent"] == 0


def test_send_unknown_template_returns_400(client):
    import_sample(client)
    response = client.post("/send", json={"template": "nope"})
    assert response.status_code == 400
    assert "Unknown template" in response.json()["detail"]


def test_send_bad_channel_returns_422(client):
    response = client.post("/send", json={"channel": "fax"})
    assert response.status_code == 422


def test_send_bad_limit_returns_422(client):
    response = client.post("/send", json={"limit": 0})
    assert response.status_code == 422


# --- calls -----------------------------------------------------------------

def test_calls_move_contacted_leads_to_called(client):
    import_sample(client)
    client.post("/send", json={})

    response = client.post("/calls", json={})
    assert response.status_code == 200
    body = response.json()

    assert body["called"] == 8
    assert body["answered"] == 8
    assert body["interested"] == 6
    assert body["not_interested"] == 2
    assert body["lead_ids"] == [1, 2, 3, 4, 5, 7, 8, 9]

    detail = client.get("/leads/1").json()
    assert detail["status"] == "interested"
    assert [event["type"] for event in detail["events"]] == [
        "imported",
        "email_sent",
        "call_started",
        "call_answered",
        "call_result",
    ]
    assert detail["events"][-1]["message"].startswith("Outcome: interested.")

    # Lead 6 has email only, so it stays contacted.
    assert client.get("/leads/6").json()["status"] == "contacted"


def test_calls_with_empty_body_work(client):
    import_sample(client)
    client.post("/send", json={})
    response = client.post("/calls")
    assert response.status_code == 200
    assert response.json()["called"] == 8


def test_calls_respect_limit(client):
    import_sample(client)
    client.post("/send", json={})
    body = client.post("/calls", json={"limit": 2}).json()
    assert body["called"] == 2
    assert body["lead_ids"] == [1, 2]
    assert client.get("/leads/3").json()["status"] == "contacted"


def test_calls_with_no_contacted_leads_calls_nobody(client):
    import_sample(client)
    body = client.post("/calls", json={}).json()
    assert body["called"] == 0
    assert body["lead_ids"] == []


def test_calls_bad_limit_returns_422(client):
    response = client.post("/calls", json={"limit": 0})
    assert response.status_code == 422


# --- the whole demo flow over HTTP -----------------------------------------

def test_whole_demo_flow_over_http(client):
    assert upload_sample(client).json()["added"] == 10
    assert client.post("/send", json={"channel": "email"}).json()["sent"] == 10
    assert client.post("/calls", json={}).json()["called"] == 8

    interested = client.get("/leads", params={"status": "interested"}).json()
    assert [lead["id"] for lead in interested] == [1, 2, 4, 5, 7, 8]
    not_interested = client.get("/leads", params={"status": "not_interested"}).json()
    assert [lead["id"] for lead in not_interested] == [3, 9]

    history = client.get("/leads/2").json()["events"]
    assert [event["type"] for event in history] == [
        "imported",
        "email_sent",
        "call_started",
        "call_answered",
        "call_result",
    ]
    # Events are oldest first.
    assert [event["id"] for event in history] == sorted(event["id"] for event in history)


# --- serving the built dashboard -------------------------------------------

def test_built_dashboard_is_served_at_root(tmp_path):
    web_dir = tmp_path / "dist"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<h1>leadloop dashboard</h1>", encoding="utf-8")

    app = create_app(tmp_path / "api.db", web_dir=web_dir)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "leadloop dashboard" in page.text
        # The API routes still work next to the dashboard.
        assert client.get("/health").status_code == 200
        assert client.get("/leads").json() == []
        assert client.get("/summary").json()["total"] == 0


def test_missing_dashboard_folder_is_skipped(tmp_path):
    app = create_app(tmp_path / "api.db", web_dir=tmp_path / "does_not_exist")
    with TestClient(app) as client:
        assert client.get("/").status_code == 404
        assert client.get("/health").status_code == 200


# --- the app with no database argument -------------------------------------

def test_create_app_uses_env_database(tmp_path, monkeypatch):
    monkeypatch.setenv("LEADLOOP_DB", str(tmp_path / "from_env.db"))
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/leads").json() == []
    assert (tmp_path / "from_env.db").is_file()
