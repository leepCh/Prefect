"""SQLite connection and initialization helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path


_PROJECT_SQL = Path(__file__).resolve().parents[1] / "app.sql"
APP_SQL = _PROJECT_SQL if _PROJECT_SQL.exists() else Path(__file__).resolve().parents[1] / "campus_chief" / "app.sql"


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    """Return a table's column names, or an empty set when it does not exist."""
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}


_DOCUMENT_COLUMNS = (
    "doc_id, filename, doc_type, course_code, sha256, page_count, chunk_count, "
    "stored_path, metadata_json, ingested_at, chroma_namespace, file_name, sha256_hash, uploaded_at"
)


def _rebuild_documents(connection: sqlite3.Connection) -> None:
    """Recreate documents with the expanded auto-detected doc_type CHECK."""
    connection.execute(
        """
        CREATE TABLE documents_new (
          doc_id TEXT PRIMARY KEY,
          filename TEXT NOT NULL,
          doc_type TEXT NOT NULL CHECK (doc_type IN ('academic_calendar','class_timetable','course_plan','grade_card','assignment_pdf','ordinance_rules','resume_portfolio','past_form_answer','ordinance','resume','handbook','profile','auto','other')),
          course_code TEXT,
          sha256 TEXT NOT NULL UNIQUE,
          page_count INTEGER,
          chunk_count INTEGER NOT NULL DEFAULT 0,
          stored_path TEXT,
          metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
          ingested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30'),
          chroma_namespace TEXT NOT NULL DEFAULT 'student_knowledge_base',
          file_name TEXT,
          sha256_hash TEXT,
          uploaded_at TEXT
        ) STRICT
        """
    )
    connection.execute(f"INSERT INTO documents_new({_DOCUMENT_COLUMNS}) SELECT {_DOCUMENT_COLUMNS} FROM documents")
    connection.execute("DROP TABLE documents")
    connection.execute("ALTER TABLE documents_new RENAME TO documents")


def _rebuild_deadlines(connection: sqlite3.Connection) -> None:
    """Recreate deadlines with nullable due dates and the needs_date status."""
    connection.execute(
        """
        CREATE TABLE deadlines_new (
            deadline_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_doc_id TEXT REFERENCES documents(doc_id) ON DELETE SET NULL,
            external_ref_id TEXT UNIQUE,
            gmail_message_id TEXT,
            dedupe_key TEXT UNIQUE,
            course_code TEXT,
            title TEXT NOT NULL,
            due_at TEXT,
            source_type TEXT NOT NULL CHECK (source_type IN ('email','verbal_note','assignment_pdf','manual')),
            submission_channel TEXT NOT NULL CHECK (submission_channel IN ('offline_physical','portal_auth_walled','online_public','web_form')),
            details_accessible INTEGER NOT NULL DEFAULT 1 CHECK (details_accessible IN (0,1)),
            channel_meta_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(channel_meta_json)),
            summary TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','submitted','missed','dismissed','needs_date')),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30')
        ) STRICT
        """
    )
    connection.execute("INSERT INTO deadlines_new SELECT * FROM deadlines")
    connection.execute("DROP TABLE deadlines")
    connection.execute("ALTER TABLE deadlines_new RENAME TO deadlines")


def _migrate(connection: sqlite3.Connection) -> None:
    """Apply small, idempotent schema migrations before the main schema script."""
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        timetable_columns = _columns(connection, "timetable")
        if timetable_columns and "weekday" in timetable_columns and "status" not in timetable_columns:
            if _columns(connection, "timetable_legacy"):
                connection.execute("INSERT INTO timetable_legacy SELECT * FROM timetable")
                connection.execute("DROP TABLE timetable")
            else:
                connection.execute("ALTER TABLE timetable RENAME TO timetable_legacy")

        document_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'"
        ).fetchone()
        if document_row and document_row[0] and "handbook" not in document_row[0]:
            _rebuild_documents(connection)
        deadline_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='deadlines'"
        ).fetchone()
        if deadline_row and deadline_row[0] and "needs_date" not in deadline_row[0]:
            _rebuild_deadlines(connection)
        connection.commit()
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def init_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open an initialized SQLite database with safe defaults."""
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise RuntimeError(
            f"SQLite 3.37 or newer is required for STRICT tables; found {sqlite3.sqlite_version}."
        )
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode = WAL")
    _migrate(connection)
    connection.executescript(APP_SQL.read_text(encoding="utf-8"))
    return connection


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """Return a connection configured consistently with initialized databases."""
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise RuntimeError(
            f"SQLite 3.37 or newer is required for STRICT tables; found {sqlite3.sqlite_version}."
        )
    connection = sqlite3.connect(Path(db_path).expanduser())
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Compatibility alias that initializes on first use."""
    return init_connection(db_path)
