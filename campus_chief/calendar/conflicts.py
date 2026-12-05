"""Deterministic duplicate and conflict classification for calendar uploads."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from campus_chief.api.rejections import UploadRejected
from campus_chief.calendar.repository import commit_drafts
from campus_chief.calendar.schemas import CalendarEventDraft
from campus_chief.config import settings
from db.db import get_connection

TITLE_MATCH_THRESHOLD = 0.85

_WEEKDAYS = re.compile(r"\b(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|rsday|urday)?\b", re.IGNORECASE)
_PARENTHETICAL = re.compile(r"\([^)]*\)")
_ISO_DATE = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b")
_NUMERIC_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")
_WORD_DATE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b",
    re.IGNORECASE,
)
_NON_ALNUM = re.compile(r"[^a-z0-9\s]")
_START_WORDS = {"begin", "begins", "start", "starts", "open", "opens", "opening"}
_END_WORDS = {"end", "ends", "close", "closes", "closing", "finish", "finishes"}


def normalize_match_title(title: str | None) -> str:
    """Normalize a title for deterministic event matching."""
    text = str(title or "").casefold()
    text = _PARENTHETICAL.sub(" ", text)
    text = _WEEKDAYS.sub(" ", text)
    text = _ISO_DATE.sub(" ", text)
    text = _NUMERIC_DATE.sub(" ", text)
    text = _WORD_DATE.sub(" ", text)
    text = _NON_ALNUM.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _state_conflict(left: str, right: str) -> bool:
    """Reject '... Begin' vs '... End' style matches even when text is similar."""
    left_tokens, right_tokens = set(left.split()), set(right.split())
    left_state = left_tokens & (_START_WORDS | _END_WORDS)
    right_state = right_tokens & (_START_WORDS | _END_WORDS)
    return bool(left_state) and bool(right_state) and not (left_state & right_state)


def titles_match(left: str | None, right: str | None) -> bool:
    """Return whether two event titles describe the same calendar event."""
    a, b = normalize_match_title(left), normalize_match_title(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if _state_conflict(a, b):
        return False
    if a in b or b in a:
        return True
    if SequenceMatcher(None, a, b).ratio() >= TITLE_MATCH_THRESHOLD:
        return True
    first, second = a.split(), b.split()
    return len(first) >= 4 and len(second) >= 4 and first[:4] == second[:4]


def display_title(title: str | None) -> str:
    """Return the meaningful part of a noisy extracted title."""
    parts = re.split(r"\s+[—–|]\s+|\s*\|\s*", str(title or ""))
    for part in parts:
        candidate = _WEEKDAYS.sub(" ", part)
        candidate = _ISO_DATE.sub(" ", candidate)
        candidate = _NUMERIC_DATE.sub(" ", candidate)
        candidate = _WORD_DATE.sub(" ", candidate)
        candidate = re.sub(r"\s+", " ", candidate).strip(" -—–|")
        if candidate:
            return candidate
    return str(title or "").strip()


def _range(event: dict) -> tuple[str, str]:
    return str(event["start_at"])[:10], str(event["end_at"])[:10]


def _draft_key(draft: CalendarEventDraft) -> tuple[str, str, str]:
    return normalize_match_title(draft.title), draft.start_date, draft.end_date


def dedupe_drafts(drafts: list[CalendarEventDraft]) -> list[CalendarEventDraft]:
    """Drop repeated rows produced by table + text extraction for the same event."""
    seen: set[tuple[str, str, str]] = set()
    unique: list[CalendarEventDraft] = []
    for draft in drafts:
        key = _draft_key(draft)
        if key in seen:
            continue
        seen.add(key)
        unique.append(draft)
    return unique


def load_committed_events(db_path: str | Path | None = None) -> list[dict]:
    """Load committed calendar events with the filename of their source upload."""
    connection = get_connection(db_path or settings.db_path)
    try:
        rows = connection.execute(
            "SELECT e.event_id,e.title,e.event_type,e.start_at,e.end_at,e.source_doc_id,d.filename "
            "FROM calendar_events e LEFT JOIN documents d ON d.doc_id=e.source_doc_id ORDER BY e.start_at"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _overlaps(new_start: str, new_end: str, old_start: str, old_end: str) -> bool:
    return new_start <= old_end and new_end >= old_start


def _holiday_like(event: dict) -> bool:
    return event.get("event_type") == "holiday" or bool(
        re.search(r"holiday|break|vacation|closed", str(event.get("title") or ""), re.IGNORECASE)
    )


def _is_break_like(title: str) -> bool:
    return bool(re.search(r"holiday|break|vacation|closed", title or "", re.IGNORECASE))


def _detail(draft: CalendarEventDraft, existing: dict) -> dict:
    old_start, old_end = _range(existing)
    return {
        "event": display_title(draft.title),
        "existing_date": old_start if old_start == old_end else f"{old_start} to {old_end}",
        "new_date": draft.start_date if draft.start_date == draft.end_date else f"{draft.start_date} to {draft.end_date}",
        "existing_source_file": existing.get("filename") or "unknown",
    }


def classify_draft(draft: CalendarEventDraft, existing: list[dict]) -> dict:
    """Classify one new candidate as NEW, DUPLICATE or CONFLICT."""
    matches = [event for event in existing if titles_match(draft.title, event.get("title"))]
    if matches:
        for event in matches:
            old_start, old_end = _range(event)
            if old_start == draft.start_date and old_end == draft.end_date:
                return {"status": "DUPLICATE", "existing": event, "detail": _detail(draft, event)}
        event = matches[0]
        return {"status": "CONFLICT", "existing": event, "detail": _detail(draft, event)}

    for event in existing:
        old_start, old_end = _range(event)
        if not _overlaps(draft.start_date, draft.end_date, old_start, old_end):
            continue
        if draft.event_type == "exam_window" and event.get("event_type") == "exam_window":
            if (old_start, old_end) != (draft.start_date, draft.end_date):
                return {"status": "CONFLICT", "existing": event, "detail": _detail(draft, event)}
        if _is_break_like(draft.title) and _holiday_like(event):
            if (old_start, old_end) != (draft.start_date, draft.end_date):
                return {"status": "CONFLICT", "existing": event, "detail": _detail(draft, event)}
    return {"status": "NEW", "existing": None, "detail": None}


def annotate_drafts(drafts: list[CalendarEventDraft], db_path: str | Path | None = None) -> tuple[list[CalendarEventDraft], list[dict]]:
    """Dedupe candidates and attach one status record per unique draft."""
    unique = dedupe_drafts(drafts)
    existing = load_committed_events(db_path)
    statuses = []
    for draft in unique:
        result = classify_draft(draft, existing)
        statuses.append({
            "event": draft.title,
            "start_date": draft.start_date,
            "end_date": draft.end_date,
            "status": result["status"],
            "detail": result["detail"],
        })
    return unique, statuses


def commit_guarded(doc_id: str, drafts: list[CalendarEventDraft], db_path: str | Path | None = None) -> dict:
    """Insert only NEW events; reject the whole commit on any conflict."""
    unique, statuses = annotate_drafts(drafts, db_path)
    conflicts = [status["detail"] for status in statuses if status["status"] == "CONFLICT"]
    if conflicts:
        raise UploadRejected(
            "calendar_conflict",
            f"{len(conflicts)} event(s) conflict with the already committed calendar. Remove or correct them before committing.",
            {"conflicts": conflicts},
        )
    new_drafts = [draft for draft, status in zip(unique, statuses) if status["status"] == "NEW"]
    if not new_drafts:
        raise UploadRejected(
            "calendar_duplicate",
            "Every candidate is already in the committed calendar; nothing new to add.",
            {"duplicates": len(unique)},
        )
    result = commit_drafts(doc_id, new_drafts, db_path=db_path)
    return {
        "inserted": result["inserted"],
        "skipped_duplicates": len(unique) - len(new_drafts),
        "skipped_invalid": result["skipped"],
        "conflicts": 0,
    }
