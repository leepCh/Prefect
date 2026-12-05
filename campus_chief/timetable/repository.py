"""SQLite persistence for the one-active-timetable feature."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from campus_chief.api.rejections import UploadRejected
from campus_chief.config import settings
from campus_chief.timetable.parsing import WEEKDAYS, holiday_slot_warnings, validate_slots
from db.db import get_connection, init_connection

_SLOT_FIELDS = (
    "weekday", "start_time", "end_time", "course_code", "course_name", "slot_type",
    "room", "instructor", "notes", "page", "source_text",
)


def _timetable_row(row: sqlite3.Row, filename: str | None = None) -> dict:
    record = dict(row)
    record["filename"] = filename
    return record


def get_active_timetable(db_path: str | Path | None = None) -> dict | None:
    """Return the single active timetable with its source filename."""
    try:
        connection = get_connection(db_path or settings.db_path)
    except sqlite3.OperationalError:
        return None
    try:
        row = connection.execute(
            "SELECT t.*, d.filename FROM timetable t LEFT JOIN documents d ON d.doc_id=t.source_doc_id "
            "WHERE t.status='active' ORDER BY t.id DESC LIMIT 1"
        ).fetchone()
        return _timetable_row(row, row["filename"]) if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        connection.close()


def get_timetable(timetable_id: int, db_path: str | Path | None = None) -> dict | None:
    """Return one timetable by id."""
    connection = get_connection(db_path or settings.db_path)
    try:
        row = connection.execute(
            "SELECT t.*, d.filename FROM timetable t LEFT JOIN documents d ON d.doc_id=t.source_doc_id "
            "WHERE t.id=?", (timetable_id,)
        ).fetchone()
        return _timetable_row(row, row["filename"]) if row else None
    finally:
        connection.close()


def list_slots(timetable_id: int, db_path: str | Path | None = None) -> list[dict]:
    """Return slots ordered for the weekly grid."""
    connection = get_connection(db_path or settings.db_path)
    try:
        rows = connection.execute(
            "SELECT * FROM timetable_slots WHERE timetable_id=? ORDER BY weekday, start_time, id",
            (timetable_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _insert_slots(connection: sqlite3.Connection, timetable_id: int, slots: list[dict]) -> None:
    connection.executemany(
        "INSERT INTO timetable_slots(timetable_id,weekday,start_time,end_time,course_code,course_name,"
        "slot_type,room,instructor,notes,page,source_text) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                timetable_id, int(slot["weekday"]), slot["start_time"], slot["end_time"],
                slot.get("course_code") or "", slot.get("course_name"), slot.get("slot_type") or "other",
                slot.get("room"), slot.get("instructor"), slot.get("notes"), slot.get("page"),
                slot.get("source_text"),
            )
            for slot in slots
        ],
    )


def _slot_dicts(slots: list[Any]) -> list[dict]:
    return [slot.model_dump() if hasattr(slot, "model_dump") else dict(slot) for slot in slots]


def save_draft(
    doc_id: str,
    source_filename: str,
    file_sha256: str,
    slots: list[Any],
    effective_start: str | None = None,
    effective_end: str | None = None,
    term_label: str | None = None,
    db_path: str | Path | None = None,
) -> int:
    """Replace any previous draft for these bytes and persist the parsed slots."""
    connection = init_connection(db_path or settings.db_path)
    try:
        connection.execute(
            "DELETE FROM timetable WHERE status='draft' AND (source_doc_id=? OR file_sha256=?)",
            (doc_id, file_sha256),
        )
        name = Path(source_filename).stem or "Uploaded timetable"
        cursor = connection.execute(
            "INSERT INTO timetable(name,term_label,effective_start,effective_end,source_doc_id,file_sha256,status) "
            "VALUES(?,?,?,?,?,?, 'draft')",
            (name, term_label, effective_start, effective_end, doc_id, file_sha256),
        )
        timetable_id = int(cursor.lastrowid)
        _insert_slots(connection, timetable_id, _slot_dicts(slots))
        connection.commit()
        return timetable_id
    finally:
        connection.close()


def _active_rejection(connection: sqlite3.Connection, timetable_id: int, digest: str) -> UploadRejected | None:
    active = connection.execute(
        "SELECT t.*, d.filename FROM timetable t LEFT JOIN documents d ON d.doc_id=t.source_doc_id "
        "WHERE t.status='active' AND t.id!=? LIMIT 1",
        (timetable_id,),
    ).fetchone()
    if not active:
        return None
    filename = active["filename"] or active["name"]
    if active["file_sha256"] == digest:
        return UploadRejected(
            "duplicate_file",
            f"This exact timetable file was already committed ({filename}, uploaded {active['created_at']}).",
            {"filename": filename, "uploaded_at": active["created_at"]},
        )
    return UploadRejected(
        "timetable_exists",
        f"A timetable is already active ({filename}, uploaded {active['created_at']}). "
        "Delete it first if you want to upload a different one.",
        {"filename": filename, "uploaded_at": active["created_at"], "timetable_id": active["id"]},
    )


def commit_timetable(
    timetable_id: int,
    slots: list[Any],
    *,
    name: str | None = None,
    term_label: str | None = None,
    effective_start: str | None = None,
    effective_end: str | None = None,
    db_path: str | Path | None = None,
) -> dict:
    """Atomically promote a reviewed draft to the single active timetable."""
    connection = get_connection(db_path or settings.db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM timetable WHERE id=?", (timetable_id,)).fetchone()
        if row is None:
            connection.rollback()
            raise KeyError(f"Unknown timetable id: {timetable_id}")
        rejected = _active_rejection(connection, timetable_id, row["file_sha256"])
        if rejected:
            connection.rollback()
            raise rejected
        cleaned = _slot_dicts(slots)
        warnings = validate_slots(cleaned)
        if effective_start and effective_end:
            holiday_rows = connection.execute(
                "SELECT title,event_type,start_at,end_at FROM calendar_events "
                "WHERE start_at <= ? AND end_at >= ? ORDER BY start_at",
                (f"{effective_end}T23:59:59+05:30", f"{effective_start}T00:00:00+05:30"),
            ).fetchall()
            warnings.extend(holiday_slot_warnings(
                effective_start, effective_end, cleaned, [dict(row) for row in holiday_rows],
            ))
        connection.execute("DELETE FROM timetable_slots WHERE timetable_id=?", (timetable_id,))
        _insert_slots(connection, timetable_id, cleaned)
        connection.execute(
            "UPDATE timetable SET name=COALESCE(?,name), term_label=COALESCE(?,term_label), "
            "effective_start=?, effective_end=?, status='active' WHERE id=?",
            (name, term_label, effective_start, effective_end, timetable_id),
        )
        connection.commit()
        return {"timetable_id": timetable_id, "active": True, "slot_count": len(cleaned), "warnings": warnings}
    except UploadRejected:
        raise
    except sqlite3.IntegrityError as exc:
        connection.rollback()
        active = _active_rejection(connection, timetable_id, "")
        if active:
            raise active from exc
        raise UploadRejected("timetable_exists", "Another timetable became active first. Delete it before retrying.") from exc
    finally:
        connection.close()


def delete_timetable(timetable_id: int, db_path: str | Path | None = None) -> str | None:
    """Delete a timetable and return its source document id for cleanup."""
    connection = get_connection(db_path or settings.db_path)
    try:
        row = connection.execute("SELECT source_doc_id FROM timetable WHERE id=?", (timetable_id,)).fetchone()
        if row is None:
            return None
        connection.execute("DELETE FROM timetable WHERE id=?", (timetable_id,))
        connection.commit()
        return row["source_doc_id"]
    finally:
        connection.close()


def get_week(db_path: str | Path | None = None) -> dict:
    """Return the active timetable as a weekday-keyed weekly grid."""
    timetable = get_active_timetable(db_path)
    if not timetable:
        return {"timetable": None, "slots": [], "days": {name: [] for name in WEEKDAYS}}
    slots = list_slots(timetable["id"], db_path)
    return {
        "timetable": timetable,
        "slots": slots,
        "days": {name: [slot for slot in slots if slot["weekday"] == index] for index, name in enumerate(WEEKDAYS)},
    }


def active_slots(weekday: int | None = None, db_path: str | Path | None = None) -> list[dict]:
    """Return active timetable slots, optionally for one weekday."""
    timetable = get_active_timetable(db_path)
    if not timetable:
        return []
    connection = get_connection(db_path or settings.db_path)
    try:
        if weekday is None:
            rows = connection.execute(
                "SELECT * FROM timetable_slots WHERE timetable_id=? ORDER BY weekday, start_time",
                (timetable["id"],),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM timetable_slots WHERE timetable_id=? AND weekday=? ORDER BY start_time",
                (timetable["id"], weekday),
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
