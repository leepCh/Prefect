"""Tests for weekly digest and multi-event ICS schedule export."""

from pathlib import Path

from fastapi.testclient import TestClient

from campus_chief.api.main import app
from campus_chief.config import settings
from campus_chief.services.console import create_manual_deadline, update_deadline_status
from campus_chief.services.exports import build_schedule_ics, get_weekly_digest
from db.db import init_connection


def _seed_sample_schedule() -> None:
    conn = init_connection(settings.db_path)
    try:
        conn.execute(
            "INSERT INTO documents(doc_id, filename, doc_type, sha256) VALUES('doc_cal', 'cal.pdf', 'academic_calendar', 'sha_cal')"
        )
        conn.execute(
            "INSERT INTO calendar_events(source_doc_id, title, event_type, start_at, end_at) "
            "VALUES('doc_cal', 'Winter Fest, Day 1', 'fest', '2026-12-15T09:00:00+05:30', '2026-12-15T18:00:00+05:30')"
        )
        cur = conn.execute(
            "INSERT INTO timetable(name, file_sha256, status) VALUES('Fall', 'sha_tt', 'active')"
        )
        tt_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO timetable_slots(timetable_id, weekday, start_time, end_time, course_code, course_name, slot_type, room, instructor) "
            "VALUES(?, 0, '09:00', '10:00', 'CS301', 'Operating Systems', 'lecture', 'A-101', 'Dr. Rao')",
            (tt_id,),
        )
        conn.commit()
    finally:
        conn.close()


def test_build_schedule_ics_includes_classes_events_and_active_deadlines():
    _seed_sample_schedule()
    create_manual_deadline("OS Lab 2", "2026-12-16T23:59:00+05:30", course_code="CS301")
    dismissed = create_manual_deadline("Old Task", "2026-12-16T12:00:00+05:30", course_code="CS301")
    update_deadline_status(dismissed["deadline_id"], "dismissed")

    # 2026-12-14 is Monday (weekday 0)
    result = build_schedule_ics("2026-12-14", "2026-12-16")
    assert result["event_count"] == 3  # 1 Monday class + 1 fest event + 1 active deadline
    ics_text = Path(result["path"]).read_text(encoding="utf-8")
    assert "BEGIN:VCALENDAR" in ics_text
    assert "SUMMARY:CS301: Operating Systems (lecture)" in ics_text
    assert "LOCATION:A-101" in ics_text
    assert "SUMMARY:Winter Fest\\, Day 1" in ics_text
    assert "SUMMARY:DUE: [CS301] OS Lab 2" in ics_text
    assert "Old Task" not in ics_text


def test_weekly_digest_and_export_endpoints():
    _seed_sample_schedule()
    create_manual_deadline("Quiz 1", "2026-12-15T14:00:00+05:30", course_code="CS301")

    digest = get_weekly_digest(start_date="2026-12-14", days=7)
    assert digest["total_classes"] == 1
    assert len(digest["calendar_events"]) == 1
    assert len(digest["deadlines_in_window"]) == 1

    client = TestClient(app)
    digest_resp = client.get("/schedule/digest", params={"start": "2026-12-14", "days": 7})
    assert digest_resp.status_code == 200
    assert digest_resp.json()["total_classes"] == 1

    export_resp = client.post(
        "/exports/ics",
        json={"start_date": "2026-12-14", "end_date": "2026-12-16"},
    )
    assert export_resp.status_code == 200
    filename = export_resp.json()["filename"]

    dl_resp = client.get(f"/exports/{filename}")
    assert dl_resp.status_code == 200
    assert b"BEGIN:VCALENDAR" in dl_resp.content
