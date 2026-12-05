"""Schedule and deadline read services."""

from __future__ import annotations

from datetime import date, timedelta
import json
import re
from pathlib import Path

from campus_chief.config import settings
from campus_chief.timeutil import day_bounds
from db.db import get_connection

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_NO_CLASS = re.compile(r"reading\s*day|no\s+class|holiday|break|vacation|closed|day\s*off", re.IGNORECASE)


def _table_exists(connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _legacy_classes(connection, weekday: str) -> list[dict]:
    if not _table_exists(connection, "timetable_legacy"):
        return []
    return [dict(row) for row in connection.execute(
        "SELECT course_code,start_time,end_time,room FROM timetable_legacy WHERE weekday=? ORDER BY start_time",
        (weekday,),
    )]


def _active_timetable(connection):
    if not _table_exists(connection, "timetable"):
        return None
    return connection.execute(
        "SELECT * FROM timetable WHERE status='active' ORDER BY id DESC LIMIT 1"
    ).fetchone()


def _active_classes(connection, timetable, day: date, weekday_name: str) -> list[dict]:
    if timetable["effective_start"] and day.isoformat() < timetable["effective_start"]:
        return []
    if timetable["effective_end"] and day.isoformat() > timetable["effective_end"]:
        return []
    weekday = WEEKDAYS.index(weekday_name) if weekday_name in WEEKDAYS else day.weekday()
    rows = connection.execute(
        "SELECT course_code,course_name,start_time,end_time,slot_type,room,instructor "
        "FROM timetable_slots WHERE timetable_id=? AND weekday=? ORDER BY start_time",
        (timetable["id"], weekday),
    ).fetchall()
    return [dict(row) for row in rows]


def _event_attributes(event: dict) -> dict:
    value = event.get("attributes_json")
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def _short_reason(title: str) -> str:
    lowered = title.casefold()
    for phrase, label in (("reading day", "Reading Day"), ("winter break", "Winter Break"),
                          ("spring break", "Spring Break"), ("holiday", "Holiday")):
        if phrase in lowered:
            return label
    cleaned = re.sub(r"^(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)+", "", title, flags=re.IGNORECASE)
    return cleaned.strip() or title


def _no_class_reason(events: list[dict]) -> str | None:
    for event in events:
        attributes = _event_attributes(event)
        text = " ".join(str(part or "") for part in (
            event.get("title"), event.get("event_type"), attributes.get("evidence"), attributes.get("original_label"),
        ))
        if event.get("event_type") == "holiday" or _NO_CLASS.search(text):
            return _short_reason(str(event.get("title") or "Campus holiday"))
    return None


def _dedupe_classes(classes: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    unique: list[dict] = []
    for item in classes:
        key = (item.get("course_code"), item.get("start_time"), item.get("end_time"), item.get("room"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def get_schedule_and_deadlines(start_date: str, end_date: str, db_path: str | Path | None = None) -> dict:
    """Return daily classes using the active timetable plus overlapping events and deadlines."""
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    connection = get_connection(db_path or settings.db_path)
    try:
        timetable = _active_timetable(connection)
        days = []
        current = start
        while current <= end:
            day_start, day_end = day_bounds(current)
            rows = connection.execute(
                "SELECT title,attributes_json FROM calendar_events WHERE event_type='timetable_override' AND start_at <= ? AND end_at >= ? ORDER BY event_id",
                (day_end, day_start),
            ).fetchall()
            effective_weekday = current.strftime("%A")
            banner = None
            if rows:
                attributes = json.loads(rows[0]["attributes_json"])
                effective_weekday = attributes.get("override_day_of_week") or effective_weekday
                banner = f"Today follows {effective_weekday}'s timetable"
            if timetable is not None:
                classes = _active_classes(connection, timetable, current, effective_weekday)
            else:
                classes = _legacy_classes(connection, effective_weekday)
            events = [dict(row) for row in connection.execute(
                "SELECT event_id,title,event_type,start_at,end_at,attributes_json FROM calendar_events WHERE start_at <= ? AND end_at >= ? ORDER BY start_at",
                (day_end, day_start),
            )]
            no_classes_reason = _no_class_reason(events)
            if no_classes_reason:
                classes = []
            days.append({
                "date": current.isoformat(),
                "effective_weekday": effective_weekday,
                "banner": banner,
                "classes": _dedupe_classes(classes),
                "events": events,
                "no_classes_reason": no_classes_reason,
                "has_exam": any(event.get("event_type") == "exam_window" for event in events),
            })
            current += timedelta(days=1)
        deadlines = [dict(row) for row in connection.execute(
            "SELECT * FROM deadlines WHERE due_at >= ? AND due_at <= ? AND status='pending' ORDER BY due_at",
            (day_bounds(start)[0], day_bounds(end)[1]),
        )]
        return {"days": days, "deadlines": deadlines}
    finally:
        connection.close()
