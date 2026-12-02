"""Execution of human-approved local actions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import quote

from campus_chief.config import settings
from db.db import init_connection


def _utc_ics(value: str) -> datetime:
    """Parse an aware ISO timestamp and convert it to UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Action timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def _escape_ics(value: str) -> str:
    """Escape text values per the iCalendar text grammar."""
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _write_ics(payload: dict) -> str:
    """Write a single-event VCALENDAR with a 30-minute alarm."""
    start = _utc_ics(payload["start_at"])
    end = _utc_ics(payload.get("end_at") or payload["start_at"])
    if end <= start:
        end = start + timedelta(hours=1)
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    uid = f"campus-chief-{now}-{abs(hash(payload.get('title', 'event')))}@localhost"
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Campus Chief of Staff//EN", "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}", f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end.strftime('%Y%m%dT%H%M%SZ')}", f"SUMMARY:{_escape_ics(payload['title'])}",
        "BEGIN:VALARM", "TRIGGER:-PT30M", "ACTION:DISPLAY", f"DESCRIPTION:{_escape_ics(payload['title'])}",
        "END:VALARM", "END:VEVENT", "END:VCALENDAR",
    ]
    path = settings.data_dir / "exports" / f"action_{now}_{abs(hash(uid))}.ics"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    return str(path)


def execute_approved_action(action_id: int, db_path: str | Path | None = None) -> dict:
    """Execute only approved actions, recording executed or failed results."""
    connection = init_connection(db_path or settings.db_path)
    try:
        row = connection.execute("SELECT * FROM approval_queue WHERE action_id=?", (action_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown action id: {action_id}")
        if row["status"] != "approved":
            raise PermissionError("Action must be approved through the REST API before execution")
        payload = json.loads(row["payload_json"])
        try:
            kind = row["action_type"]
            if kind == "sync_calendar_event":
                result = {"path": _write_ics(payload)}
            elif kind == "create_email_draft":
                subject = payload.get("subject", "")
                body = payload.get("body", "")
                result = {"subject": subject, "body": body, "mailto": f"mailto:{quote(payload.get('to', ''))}?subject={quote(subject)}&body={quote(body)}"}
            elif kind == "populate_web_form":
                from campus_chief.services.forms import execute_form_action
                result = execute_form_action(payload)
            else:
                raise ValueError(f"Unsupported action type: {kind}")
            status = "executed"
        except Exception as exc:
            result, status = {"error": str(exc)}, "failed"
        connection.execute("UPDATE approval_queue SET status=?,payload_json=?,resolved_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE action_id=?", (status, json.dumps({**payload, "result": result}, ensure_ascii=False), action_id))
        connection.commit()
        return {"action_id": action_id, "status": status, "result": result}
    finally:
        connection.close()
