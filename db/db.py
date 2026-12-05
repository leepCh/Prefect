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
    """Recreate documents with the new doc_type CHECK while preserving every row."""
    connection.execute(
        """
        CREATE TABLE documents_new (
          doc_id TEXT PRIMARY KEY,
          filename TEXT NOT NULL,
          doc_type TEXT NOT NULL CHECK (doc_type IN ('academic_calendar','class_timetable','course_plan','grade_card','assignment_pdf','ordinance_rules','resume_portfolio','past_form_answer','ordinance','resume')),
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
        if document_row and document_row[0] and "class_timetable" not in document_row[0]:
            _rebuild_documents(connection)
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
