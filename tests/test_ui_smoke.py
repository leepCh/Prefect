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
        "dashboard.py", "calendar_parser.py", "documents.py", "knowledge_search.py",
        "chat.py", "quick_note.py", "approvals.py", "emails.py", "forms.py",
    ],
)
def test_page_loads_with_mocked_backend(monkeypatch, page_name):
    """Run one page script and confirm no Streamlit exception is recorded."""
    responses = {
        "schedule": {"days": [], "deadlines": []},
        "calendar_events": [],
        "documents": [],
        "knowledge_search": {"results": [], "fallback": False},
        "approvals": [],
        "deadlines": [],
    }
    for name in (
        "schedule", "calendar_events", "documents", "knowledge_search", "approvals", "deadlines", "llm_logs",
        "seed", "parse_calendar", "commit_calendar", "delete_document", "ingest_document", "chat",
        "capture_verbal", "approve", "reject", "execute", "download_export", "dismiss_deadline",
        "sync_emails", "paste_email", "distill_form", "prepare_form", "submit_form_answers",
    ):
        monkeypatch.setattr(api, name, lambda *args, _name=name, **kwargs: responses.get(_name, {}))
    path = Path(__file__).parents[1] / "ui" / "pages" / page_name
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception, "\n".join(str(error.message) for error in app.exception)


@pytest.mark.parametrize(
    "page_name",
    [
        "dashboard.py", "calendar_parser.py", "documents.py", "knowledge_search.py",
        "chat.py", "quick_note.py", "approvals.py", "emails.py", "forms.py",
    ],
)
def test_page_handles_backend_offline(monkeypatch, page_name):
    """Confirm offline HTTP errors become UI messages, not Streamlit exceptions."""
    def offline(*args, **kwargs):
        raise httpx.ConnectError("backend unavailable")

    for name in (
        "schedule", "calendar_events", "documents", "knowledge_search", "approvals", "deadlines", "llm_logs",
        "seed", "parse_calendar", "commit_calendar", "delete_document", "ingest_document", "chat",
        "capture_verbal", "approve", "reject", "execute", "download_export", "dismiss_deadline",
        "sync_emails", "paste_email", "distill_form", "prepare_form", "submit_form_answers",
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
    path = Path(__file__).parents[1] / "ui" / "app.py"
    app = AppTest.from_file(str(path), default_timeout=10).run()
    assert not app.exception
