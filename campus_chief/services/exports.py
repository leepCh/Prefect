"""ICS calendar export and weekly schedule digest services."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import hashlib
from pathlib import Path

from campus_chief.config import settings
from campus_chief.services.console import get_deadline_summary
from campus_chief.services.schedule import get_schedule_and_deadlines
from campus_chief.timeutil import IST, now_ist


def utc_ics(value: str) -> datetime:
    """Parse an aware ISO timestamp and convert it to UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Action timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def escape_ics(value: str) -> str:
    """Escape text values per the iCalendar text grammar."""
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_vevent(
    uid: str,
    start: datetime,
    end: datetime,
    summary: str,
    *,
    description: str = "",
    location: str = "",
    alarm_minutes: int | None = 30,
    dtstamp: str | None = None,
) -> list[str]:
    """Build lines for a single iCalendar VEVENT block."""
    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    if end_utc <= start_utc:
        end_utc = start_utc + timedelta(hours=1)
    stamp = dtstamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{escape_ics(summary)}",
    ]
    if location:
        lines.append(f"LOCATION:{escape_ics(location)}")
    if description:
        lines.append(f"DESCRIPTION:{escape_ics(description)}")
    if alarm_minutes is not None and alarm_minutes > 0:
        lines.extend([
            "BEGIN:VALARM",
            f"TRIGGER:-PT{alarm_minutes}M",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escape_ics(summary)}",
            "END:VALARM",
        ])
    lines.append("END:VEVENT")
    return lines


def wrap_vcalendar(events: list[list[str]]) -> str:
    """Wrap one or more VEVENT line lists in a VCALENDAR payload."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Campus Chief of Staff//EN",
        "CALSCALE:GREGORIAN",
    ]
    for event_lines in events:
        lines.extend(event_lines)
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _parse_hhmm(value: str) -> time | None:
    """Parse HH:MM or HH:MM:SS into a time object, returning None on invalid input."""
    text = (value or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return None


def _stable_uid(seed: str) -> str:
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]
    return f"campus-chief-{digest}@localhost"


def build_schedule_ics(
    start_date: str,
    end_date: str,
    *,
    include_classes: bool = True,
    include_events: bool = True,
    include_deadlines: bool = True,
    db_path: str | Path | None = None,
) -> dict:
    """Generate a multi-event ICS file for classes, calendar events, and deadlines."""
    schedule = get_schedule_and_deadlines(start_date, end_date, db_path=db_path)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    events: list[list[str]] = []
    seen_event_ids: set[tuple] = set()

    for day_entry in schedule.get("days", []):
        day_obj = date.fromisoformat(day_entry["date"])
        if include_classes:
            for item in day_entry.get("classes", []):
                t_start = _parse_hhmm(str(item.get("start_time") or ""))
                t_end = _parse_hhmm(str(item.get("end_time") or ""))
                if not t_start or not t_end:
                    continue
                start_dt = datetime.combine(day_obj, t_start, tzinfo=IST)
                end_dt = datetime.combine(day_obj, t_end, tzinfo=IST)
                code = str(item.get("course_code") or "Class").strip()
                name = str(item.get("course_name") or "").strip()
                slot_type = str(item.get("slot_type") or "").strip()
                summary = f"{code}: {name}" if name else code
                if slot_type and slot_type != "other":
                    summary = f"{summary} ({slot_type})"
                room = str(item.get("room") or "").strip()
                instructor = str(item.get("instructor") or "").strip()
                desc = f"Instructor: {instructor}" if instructor else ""
                uid = _stable_uid(f"class|{day_entry['date']}|{code}|{item.get('start_time')}|{room}")
                events.append(
                    build_vevent(
                        uid,
                        start_dt,
                        end_dt,
                        summary,
                        description=desc,
                        location=room,
                        alarm_minutes=15,
                        dtstamp=stamp,
                    )
                )

        if include_events:
            for ev in day_entry.get("events", []):
                ev_key = (ev.get("event_id"), ev.get("title"), ev.get("start_at"), ev.get("end_at"))
                if ev_key in seen_event_ids:
                    continue
                seen_event_ids.add(ev_key)
                try:
                    ev_start = utc_ics(str(ev["start_at"]))
                    ev_end = utc_ics(str(ev.get("end_at") or ev["start_at"]))
                except (KeyError, ValueError):
                    continue
                ev_type = str(ev.get("event_type") or "event").replace("_", " ")
                uid = _stable_uid(f"event|{ev.get('event_id')}|{ev.get('title')}|{ev.get('start_at')}")
                events.append(
                    build_vevent(
                        uid,
                        ev_start,
                        ev_end,
                        str(ev.get("title") or "Calendar Event"),
                        description=f"Type: {ev_type}",
                        alarm_minutes=60,
                        dtstamp=stamp,
                    )
                )

    if include_deadlines:
        for dl in schedule.get("deadlines", []):
            if dl.get("status") in {"dismissed", "submitted", "needs_date"}:
                continue
            due_raw = dl.get("due_at")
            if not due_raw:
                continue
            try:
                due_dt = utc_ics(str(due_raw))
            except ValueError:
                continue
            course = str(dl.get("course_code") or "").strip()
            title = str(dl.get("title") or "Deadline").strip()
            summary = f"[{course}] {title}" if course else title
            summary_text = str(dl.get("summary") or "").strip()
            uid = _stable_uid(f"deadline|{dl.get('deadline_id')}|{title}|{due_raw}")
            events.append(
                build_vevent(
                    uid,
                    due_dt - timedelta(minutes=30),
                    due_dt,
                    f"DUE: {summary}",
                    description=summary_text,
                    alarm_minutes=60,
                    dtstamp=stamp,
                )
            )

    content = wrap_vcalendar(events)
    filename = f"schedule_{start_date}_{end_date}.ics"
    target = settings.data_dir / "exports" / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content.encode("utf-8"))
    return {
        "filename": filename,
        "path": str(target),
        "event_count": len(events),
        "download_url": f"/exports/{filename}",
    }


def get_weekly_digest(
    start_date: str | None = None,
    days: int = 7,
    db_path: str | Path | None = None,
) -> dict:
    """Summarize classes, calendar events, and deadlines across a multi-day window."""
    if days < 1 or days > 31:
        raise ValueError("days must be between 1 and 31")
    start_day = date.fromisoformat(start_date) if start_date else now_ist().date()
    end_day = start_day + timedelta(days=days - 1)
    schedule = get_schedule_and_deadlines(start_day.isoformat(), end_day.isoformat(), db_path=db_path)
    deadline_summary = get_deadline_summary(db_path=db_path)

    total_classes = 0
    holiday_days = 0
    exam_days = 0
    override_days = 0
    unique_events: dict[tuple, dict] = {}

    for entry in schedule.get("days", []):
        total_classes += len(entry.get("classes", []))
        if entry.get("no_classes_reason"):
            holiday_days += 1
        if entry.get("has_exam"):
            exam_days += 1
        if entry.get("banner"):
            override_days += 1
        for ev in entry.get("events", []):
            key = (ev.get("event_id"), ev.get("title"), ev.get("start_at"))
            unique_events[key] = ev

    active_deadlines = [
        dl for dl in schedule.get("deadlines", [])
        if dl.get("status") not in {"dismissed", "submitted"}
    ]

    return {
        "start_date": start_day.isoformat(),
        "end_date": end_day.isoformat(),
        "days": days,
        "total_classes": total_classes,
        "holiday_days": holiday_days,
        "exam_days": exam_days,
        "override_days": override_days,
        "calendar_events": list(unique_events.values()),
        "deadlines_in_window": active_deadlines,
        "deadline_counts": deadline_summary["counts"],
        "overdue_count": deadline_summary["overdue_count"],
        "overdue_deadlines": deadline_summary["overdue"],
    }
