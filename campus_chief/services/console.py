"""Read and demo-seed services used by the developer console."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path

from campus_chief.config import settings
from campus_chief.timeutil import day_bounds, iso_timestamp, normalize_datetime, now_ist
from db.db import init_connection

VALID_DEADLINE_STATUSES = ("pending", "in_progress", "submitted", "missed", "dismissed")
VALID_SUBMISSION_CHANNELS = ("offline_physical", "portal_auth_walled", "online_public", "web_form")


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


def create_manual_deadline(
    title: str,
    due_at: str | None = None,
    *,
    course_code: str | None = None,
    summary: str | None = None,
    submission_channel: str = "online_public",
    db_path: str | Path | None = None,
) -> dict:
    """Create a manual deadline record with validation and idempotent deduplication."""
    cleaned_title = " ".join((title or "").split())
    if not cleaned_title:
        raise ValueError("title must not be empty")
    if submission_channel not in VALID_SUBMISSION_CHANNELS:
        raise ValueError(f"submission_channel must be one of {', '.join(VALID_SUBMISSION_CHANNELS)}")

    normalized_due: str | None = None
    status = "needs_date"
    if due_at is not None and str(due_at).strip():
        parsed = datetime.fromisoformat(str(due_at).strip())
        normalized_due = iso_timestamp(normalize_datetime(parsed))
        status = "pending"

    cleaned_course = (course_code or "").strip().upper() or None
    cleaned_summary = (summary or "").strip() or None
    dedupe_raw = f"manual|{' '.join(cleaned_title.casefold().split())}|{(normalized_due or 'needs-date')[:10]}"
    dedupe_key = hashlib.sha1(dedupe_raw.encode("utf-8")).hexdigest()

    connection = init_connection(db_path or settings.db_path)
    try:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO deadlines(course_code,title,due_at,source_type,submission_channel,details_accessible,summary,dedupe_key,status) "
            "VALUES(?,?,?,?,?,1,?,?,?)",
            (cleaned_course, cleaned_title, normalized_due, "manual", submission_channel, cleaned_summary, dedupe_key, status),
        )
        row = connection.execute("SELECT * FROM deadlines WHERE dedupe_key=?", (dedupe_key,)).fetchone()
        connection.commit()
        result = dict(row)
        result["inserted"] = bool(cursor.rowcount)
        return result
    finally:
        connection.close()


def update_deadline_status(
    deadline_id: int,
    status: str,
    db_path: str | Path | None = None,
) -> dict:
    """Transition a deadline to a validated lifecycle status."""
    if status not in VALID_DEADLINE_STATUSES:
        raise ValueError(f"status must be one of {', '.join(VALID_DEADLINE_STATUSES)}")
    connection = init_connection(db_path or settings.db_path)
    try:
        existing = connection.execute("SELECT * FROM deadlines WHERE deadline_id=?", (deadline_id,)).fetchone()
        if existing is None:
            raise KeyError(f"Unknown deadline id: {deadline_id}")
        if status in {"pending", "in_progress"} and not existing["due_at"]:
            raise ValueError("Cannot mark a needs_date deadline active before setting due_at")
        connection.execute("UPDATE deadlines SET status=? WHERE deadline_id=?", (status, deadline_id))
        updated = connection.execute("SELECT * FROM deadlines WHERE deadline_id=?", (deadline_id,)).fetchone()
        connection.commit()
        return dict(updated)
    finally:
        connection.close()


def get_deadline_summary(
    reference_iso: str | None = None,
    db_path: str | Path | None = None,
) -> dict:
    """Return deadline status counts, overdue items, and upcoming deadlines."""
    ref = normalize_datetime(datetime.fromisoformat(reference_iso)) if reference_iso else now_ist()
    week_ahead = ref + timedelta(days=7)
    connection = init_connection(db_path or settings.db_path)
    try:
        rows = [dict(r) for r in connection.execute("SELECT * FROM deadlines ORDER BY COALESCE(due_at, '9999-12-31'), deadline_id")]
    finally:
        connection.close()

    counts = {name: 0 for name in (*VALID_DEADLINE_STATUSES, "needs_date")}
    overdue: list[dict] = []
    due_soon: list[dict] = []

    for row in rows:
        st_name = row.get("status") or "pending"
        counts[st_name] = counts.get(st_name, 0) + 1
        due_raw = row.get("due_at")
        if st_name in {"pending", "in_progress"} and due_raw:
            try:
                due_dt = normalize_datetime(datetime.fromisoformat(due_raw))
            except ValueError:
                continue
            if due_dt < ref:
                overdue.append(row)
            elif due_dt <= week_ahead:
                due_soon.append(row)

    return {
        "total": len(rows),
        "counts": counts,
        "overdue_count": len(overdue),
        "due_soon_count": len(due_soon),
        "overdue": overdue,
        "due_soon": due_soon,
    }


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
