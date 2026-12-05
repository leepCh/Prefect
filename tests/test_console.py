"""Developer console endpoint service checks."""

from datetime import date

from campus_chief.api.main import app
from campus_chief.config import settings
from campus_chief.services.console import dismiss_deadline, list_documents, list_deadlines, load_demo_seed
from campus_chief.services.schedule import get_schedule_and_deadlines
from campus_chief.timeutil import now_ist
from db.db import init_connection


def test_demo_seed_is_idempotent_and_shows_override(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "demo_mode", True)
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    first = load_demo_seed()
    second = load_demo_seed()
    assert first["calendar_events"] == second["calendar_events"] == 1
    assert first["timetable_rows_inserted"] == 3
    assert second["timetable_rows_inserted"] == 0
    today = now_ist().date().isoformat()
    schedule = get_schedule_and_deadlines(today, today)
    assert schedule["days"][0]["banner"] == "Today follows Thursday's timetable"
    assert {item["course_code"] for item in schedule["days"][0]["classes"]} >= {"DAA"}
    assert len(list_documents()) == 1


def test_console_endpoints_are_registered():
    paths = app.openapi()["paths"]
    assert "/documents" in paths
    assert "/deadlines" in paths
    assert "/deadlines/{deadline_id}/dismiss" in paths
    assert "/dev/seed" in paths
    assert "/knowledge/search" in paths
    assert "/exports/{filename}" in paths
    assert "/forms/distill" in paths
    assert "/forms/answers" in paths
    assert "/profile" in paths
