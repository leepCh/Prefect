"""Schedule, deadline approval and MCP safety tests."""

import json
from datetime import date, timedelta

import pytest

from campus_chief.config import settings
from campus_chief.services.actions import execute_approved_action
from campus_chief.services.approvals import approve
from campus_chief.services.deadlines import log_verbal_deadline, propose_deadline_action
from campus_chief.services.schedule import get_schedule_and_deadlines
from campus_chief.mcp_server import EXPOSED_TOOLS, mcp
from db.db import init_connection


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    return settings.db_path


def test_override_uses_effective_weekday_classes(tmp_path, monkeypatch):
    path = _db(tmp_path, monkeypatch)
    connection = init_connection(path)
    connection.execute("INSERT INTO documents(doc_id,filename,doc_type,sha256) VALUES('doc_x','x.pdf','academic_calendar','x')")
    connection.execute("INSERT INTO calendar_events(source_doc_id,title,event_type,start_at,end_at,attributes_json) VALUES('doc_x','override','timetable_override','2026-11-25T00:00:00+05:30','2026-11-25T23:59:59+05:30',?)", (json.dumps({"override_day_of_week":"Thursday"}),))
    connection.execute("INSERT INTO timetable(name,file_sha256,status) VALUES('Legacy test','test-sha-1','active')")
    timetable_id = connection.execute("SELECT id FROM timetable WHERE status='active'").fetchone()[0]
    connection.execute(
        "INSERT INTO timetable_slots(timetable_id,weekday,course_code,start_time,end_time,room,slot_type) VALUES(?,3,'DAA','09:00','10:00','A1','lecture')",
        (timetable_id,),
    )
    connection.commit()
    connection.close()
    result = get_schedule_and_deadlines("2026-11-25", "2026-11-25", db_path=path)
    assert result["days"][0]["effective_weekday"] == "Thursday"
    assert result["days"][0]["banner"] == "Today follows Thursday's timetable"
    assert result["days"][0]["classes"][0]["course_code"] == "DAA"


def test_verbal_deadline_and_propose_are_idempotent(tmp_path, monkeypatch):
    path = _db(tmp_path, monkeypatch)
    connection = init_connection(path)
    connection.execute("INSERT INTO timetable(name,file_sha256,status) VALUES('Legacy test','test-sha-2','active')")
    timetable_id = connection.execute("SELECT id FROM timetable WHERE status='active'").fetchone()[0]
    connection.execute(
        "INSERT INTO timetable_slots(timetable_id,weekday,course_code,start_time,end_time,slot_type) VALUES(?,0,'DAA','09:00','10:00','lecture')",
        (timetable_id,),
    )
    connection.commit()
    connection.close()
    result = log_verbal_deadline("DAA assignment due Friday 5 PM", "2026-11-25T10:00:00+05:30", db_path=path)
    assert result["deadline"]["course_code"] == "DAA"
    assert result["deadline"]["due_at"] == "2026-11-27T17:00:00+05:30"
    second = propose_deadline_action(result["deadline"], {"type":"add_calendar_event","title":result["deadline"]["title"],"start_at":result["deadline"]["due_at"],"end_at":result["deadline"]["due_at"]}, db_path=path)
    assert result["action_id"] == second["action_id"]
    connection = init_connection(path)
    assert connection.execute("SELECT count(*) FROM deadlines").fetchone()[0] == 1
    assert connection.execute("SELECT count(*) FROM approval_queue").fetchone()[0] == 1
    connection.close()


def test_execute_requires_approval_and_writes_valid_ics(tmp_path, monkeypatch):
    path = _db(tmp_path, monkeypatch)
    pending = propose_deadline_action(
        {"title":"Lab report","due_at":"2026-12-01T17:00:00+05:30","source":"manual"},
        {"type":"add_calendar_event","title":"Lab report","start_at":"2026-12-01T17:00:00+05:30","end_at":"2026-12-01T18:00:00+05:30"}, db_path=path)
    with pytest.raises(PermissionError):
        execute_approved_action(pending["action_id"], db_path=path)
    approve(pending["action_id"], db_path=path)
    result = execute_approved_action(pending["action_id"], db_path=path)
    assert result["status"] == "executed"
    data = open(result["result"]["path"], "rb").read()
    assert b"\r\n" in data and b"BEGIN:VEVENT\r\n" in data and b"BEGIN:VALARM\r\n" in data
    assert b"DTSTART:20261201T113000Z" in data
    assert data.endswith(b"END:VCALENDAR\r\n")


def test_mcp_exposes_required_tools_without_approval_tools():
    names = {tool.name for tool in mcp._tool_manager.list_tools()}
    assert names == set(EXPOSED_TOOLS)
    assert "approve" not in names and "reject" not in names
