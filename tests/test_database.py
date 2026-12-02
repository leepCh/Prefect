"""Phase 1 database acceptance checks."""

import sqlite3

import pytest

from db.db import init_connection


def test_fresh_database_constraints_and_cascade(tmp_path):
    connection = init_connection(tmp_path / "fresh.db")
    assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO calendar_events(source_doc_id,title,event_type,start_at,end_at) "
            "VALUES(?,?,?,?,?)",
            ("missing", "x", "other", "2026-01-01", "2026-01-02"),
        )

    connection.execute(
        "INSERT INTO documents(doc_id,filename,doc_type,sha256) VALUES(?,?,?,?)",
        ("doc_a", "a.pdf", "academic_calendar", "a"),
    )
    connection.execute(
        "INSERT INTO calendar_events(source_doc_id,title,event_type,start_at,end_at) "
        "VALUES(?,?,?,?,?)",
        ("doc_a", "x", "other", "2026-01-01", "2026-01-02"),
    )
    connection.execute("DELETE FROM documents WHERE doc_id=?", ("doc_a",))
    assert connection.execute("SELECT count(*) FROM calendar_events").fetchone()[0] == 0

    for attrs, start, end in (
        ("{bad}", "2026-01-01", "2026-01-02"),
        ("{}", "2026-01-02", "2026-01-01"),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO calendar_events(title,event_type,start_at,end_at,attributes_json) "
                "VALUES(?,?,?,?,?)",
                ("x", "other", start, end, attrs),
            )
    connection.close()
