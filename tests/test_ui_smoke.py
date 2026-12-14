"""AppTest smoke checks for every console page with a mocked HTTP client."""

from pathlib import Path

import httpx
import pytest

pytest.importorskip("streamlit", reason="Install the optional UI extra to run AppTest checks")
from streamlit.testing.v1 import AppTest

from ui import api


@pytest.mark.parametrize(
    "page_name",
    [
        "dashboard.py", "deadlines.py", "calendar_parser.py", "timetable.py", "documents.py", "knowledge_search.py",
        "chat.py", "quick_note.py", "approvals.py", "emails.py", "forms.py",
    ],
)
def test_page_loads_with_mocked_backend(monkeypatch, page_name):
    """Run one page script and confirm no Streamlit exception is recorded."""
    responses = {
        "schedule": {"days": [], "deadlines": []},
        "schedule_digest": {"days": 7, "total_classes": 0, "deadlines_in_window": [], "overdue_count": 0, "holiday_days": 0, "exam_days": 0},
        "calendar_events": [],
        "documents": [],
        "knowledge_search": {"results": [], "fallback": False},
        "approvals": [],
        "deadlines": [],
        "deadlines_summary": {"total": 0, "counts": {}, "overdue_count": 0, "due_soon_count": 0, "overdue": [], "due_soon": []},
        "timetable": {"timetable": None, "slots": []},
        "timetable_week": {"timetable": None, "slots": [], "days": {}},
        "parse_timetable": {},
        "commit_timetable": {},
        "delete_timetable": {},
        "delete_calendar_upload": {},
    }
    for name in (
        "schedule", "schedule_digest", "calendar_events", "documents", "knowledge_search", "approvals", "deadlines",
        "deadlines_summary", "create_deadline", "update_deadline_status", "llm_logs",
        "seed", "parse_calendar", "commit_calendar", "delete_document", "ingest_document", "chat",
        "capture_verbal", "approve", "reject", "execute", "download_export", "export_schedule_ics", "dismiss_deadline",
        "set_deadline_due", "sync_emails", "paste_email", "distill_form", "prepare_form", "submit_form_answers",
        "student_profile", "save_student_profile", "parse_timetable", "commit_timetable", "timetable",
        "timetable_week", "delete_timetable", "delete_calendar_upload",
    ):
        monkeypatch.setattr(api, name, lambda *args, _name=name, **kwargs: responses.get(_name, {}))
    path = Path(__file__).parents[1] / "ui" / "pages" / page_name
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception, "\n".join(str(error.message) for error in app.exception)


@pytest.mark.parametrize(
    "page_name",
    [
        "dashboard.py", "deadlines.py", "calendar_parser.py", "timetable.py", "documents.py", "knowledge_search.py",
        "chat.py", "quick_note.py", "approvals.py", "emails.py", "forms.py",
    ],
)
def test_page_handles_backend_offline(monkeypatch, page_name):
    """Confirm offline HTTP errors become UI messages, not Streamlit exceptions."""
    def offline(*args, **kwargs):
        raise httpx.ConnectError("backend unavailable")

    for name in (
        "schedule", "schedule_digest", "calendar_events", "documents", "knowledge_search", "approvals", "deadlines",
        "deadlines_summary", "create_deadline", "update_deadline_status", "llm_logs",
        "seed", "parse_calendar", "commit_calendar", "delete_document", "ingest_document", "chat",
        "capture_verbal", "approve", "reject", "execute", "download_export", "export_schedule_ics", "dismiss_deadline",
        "set_deadline_due", "sync_emails", "paste_email", "distill_form", "prepare_form", "submit_form_answers",
        "student_profile", "save_student_profile", "parse_timetable", "commit_timetable", "timetable",
        "timetable_week", "delete_timetable", "delete_calendar_upload",
    ):
        monkeypatch.setattr(api, name, offline)
    path = Path(__file__).parents[1] / "ui" / "pages" / page_name
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception


def test_app_shell_handles_backend_offline(monkeypatch):
    """Verify sidebar health checks do not stop dashboard rendering."""
    def offline(*args, **kwargs):
        raise httpx.ConnectError("backend unavailable")

    monkeypatch.setattr(api, "health", offline)
    monkeypatch.setattr(api, "providers", offline)
    monkeypatch.setattr(api, "schedule", offline)
    monkeypatch.setattr(api, "student_profile", offline)
    path = Path(__file__).parents[1] / "ui" / "app.py"
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception


def test_forms_page_locks_form_workflow_until_required_profile_is_saved(monkeypatch):
    monkeypatch.setattr(api, "student_profile", lambda: {"exists": False, "additional_facts": {}, "current_semester": 1})
    path = Path(__file__).parents[1] / "ui" / "pages" / "forms.py"
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception
    assert "Google Form URL" not in [widget.label for widget in app.text_input]
    assert any("User Details" in item.value for item in app.info)
