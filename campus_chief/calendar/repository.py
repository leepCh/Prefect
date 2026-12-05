"""SQLite persistence for validated calendar events."""

from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path
from campus_chief.config import settings
from campus_chief.timeutil import IST, iso_timestamp
from db.db import get_connection
from .schemas import CalendarEventDraft
from .validation import normalize_title, validate_event_candidate


def _timestamps(draft: CalendarEventDraft) -> tuple[str, str]:
    """Convert normalized date/time parts to local calendar timestamps."""
    start_day, end_day = date.fromisoformat(draft.start_date), date.fromisoformat(draft.end_date)
    start = datetime.combine(start_day, time.fromisoformat(draft.start_time) if draft.start_time else time.min, tzinfo=IST)
    end = datetime.combine(end_day, time.fromisoformat(draft.end_time) if draft.end_time else time(23, 59, 59), tzinfo=IST)
    return iso_timestamp(start), iso_timestamp(end)


def commit_drafts(doc_id: str, drafts: list[CalendarEventDraft], db_path: str | Path | None = None) -> dict[str, int]:
    """Insert drafts idempotently and return inserted/skipped counts."""
    connection = get_connection(db_path or settings.db_path)
    inserted = 0
    try:
        for draft in drafts:
            valid, _reason = validate_event_candidate(draft.model_dump())
            if not valid:
                continue
            draft = draft.model_copy(update={"title": normalize_title(draft.title)})
            start_at, end_at = _timestamps(draft)
            if end_at < start_at:
                continue
            attrs = {
                "override_day_of_week": draft.override_day_of_week,
                "all_day": draft.all_day,
                "original_label": draft.original_label,
                "source_page": draft.source_page,
                "confidence": draft.confidence,
                "evidence": draft.evidence,
                "notes": draft.notes,
            }
            attrs = {key: value for key, value in attrs.items() if value is not None}
            cursor = connection.execute(
                "INSERT OR IGNORE INTO calendar_events(source_doc_id,title,event_type,start_at,end_at,attributes_json) VALUES(?,?,?,?,?,?)",
                (doc_id, draft.title, draft.event_type, start_at, end_at, json.dumps(attrs, ensure_ascii=False)),
            )
            inserted += cursor.rowcount
            if cursor.rowcount:
                from campus_chief.knowledge.store import index_calendar_event
                start_date = date.fromisoformat(draft.start_date)
                end_date = date.fromisoformat(draft.end_date)
                start_day = f"{start_date.day} {start_date:%b %Y}"
                end_day = f"{end_date.day} {end_date:%b %Y}"
                date_phrase = start_day if draft.start_date == draft.end_date else f"{start_day} to {end_day}"
                index_calendar_event(cursor.lastrowid, doc_id, draft.event_type, f"{draft.title} from {date_phrase} ({draft.event_type})")
        connection.commit()
        return {"inserted": inserted, "skipped": len(drafts) - inserted}
    finally:
        connection.close()


def list_events(start: str, end: str, db_path: str | Path | None = None) -> list[dict]:
    """List events overlapping an inclusive timestamp range."""
    connection = get_connection(db_path or settings.db_path)
    try:
        rows = connection.execute(
            "SELECT * FROM calendar_events WHERE start_at <= ? AND end_at >= ? ORDER BY start_at",
            (end, start),
        )
        return [dict(row) for row in rows]
    finally:
        connection.close()
