"""SQLite connection and initialization helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path


_PROJECT_SQL = Path(__file__).resolve().parents[1] / "app.sql"
APP_SQL = _PROJECT_SQL if _PROJECT_SQL.exists() else Path(__file__).resolve().parents[1] / "campus_chief" / "app.sql"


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
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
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
