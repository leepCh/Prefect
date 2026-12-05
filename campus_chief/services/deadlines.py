"""Deadline capture and action proposal services."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from pathlib import Path
import dateparser
from dateparser.search import search_dates
from campus_chief.config import settings
from campus_chief.timeutil import IST, normalize_datetime, iso_timestamp
from db.db import init_connection


def _dedupe_key(source: str, title: str, due_at: str | None) -> str:
    """Build stable SHA-1 identity for a deadline."""
    normalized = " ".join(title.casefold().split())
    return hashlib.sha1(f"{source}|{normalized}|{(due_at or 'needs-date')[:10]}".encode()).hexdigest()


def propose_deadline_action(deadline_obj: dict, proposed_action: dict | None, db_path: str | Path | None = None) -> dict:
    """Create an idempotent deadline and optionally an approval card."""
    path = db_path or settings.db_path
    due_at = deadline_obj.get("due_at")
    status = deadline_obj.get("status") or "pending"
    key = deadline_obj.get("dedupe_key") or _dedupe_key(deadline_obj.get("source", "manual"), deadline_obj["title"], due_at)
    connection = init_connection(path)
    try:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO deadlines(course_code,title,due_at,source_type,submission_channel,details_accessible,summary,dedupe_key,gmail_message_id,status) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (deadline_obj.get("course_code"), deadline_obj["title"], due_at,
             deadline_obj.get("source_type", "manual"), deadline_obj.get("submission_channel", "online_public"),
             int(deadline_obj.get("details_accessible", True)), deadline_obj.get("summary"), key,
             deadline_obj.get("gmail_message_id"), status),
        )
        row = connection.execute("SELECT deadline_id,status FROM deadlines WHERE dedupe_key=?", (key,)).fetchone()
        deadline_id = row["deadline_id"] if row else None
        if proposed_action is None:
            connection.commit()
            return {"deadline_id": deadline_id, "action_id": None, "status": row["status"] if row else status, "inserted": bool(cursor.rowcount), "action_inserted": False}
        action_type = proposed_action.get("type", "add_calendar_event")
        identity_payload = {name: value for name, value in proposed_action.items() if name != "reasoning"}
        action_key = hashlib.sha1((key + "|" + json.dumps(identity_payload, sort_keys=True)).encode()).hexdigest()
        db_action_type = {"add_calendar_event":"sync_calendar_event", "draft_email":"create_email_draft", "populate_form":"populate_web_form"}.get(action_type, action_type)
        action_cursor = connection.execute(
            "INSERT OR IGNORE INTO approval_queue(deadline_id,action_type,payload_json,reasoning,status,dedupe_key) VALUES(?,?,?,?,?,?)",
            (deadline_id, db_action_type, json.dumps(proposed_action, ensure_ascii=False), proposed_action.get("reasoning", "Proposed action requires your approval."), "awaiting_approval", action_key),
        )
        action = connection.execute("SELECT action_id,status FROM approval_queue WHERE dedupe_key=?", (action_key,)).fetchone()
        connection.commit()
        return {"deadline_id": deadline_id, "action_id": action["action_id"], "status": action["status"], "inserted": bool(cursor.rowcount), "action_inserted": bool(action_cursor.rowcount)}
    finally:
        connection.close()


_UNRESOLVED_DATE = re.compile(
    r"\b(?:sometime|soon|later|someday|asap|tbd|to\s+be\s+(?:decided|announced)|no\s+date|whenever|not\s+sure)\b",
    re.IGNORECASE,
)


def log_verbal_deadline(raw_note: str, reference_iso: str, db_path: str | Path | None = None) -> dict:
    """Parse a verbal deadline, match a timetable course, and queue approval."""
    reference = datetime.fromisoformat(reference_iso)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=IST)
    reference = normalize_datetime(reference)
    date_settings = {
        "RELATIVE_BASE": reference,
        "PREFER_DATES_FROM": "future",
        "TIMEZONE": "Asia/Kolkata",
        "RETURN_AS_TIMEZONE_AWARE": True,
    }
    unresolved = bool(_UNRESOLVED_DATE.search(raw_note))
    parsed = None if unresolved else dateparser.parse(raw_note, settings=date_settings)
    if parsed is None and not unresolved:
        matches = search_dates(raw_note, settings=date_settings)
        parsed = matches[0][1] if matches else None
    course_code = None
    connection = init_connection(db_path or settings.db_path)
    try:
        codes: set[str] = set()
        columns = {row[1] for row in connection.execute("PRAGMA table_info(timetable)").fetchall()}
        if "course_code" in columns:
            codes.update(row[0] for row in connection.execute("SELECT DISTINCT course_code FROM timetable") if row[0])
        elif connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='timetable_slots'").fetchone():
            codes.update(row[0] for row in connection.execute("SELECT DISTINCT course_code FROM timetable_slots") if row[0])
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='timetable_legacy'").fetchone():
            codes.update(row[0] for row in connection.execute("SELECT DISTINCT course_code FROM timetable_legacy") if row[0])
    finally:
        connection.close()
    for code in sorted(codes, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(code)}(?!\w)", raw_note, re.IGNORECASE):
            course_code = code
            break
    title = raw_note.strip()
    if parsed is None:
        deadline = {
            "title": title,
            "due_at": None,
            "course_code": course_code,
            "status": "needs_date",
            "source": "verbal",
            "source_type": "verbal_note",
            "submission_channel": "online_public",
        }
        return {"deadline": deadline, **propose_deadline_action(deadline, None, db_path)}
    due_at = iso_timestamp(parsed if parsed.tzinfo else parsed.replace(tzinfo=IST))
    deadline = {"title": title, "due_at": due_at, "course_code": course_code, "status": "pending", "source": "verbal", "source_type": "verbal_note", "submission_channel": "online_public"}
    action = {"type": "add_calendar_event", "title": title, "start_at": due_at, "end_at": due_at, "reasoning": "Captured from a verbal note; confirm before adding to your calendar."}
    return {"deadline": deadline, **propose_deadline_action(deadline, action, db_path)}
