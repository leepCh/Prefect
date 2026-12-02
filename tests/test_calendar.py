"""Calendar PDF extraction and persistence checks."""

import asyncio
import pytest
from fastapi import HTTPException
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from campus_chief.config import settings
from campus_chief.doc_pipeline import parse_document
from campus_chief.doc_pipeline.extractors.date_rows import extract_date_rows
from campus_chief.doc_pipeline.ingest import inspect
from campus_chief.calendar.repository import commit_drafts
from campus_chief.calendar.schemas import CalendarEventDraft
from campus_chief.api.routers.calendar import parse_calendar as parse_calendar_endpoint
from db.db import init_connection


def _make_pdf(path):
    pdf = canvas.Canvas(str(path), pagesize=letter)
    pdf.drawString(50, 760, "Academic Calendar 2026-27")
    pdf.drawString(50, 730, "Exam Windows")
    pdf.rect(50, 640, 500, 70)
    pdf.line(50, 675, 550, 675)
    pdf.line(200, 640, 200, 710)
    pdf.drawString(55, 690, "Event")
    pdf.drawString(205, 690, "Dates")
    pdf.drawString(55, 655, "Mid-Sem Exams")
    pdf.drawString(205, 655, "9 Oct to 14 Oct")
    pdf.drawString(50, 600, "Holiday: Gandhi Jayanti on 2 Oct 2026.")
    pdf.drawString(50, 580, "Wednesday follows Thursday timetable.")
    pdf.save()


def test_calendar_parse_commit_dedupe_and_ist(tmp_path):
    settings.data_dir = tmp_path / "appdata"
    settings.data_dir.mkdir()
    pdf_path = tmp_path / "calendar.pdf"
    _make_pdf(pdf_path)
    extraction = parse_document(str(pdf_path), "academic_calendar", academic_year_hint="2026-27")
    assert extraction.tables
    assert extraction.raw_text.count("Mid-Sem Exams") == 1

    extracted = parse_document(str(pdf_path), "academic_calendar", academic_year_hint="2026-27")
    raw_events = next(field.value for field in extracted.fields if field.name == "events")
    drafts = [CalendarEventDraft.model_validate(event) for event in raw_events]
    connection = init_connection(tmp_path / "db.sqlite")
    connection.execute("INSERT INTO documents(doc_id,filename,doc_type,sha256) VALUES(?,?,?,?)", ("doc_test", "calendar.pdf", "academic_calendar", "abc"))
    connection.commit()
    connection.close()
    assert commit_drafts("doc_test", drafts, db_path=tmp_path / "db.sqlite") == {"inserted":2,"skipped":0}
    assert commit_drafts("doc_test", drafts, db_path=tmp_path / "db.sqlite") == {"inserted":0,"skipped":2}
    connection = init_connection(tmp_path / "db.sqlite")
    rows = connection.execute("SELECT * FROM calendar_events ORDER BY title").fetchall()
    exams = next(row for row in rows if row["title"] == "Mid-Sem Exams")
    assert exams["start_at"] == "2026-10-09T00:00:00+05:30"
    connection.close()


def test_rules_calendar_parser_extracts_table_ranges_and_narrative():
    text = """| Event | Dates |
| --- | --- |
| Mid-Sem Exams | 9 Oct to 14 Oct |
Holiday: Gandhi Jayanti on 2 Oct 2026.
"""
    events = extract_date_rows(text, "2026-27")
    assert [(event["title"], event["start_date"], event["end_date"]) for event in events] == [
        ("Mid-Sem Exams", "2026-10-09", "2026-10-14"),
        ("Holiday: Gandhi Jayanti", "2026-10-02", "2026-10-02"),
    ]


def test_calendar_keeps_raw_candidates_for_diagnostics(tmp_path):
    path = tmp_path / "calendar.pdf"
    _make_pdf(path)
    parsed = parse_document(str(path), "academic_calendar", academic_year_hint="2026-27")
    normalized = next(field.value for field in parsed.fields if field.name == "events")
    candidates = next(field.value for field in parsed.raw_fields if field.name == "events")
    assert len(normalized) == 2
    assert len(candidates) == 2
    assert any("Gandhi Jayanti" in event["title"] for event in candidates)


def test_scanned_pdf_raises_helpful_error(tmp_path):
    path = tmp_path / "blank.pdf"
    canvas.Canvas(str(path), pagesize=letter).save()
    assert inspect(path)["needs_ocr"]


def test_calendar_upload_returns_422_for_blank_pdf(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "api_data")
    settings.data_dir.mkdir()
    path = tmp_path / "blank.pdf"
    canvas.Canvas(str(path), pagesize=letter).save()
    class FakeUpload:
        """Minimal upload object for direct invocation of the thin route."""
        filename = "blank.pdf"
        content_type = "application/pdf"

        async def read(self) -> bytes:
            """Return the generated blank PDF bytes."""
            return path.read_bytes()

    upload = FakeUpload()
    with pytest.raises(HTTPException) as error:
        asyncio.run(parse_calendar_endpoint(upload, academic_year_hint=None, mode="text", commit=False))
    assert error.value.status_code == 422
    assert "selectable text" in error.value.detail
