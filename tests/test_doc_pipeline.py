"""Unified document inspection, routing and deterministic extractor checks."""

from reportlab.pdfgen import canvas

from campus_chief.doc_pipeline import parse_document
from campus_chief.doc_pipeline.config import _normalize_calendar
from campus_chief.doc_pipeline.extractors.date_rows import extract_date_rows
from campus_chief.doc_pipeline.ingest import inspect
from campus_chief.doc_pipeline.router import fallback_route, route
from campus_chief.doc_pipeline.schema import ExtractedDocument
from campus_chief.llm.fake import FakeProvider


def _calendar_pdf(path):
    pdf = canvas.Canvas(str(path))
    pdf.drawString(40, 760, "Academic Calendar 2026-27")
    pdf.drawString(40, 730, "Holiday: Gandhi Jayanti on 2 Oct 2026.")
    pdf.drawString(40, 700, "Academic events and important dates are listed below.")
    pdf.save()


def test_inspect_and_route_fallback_choose_text_layer(tmp_path):
    path = tmp_path / "calendar.pdf"
    _calendar_pdf(path)
    meta = inspect(path)
    assert meta["mime"] == "pdf"
    assert meta["has_text_layer"]
    assert fallback_route(meta).strategy == "text_regex"
    # Invalid router output must never prevent deterministic routing.
    assert route(meta, FakeProvider(["not json"])).strategy == "text_regex"


def test_calendar_uses_shared_pipeline_without_llm_extraction(tmp_path):
    path = tmp_path / "calendar.pdf"
    _calendar_pdf(path)
    parsed = parse_document(str(path), "academic_calendar", academic_year_hint="2026-27")
    events = next(field.value for field in parsed.fields if field.name == "events")
    assert parsed.extractor_used in {"table", "text_regex"}
    assert events[0]["start_date"] == "2026-10-02"
    assert parsed.raw_text and parsed.raw_fields


def test_vision_extractor_is_blocked_for_text_layer_pdf(tmp_path):
    path = tmp_path / "calendar.pdf"
    _calendar_pdf(path)
    parsed = parse_document(str(path), "academic_calendar", strategy_override="vision_crop")
    assert not parsed.fields
    assert any("blocked" in warning for warning in parsed.warnings)


def test_calendar_month_grid_maps_event_cells_to_real_dates():
    table = [
        ["Weekday", "Date", "Jul-26", "Date", "Aug-26", "Date", "Sep-26", "Date", "Oct-26", "Date", "Nov-26", "Date", "Dec-26"],
        ["Fri", "3", "", "7", "14", "4", "32", "2", "Mahatma Gandhi Jayanti", "6", "63", "4", ""],
        ["Mon", "13", "", "17", "20", "7", "Mid Sem", "12", "46", "16", "End Sem", "14", ""],
        ["Tue", "14", "", "18", "21", "8", "Mid Sem", "13", "47", "17", "End Sem", "15", ""],
    ]
    document = ExtractedDocument(doc_type="academic_calendar", raw_text="Academic Calendar 2026-27", tables=[table], extractor_used="table")
    _normalize_calendar(document, "2026-27")
    events = next(field.value for field in document.fields if field.name == "events")
    holiday = next(event for event in events if event["title"] == "Mahatma Gandhi Jayanti")
    mid_sem = next(event for event in events if event["title"] == "Mid Sem")
    assert (holiday["start_date"], holiday["event_type"]) == ("2026-10-02", "holiday")
    assert (mid_sem["start_date"], mid_sem["end_date"], mid_sem["event_type"]) == ("2026-09-07", "2026-09-08", "exam_window")


def test_calendar_date_parser_handles_ordinal_dates_without_reading_year_as_day():
    events = extract_date_rows("Enrollment Day on 20th July 2026\nSemester begins in July 2026", "2026-27")
    assert [(event["title"], event["start_date"]) for event in events] == [("Enrollment Day", "2026-07-20")]


def test_nitc_academic_year_hint_keeps_july_in_first_year():
    events = extract_date_rows("First Instructional Day 21 Jul", "2026-27")
    assert events[0]["start_date"] == "2026-07-21"


def test_relative_week_schedule_explains_why_no_dates_were_added(tmp_path):
    path = tmp_path / "relative.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(40, 760, "Academic Calendar Proposed Schedule")
    pdf.drawString(40, 730, "College Open Day Third Week of July")
    pdf.drawString(40, 700, "Semester examinations begin Fourth Week of November")
    pdf.drawString(40, 670, "Classes start First Week of January and continue through the semester")
    pdf.save()
    parsed = parse_document(str(path), "academic_calendar")
    assert not any(field.name == "events" for field in parsed.fields)
    assert any("relative dates" in warning for warning in parsed.warnings)
    assert parsed.diagnostics[-2]["stage"] == "repair"
    assert parsed.diagnostics[-2]["status"] == "skipped"
