"""Read and demo-seed services used by the developer console."""

from __future__ import annotations

from datetime import date
import hashlib
import json
import os
from pathlib import Path

from campus_chief.config import settings
from campus_chief.timeutil import day_bounds, now_ist
from db.db import init_connection


def list_documents() -> list[dict]:
    """List registered documents using UI-friendly names."""
    connection = init_connection(settings.db_path)
    try:
        return [dict(row) for row in connection.execute("SELECT doc_id,filename,doc_type,course_code,page_count,chunk_count,ingested_at FROM documents ORDER BY ingested_at DESC")]
    finally:
        connection.close()


def list_deadlines(status: str | None = None) -> list[dict]:
    """List deadlines, optionally filtering by a validated status."""
    allowed = {"pending", "in_progress", "submitted", "missed", "dismissed", "needs_date"}
    if status and status not in allowed:
        raise ValueError(f"status must be one of {', '.join(sorted(allowed))}")
    connection = init_connection(settings.db_path)
    try:
        if status:
            rows = connection.execute("SELECT * FROM deadlines WHERE status=? ORDER BY due_at", (status,))
        else:
            rows = connection.execute("SELECT * FROM deadlines ORDER BY due_at")
        return [dict(row) for row in rows]
    finally:
        connection.close()


def set_deadline_due(deadline_id: int, due_at: str) -> bool:
    """Resolve a needs_date deadline and put it back in the pending queue."""
    connection = init_connection(settings.db_path)
    try:
        cursor = connection.execute(
            "UPDATE deadlines SET due_at=?,status='pending' WHERE deadline_id=? AND status='needs_date'",
            (due_at, deadline_id),
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def dismiss_deadline(deadline_id: int) -> bool:
    """Mark a deadline dismissed and report whether it existed."""
    connection = init_connection(settings.db_path)
    try:
        cursor = connection.execute("UPDATE deadlines SET status='dismissed' WHERE deadline_id=? AND status!='dismissed'", (deadline_id,))
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def load_demo_seed() -> dict[str, int]:
    """Idempotently seed today's timetable override, demo classes and emails."""
    if not (settings.demo_mode or os.getenv("DEMO_MODE") == "1"):
        raise PermissionError("Demo seeding is available only when DEMO_MODE=1")
    seed_path = Path(__file__).resolve().parents[2] / "seed" / "seed_emails.json"
    seed_emails = json.loads(seed_path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(b"campus-chief-demo-calendar-v1").hexdigest()
    doc_id = "doc_" + digest[:16]
    start_at, end_at = day_bounds(now_ist().date())
    connection = init_connection(settings.db_path)
    try:
        connection.execute(
            "INSERT OR IGNORE INTO documents(doc_id,filename,doc_type,sha256,metadata_json) VALUES(?,?,?,?,?)",
            (doc_id, "demo_calendar.pdf", "academic_calendar", digest, json.dumps({"demo_seed": True})),
        )
        connection.execute(
            "INSERT OR IGNORE INTO calendar_events(source_doc_id,title,event_type,start_at,end_at,attributes_json) VALUES(?,?,?,?,?,?)",
            (doc_id, "Demo timetable override", "timetable_override", start_at, end_at, json.dumps({"override_day_of_week":"Thursday","all_day":True,"evidence":"Developer console demo seed"})),
        )
        timetable = [
            (3, "DAA", "09:00", "10:00", "A-101"),
            (3, "Operating Systems", "10:15", "11:15", "B-204"),
            (0, "Database Systems", "11:30", "12:30", "C-302"),
        ]
        active = connection.execute("SELECT id FROM timetable WHERE status='active' LIMIT 1").fetchone()
        if active is None:
            cursor = connection.execute(
                "INSERT INTO timetable(name,file_sha256,status) VALUES(?,?, 'active')",
                ("Demo timetable", hashlib.sha256(b"campus-chief-demo-timetable-v1").hexdigest()),
            )
            timetable_id = int(cursor.lastrowid)
        else:
            timetable_id = int(active["id"])
        added_classes = 0
        for weekday, code, start, end, room in timetable:
            cursor = connection.execute(
                "INSERT INTO timetable_slots(timetable_id,weekday,course_code,start_time,end_time,room,slot_type) "
                "SELECT ?,?,?,?,?,?, 'lecture' WHERE NOT EXISTS (SELECT 1 FROM timetable_slots WHERE timetable_id=? AND weekday=? AND course_code=? AND start_time=? AND end_time=? AND room=?)",
                (timetable_id, weekday, code, start, end, room, timetable_id, weekday, code, start, end, room),
            )
            added_classes += cursor.rowcount
        connection.executemany(
            "INSERT OR REPLACE INTO pasted_emails(message_id,subject,sender,body,received_at) VALUES(?,?,?,?,?)",
            [(item["message_id"], item["subject"], item["sender"], item["body"], item["received_at"]) for item in seed_emails],
        )
        connection.commit()
        return {"calendar_events": 1, "timetable_rows_inserted": added_classes, "seed_emails": len(seed_emails)}
    finally:
        connection.close()
