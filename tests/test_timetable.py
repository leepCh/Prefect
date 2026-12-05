"""Class timetable parsing, one-active guard, concurrency and dashboard tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from campus_chief.api.rejections import UploadRejected
from campus_chief.api.main import app
from campus_chief.config import settings
from campus_chief.doc_pipeline.schema import ExtractedDocument
from campus_chief.services.schedule import get_schedule_and_deadlines
from campus_chief.timetable.parsing import parse_timetable_document, validate_slots
from campus_chief.timetable.repository import commit_timetable, get_active_timetable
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


def _upload(client, filename: str):
    content = (KIT / filename).read_bytes()
    return client.post("/timetable/parse", files={"file": (filename, content, "application/pdf")})


def _commit(client, parsed, slots=None):
    return client.post("/timetable/commit", json={
        "timetable_id": parsed["timetable_id"],
        "slots": slots if slots is not None else parsed["slots"],
        "effective_start": parsed.get("effective_start"),
        "effective_end": parsed.get("effective_end"),
    })


def test_upload_parse_commit_and_slot_values(client):
    parsed_response = _upload(client, "10_class_timetable_Sem5.pdf")
    assert parsed_response.status_code == 200
    parsed = parsed_response.json()
    assert len(parsed["slots"]) == 10
    assert parsed["warnings"] == []
    assert parsed["effective_start"] == "2027-01-11"

    committed = _commit(client, parsed)
    assert committed.status_code == 200
    assert committed.json()["active"] is True

    active = client.get("/timetable").json()
    slots = active["slots"]
    monday = next(slot for slot in slots if slot["weekday"] == 0 and slot["course_code"] == "CS301")
    assert (monday["start_time"], monday["end_time"], monday["room"]) == ("10:00", "11:15", "Hall C-101")
    friday_lab = next(slot for slot in slots if slot["weekday"] == 4 and slot["course_code"] == "CS301")
    assert (friday_lab["start_time"], friday_lab["end_time"], friday_lab["room"], friday_lab["slot_type"]) == (
        "14:00", "16:00", "Lab L-3", "lab",
    )
    week = client.get("/timetable/week").json()
    assert [item["course_code"] for item in week["days"]["Monday"]] == ["CS301", "CS305"]


def test_second_upload_rejected_without_parsing(client, monkeypatch):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200

    def fail(*args, **kwargs):
        raise AssertionError("parse_document must not run when an active timetable exists")

    monkeypatch.setattr("campus_chief.api.routers.timetable.parse_document", fail)
    response = _upload(client, "11_class_timetable_ALT_should_be_rejected.pdf")
    assert response.status_code == 409
    body = response.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "timetable_exists"
    connection = init_connection(settings.db_path)
    try:
        assert connection.execute("SELECT count(*) FROM timetable WHERE status='draft'").fetchone()[0] == 0
    finally:
        connection.close()


def test_exact_file_reupload_is_duplicate_file(client):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    again = _upload(client, "10_class_timetable_Sem5.pdf")
    assert again.status_code == 409
    assert again.json()["reason"] == "duplicate_file"


def test_delete_then_alternative_upload_is_accepted(client):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    active = client.get("/timetable").json()["timetable"]
    assert client.delete(f"/timetable/{active['id']}").status_code == 200
    alternative = _upload(client, "11_class_timetable_ALT_should_be_rejected.pdf")
    assert alternative.status_code == 200
    assert len(alternative.json()["slots"]) == 5


def test_concurrent_commits_leave_exactly_one_active(client):
    first = _upload(client, "10_class_timetable_Sem5.pdf").json()
    second = _upload(client, "11_class_timetable_ALT_should_be_rejected.pdf").json()

    def attempt(parsed):
        try:
            commit_timetable(parsed["timetable_id"], parsed["slots"])
            return "ok"
        except UploadRejected as exc:
            return exc.reason

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [first, second]))
    assert sorted(results) == ["ok", "timetable_exists"]
    connection = init_connection(settings.db_path)
    try:
        assert connection.execute("SELECT count(*) FROM timetable WHERE status='active'").fetchone()[0] == 1
    finally:
        connection.close()


def test_ambiguous_time_and_missing_weekday_are_flagged_not_invented():
    document = ExtractedDocument(
        doc_type="class_timetable",
        raw_text="Effective: Jan 11, 2027 to May 7, 2027",
        tables=[[
            ["Day", "Time", "Course Code", "Course Name", "Type", "Room", "Instructor"],
            ["Mon", "10:00 - 11:15", "CS301", "Database Systems", "Lecture", "Hall C-101", "Dr. Meera Iyer"],
            ["", "9:00 AM - 10:00 AM", "CS305", "Operating Systems", "Lecture", "Hall C-102", "Dr. Rahul Menon"],
        ]],
        extractor_used="table",
    )
    parsed = parse_timetable_document(document)
    assert parsed["slots"] == []
    reasons = " ".join(item["reason"] for item in parsed["unparsed"])
    assert "ambiguous AM/PM" in reasons
    assert "weekday" in reasons


def test_dashboard_uses_timetable_range_and_weekday(client):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    monday = get_schedule_and_deadlines("2027-01-18", "2027-01-18")
    classes = monday["days"][0]["classes"]
    assert [(item["course_code"], item["start_time"]) for item in classes] == [("CS301", "10:00"), ("CS305", "11:30")]
    outside = get_schedule_and_deadlines("2026-12-05", "2026-12-05")
    assert outside["days"][0]["classes"] == []


def test_missing_database_returns_no_active_timetable(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "missing")
    assert get_active_timetable() is None


def test_exam_day_keeps_classes_and_flags_exam(client):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    connection = init_connection(settings.db_path)
    connection.execute(
        "INSERT INTO calendar_events(title,event_type,start_at,end_at) VALUES(?,?,?,?)",
        ("Fall Final Examinations Begin", "exam_window", "2027-01-18T00:00:00+05:30", "2027-01-18T23:59:59+05:30"),
    )
    connection.commit()
    connection.close()
    day = get_schedule_and_deadlines("2027-01-18", "2027-01-18")["days"][0]
    assert day["has_exam"] is True
    assert len(day["classes"]) == 2


def test_mcp_get_timetable_returns_active_week(client):
    from campus_chief.mcp_server import get_timetable as mcp_get_timetable

    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    result = mcp_get_timetable()
    assert result["timetable"]["status"] == "active"
    assert [slot["course_code"] for slot in result["days"]["Monday"]] == ["CS301", "CS305"]


def test_validation_warns_for_overlap_and_missing_room():
    warnings = validate_slots([
        {"weekday": 0, "start_time": "10:00", "end_time": "11:15", "course_code": "CS301", "room": "Hall C-101"},
        {"weekday": 0, "start_time": "11:00", "end_time": "12:00", "course_code": "CS305", "room": None},
        {"weekday": 1, "start_time": "12:00", "end_time": "11:00", "course_code": "MA201", "room": "Hall A-12"},
    ])
    assert any("Overlapping slots on Monday" in warning for warning in warnings)
    assert any("Missing room for CS305" in warning for warning in warnings)
    assert any("End time is not after start time for MA201" in warning for warning in warnings)


def test_commit_warns_but_does_not_block_slots_on_holidays(client):
    connection = init_connection(settings.db_path)
    connection.execute(
        "INSERT INTO calendar_events(title,event_type,start_at,end_at) VALUES(?,?,?,?)",
        ("Republic Day", "holiday", "2027-01-25T00:00:00+05:30", "2027-01-25T23:59:59+05:30"),
    )
    connection.commit()
    connection.close()
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    response = _commit(client, parsed)
    assert response.status_code == 200
    warnings = response.json()["warnings"]
    assert any("2027-01-25" in warning and "Republic Day" in warning for warning in warnings)
    assert response.json()["active"] is True


def test_reading_day_suppresses_timetable_classes(client):
    parsed = _upload(client, "10_class_timetable_Sem5.pdf").json()
    assert _commit(client, parsed).status_code == 200
    connection = init_connection(settings.db_path)
    connection.execute(
        "INSERT INTO calendar_events(title,event_type,start_at,end_at) VALUES(?,?,?,?)",
        ("Reading Day", "class", "2027-01-18T00:00:00+05:30", "2027-01-18T23:59:59+05:30"),
    )
    connection.commit()
    connection.close()
    day = get_schedule_and_deadlines("2027-01-18", "2027-01-18")["days"][0]
    assert day["classes"] == []
    assert day["no_classes_reason"] == "Reading Day"
