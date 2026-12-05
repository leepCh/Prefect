"""Academic calendar duplicate, conflict and replace-path tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from campus_chief.api.main import app
from campus_chief.calendar.conflicts import normalize_match_title, titles_match
from campus_chief.config import settings
from db.db import init_connection

KIT = Path(__file__).resolve().parents[1] / "campus_chief_test_kit"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A TestClient with an isolated data directory and no API token."""
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    monkeypatch.setattr(settings, "api_token", None)
    monkeypatch.delenv("API_TOKEN", raising=False)
    init_connection(settings.db_path).close()
    return TestClient(app)


def _parse(client, filename: str):
    content = (KIT / filename).read_bytes()
    return client.post(
        "/calendar/parse",
        data={"academic_year_hint": "2026-27", "mode": "auto", "commit": "false"},
        files={"file": (filename, content, "application/pdf")},
    )


def _commit(client, parsed):
    return client.post("/calendar/commit", json={"doc_id": parsed["doc_id"], "drafts": [
        {key: value for key, value in draft.items() if key not in {"match_status", "conflict_with"}}
        for draft in parsed["drafts"]
    ]})


def _event_count():
    connection = init_connection(settings.db_path)
    try:
        return connection.execute("SELECT count(*) FROM calendar_events").fetchone()[0]
    finally:
        connection.close()


def test_commit_base_calendar_20_dated_events(client):
    parsed = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert len(parsed["drafts"]) == 20
    assert {item["status"] for item in parsed["candidate_statuses"]} == {"NEW"}
    committed = _commit(client, parsed)
    assert committed.status_code == 200
    assert committed.json()["inserted"] == 20
    assert _event_count() == 20


def test_conflicting_calendar_is_rejected_atomically(client):
    base = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert _commit(client, base).status_code == 200
    parsed = _parse(client, "12_academic_calendar_CONFLICTING_should_be_rejected.pdf").json()
    statuses = [item["status"] for item in parsed["candidate_statuses"]]
    assert statuses.count("CONFLICT") == 4
    assert statuses.count("DUPLICATE") == 1
    response = _commit(client, parsed)
    assert response.status_code == 409
    body = response.json()
    assert body["reason"] == "calendar_conflict"
    assert len(body["details"]["conflicts"]) == 4
    events = {item["event"] for item in body["details"]["conflicts"]}
    assert any("Fall Final Examinations Begin" in event for event in events)
    assert any("Fall Final Examinations End" in event for event in events)
    assert _event_count() == 20


def test_addon_calendar_inserts_only_new_events(client):
    base = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert _commit(client, base).status_code == 200
    parsed = _parse(client, "13_academic_calendar_ADDON_should_merge.pdf").json()
    statuses = [item["status"] for item in parsed["candidate_statuses"]]
    assert statuses.count("DUPLICATE") == 2
    assert statuses.count("NEW") == 2
    response = _commit(client, parsed)
    assert response.status_code == 200
    assert response.json()["inserted"] == 2
    assert response.json()["skipped_duplicates"] == 2
    assert _event_count() == 22


def test_reupload_committed_calendar_is_duplicate_file(client):
    parsed = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert _commit(client, parsed).status_code == 200
    again = _parse(client, "01_academic_calendar_2026-27.pdf")
    assert again.status_code == 409
    assert again.json()["reason"] == "duplicate_file"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR is not installed")
def test_scanned_calendar_merges_without_conflicts(client):
    base = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert _commit(client, base).status_code == 200
    parsed = _parse(client, "02_scanned_dept_calendar_OCR.pdf").json()
    assert len(parsed["drafts"]) == 6
    assert not [item for item in parsed["candidate_statuses"] if item["status"] == "CONFLICT"]
    response = _commit(client, parsed)
    assert response.status_code == 200
    assert response.json()["inserted"] == 6


def test_delete_calendar_upload_then_commit_replacement(client):
    base = _parse(client, "01_academic_calendar_2026-27.pdf").json()
    assert _commit(client, base).status_code == 200
    parsed = _parse(client, "12_academic_calendar_CONFLICTING_should_be_rejected.pdf").json()
    assert _commit(client, parsed).status_code == 409
    assert client.delete(f"/calendar/uploads/{base['doc_id']}").status_code == 200
    assert _event_count() == 0
    response = _commit(client, parsed)
    assert response.status_code == 200
    assert response.json()["inserted"] == 5


def test_title_normalization_and_similarity():
    assert normalize_match_title("Mon Last Day of Classes - Fall Semester") == "last day of classes fall semester"
    assert titles_match("Mon Last Day of Classes - Fall Semester", "Last Day of Classes - Fall Semester")
    assert titles_match("Tue — Fall Final Examinations Begin", "Fall Final Examinations Begin")
    assert not titles_match("Fall Final Examinations Begin", "Fall Final Examinations End")
    assert not titles_match("Republic Day Holiday", "Mid-Semester Examinations Begin")
