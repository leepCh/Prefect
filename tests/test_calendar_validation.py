"""Calendar candidate normalization and commit validation checks."""

import pytest

from campus_chief.calendar.repository import commit_drafts
from campus_chief.calendar.schemas import CalendarEventDraft
from campus_chief.calendar.validation import normalize_title, validate_event_candidate


def test_normalize_title_strips_trailing_separator():
    assert normalize_title("BREAK /") == "BREAK"


def test_normalize_title_strips_inner_table_separators():
    assert normalize_title("GRADES / — Last date ...") == "GRADES Last date ..."


def test_normalize_title_collapses_whitespace():
    assert normalize_title("  Mid-Sem   Exams  ") == "Mid-Sem Exams"


@pytest.mark.parametrize("title", ["2026", "57", "12"])
def test_rejects_digit_only_titles(title):
    valid, reason = validate_event_candidate({"title": title, "start_date": "2026-10-09", "end_date": "2026-10-09"})
    assert not valid
    assert reason == "title is only digits"


def test_rejects_titles_shorter_than_four_characters():
    valid, reason = validate_event_candidate({"title": "Hi", "start_date": "2026-10-09", "end_date": "2026-10-09"})
    assert not valid
    assert "shorter than 4" in reason


def test_rejects_candidates_without_a_date():
    valid, reason = validate_event_candidate({"title": "Exam window", "start_date": "", "end_date": ""})
    assert not valid
    assert reason == "date is missing"


def test_accepts_complete_candidate():
    valid, reason = validate_event_candidate({"title": "Mid-Sem Exams", "start_date": "2026-10-09", "end_date": "2026-10-14"})
    assert valid
    assert reason is None


def test_commit_drops_year_header_candidate(tmp_path):
    draft = CalendarEventDraft(
        title="2026",
        event_type="other",
        start_date="2026-01-01",
        end_date="2026-01-01",
        source_page=1,
        confidence=0.9,
        evidence="Year heading in the calendar table",
    )
    result = commit_drafts("doc_test", [draft], db_path=tmp_path / "db.sqlite")
    assert result == {"inserted": 0, "skipped": 1}


def test_commit_normalizes_stray_separators(tmp_path):
    draft = CalendarEventDraft(
        title="BREAK /",
        event_type="holiday",
        start_date="2026-12-24",
        end_date="2026-12-24",
        source_page=1,
        confidence=0.9,
        evidence="Table cell",
    )
    from db.db import init_connection

    connection = init_connection(tmp_path / "db.sqlite")
    connection.execute("INSERT INTO documents(doc_id,filename,doc_type,sha256) VALUES(?,?,?,?)", ("doc_test", "calendar.pdf", "academic_calendar", "abc"))
    connection.commit()
    connection.close()
    result = commit_drafts("doc_test", [draft], db_path=tmp_path / "db.sqlite")
    assert result == {"inserted": 1, "skipped": 0}
    connection = init_connection(tmp_path / "db.sqlite")
    try:
        assert connection.execute("SELECT title FROM calendar_events").fetchone()[0] == "BREAK"
    finally:
        connection.close()
