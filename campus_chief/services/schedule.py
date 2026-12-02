"""Schedule and deadline read services."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
from campus_chief.config import settings
from campus_chief.timeutil import day_bounds
from db.db import get_connection


def get_schedule_and_deadlines(start_date: str, end_date: str, db_path: str | Path | None = None) -> dict:
    """Return daily classes using timetable overrides plus overlapping events and deadlines."""
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    connection = get_connection(db_path or settings.db_path)
    try:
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
            classes = [dict(row) for row in connection.execute(
                "SELECT course_code,start_time,end_time,room FROM timetable WHERE weekday=? ORDER BY start_time",
                (effective_weekday,),
            )]
            events = [dict(row) for row in connection.execute(
                "SELECT event_id,title,event_type,start_at,end_at,attributes_json FROM calendar_events WHERE start_at <= ? AND end_at >= ? ORDER BY start_at",
                (day_end, day_start),
            )]
            days.append({"date": current.isoformat(), "effective_weekday": effective_weekday, "banner": banner, "classes": classes, "events": events})
            current += timedelta(days=1)
        deadlines = [dict(row) for row in connection.execute(
            "SELECT * FROM deadlines WHERE due_at >= ? AND due_at <= ? AND status='pending' ORDER BY due_at",
            (day_bounds(start)[0], day_bounds(end)[1]),
        )]
        return {"days": days, "deadlines": deadlines}
    finally:
        connection.close()
