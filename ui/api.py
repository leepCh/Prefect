"""Thin HTTP-only client for the local Campus Chief API."""

from __future__ import annotations

import os
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()
BASE_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = 30.0
LONG_TIMEOUT = 120.0


def demo_mode() -> bool:
    """Return whether the console process has demo mode enabled."""
    return os.getenv("DEMO_MODE", "0") == "1"


class APIError(RuntimeError):
    """An HTTP error response returned by the backend."""

    def __init__(self, status_code: int, body: str) -> None:
        """Store the response status and body for a concise UI error."""
        self.status_code = status_code
        self.body = body
        super().__init__(f"HTTP {status_code}: {body}")


def request(method: str, path: str, *, params: dict | None = None, json_body: Any = None, data: dict | None = None, files: dict | None = None, timeout: float = TIMEOUT, raw: bool = False) -> Any:
    """Send one request and return decoded JSON or response bytes."""
    headers = {}
    token = os.getenv("API_TOKEN")
    if token:
        headers["X-API-Token"] = token
    response = httpx.request(method, BASE_URL + path, params=params, json=json_body, data=data, files=files, headers=headers, timeout=timeout)
    if response.is_error:
        raise APIError(response.status_code, response.text)
    return response.content if raw else response.json()


def health() -> dict:
    """Fetch backend health."""
    return request("GET", "/health")


def providers() -> dict:
    """Fetch configured LLM provider information."""
    return request("GET", "/llm/providers")


def llm_logs(limit: int = 10) -> dict:
    """Fetch recent model responses and errors for local debugging."""
    return request("GET", "/llm/logs", params={"limit": limit})


def seed() -> dict:
    """Load demo data."""
    return request("POST", "/dev/seed")


def schedule(start: str, end: str) -> dict:
    """Fetch a schedule range."""
    return request("GET", "/schedule", params={"start": start, "end": end})


def schedule_digest(start: str | None = None, days: int = 7) -> dict:
    """Fetch a multi-day digest of classes, events, and deadlines."""
    params: dict[str, Any] = {"days": days}
    if start:
        params["start"] = start
    return request("GET", "/schedule/digest", params=params)


def parse_calendar(file_name: str, content: bytes, academic_year_hint: str, mode: str) -> dict:
    """Upload and parse an academic calendar PDF for review."""
    return request("POST", "/calendar/parse", data={"academic_year_hint": academic_year_hint, "mode": mode, "commit": "false"}, files={"file": (file_name, content, "application/pdf")}, timeout=LONG_TIMEOUT)


def commit_calendar(doc_id: str, drafts: list[dict]) -> dict:
    """Commit edited calendar drafts."""
    return request("POST", "/calendar/commit", json_body={"doc_id": doc_id, "drafts": drafts})


def calendar_events(start: str, end: str) -> list[dict]:
    """Fetch calendar events in a range."""
    return request("GET", "/calendar/events", params={"start": start, "end": end})


def parse_timetable(file_name: str, content: bytes) -> dict:
    """Upload and parse a class timetable PDF for review."""
    return request("POST", "/timetable/parse", files={"file": (file_name, content, "application/pdf")}, timeout=LONG_TIMEOUT)


def commit_timetable(payload: dict) -> dict:
    """Commit reviewed timetable slots."""
    return request("POST", "/timetable/commit", json_body=payload)


def timetable() -> dict:
    """Fetch the active timetable and slots."""
    return request("GET", "/timetable")


def timetable_week() -> dict:
    """Fetch the active weekly timetable grid."""
    return request("GET", "/timetable/week")


def delete_timetable(timetable_id: int) -> dict:
    """Delete a timetable and its source upload."""
    return request("DELETE", f"/timetable/{timetable_id}")


def delete_calendar_upload(doc_id: str) -> dict:
    """Delete one committed calendar upload for the replace path."""
    return request("DELETE", f"/calendar/uploads/{doc_id}")


def documents() -> list[dict]:
    """List indexed documents."""
    return request("GET", "/documents")


def ingest_document(file_name: str, content: bytes, doc_type: str = "auto") -> dict:
    """Upload and auto-classify a PDF."""
    return request("POST", "/documents/ingest", data={"doc_type": doc_type}, files={"file": (file_name, content, "application/pdf")}, timeout=LONG_TIMEOUT)


def update_document_type(doc_id: str, doc_type: str = "auto") -> dict:
    """Correct an auto-detected document type."""
    return request("PATCH", f"/documents/{doc_id}/type", params={"doc_type": doc_type})


def delete_document(doc_id: str) -> dict:
    """Delete one indexed document."""
    return request("DELETE", f"/documents/{doc_id}")


def knowledge_search(query: str, k: int = 4) -> dict:
    """Search all indexed documents."""
    return request("GET", "/knowledge/search", params={"query": query, "k": k})


def chat(message: str) -> dict:
    """Ask the grounded chat endpoint."""
    return request("POST", "/chat", json_body={"message": message}, timeout=LONG_TIMEOUT)


def capture_verbal(raw_note: str, reference_iso: str) -> dict:
    """Capture a verbal deadline."""
    return request("POST", "/capture/verbal", json_body={"raw_note": raw_note, "reference_iso": reference_iso})


def approvals(status: str = "all") -> list[dict]:
    """List pending and approved actions."""
    return request("GET", "/approvals", params={"status": status})


def approve(action_id: int, edited_payload: dict) -> dict:
    """Approve an edited action payload."""
    return request("POST", f"/approvals/{action_id}/approve", json_body={"edited_payload": edited_payload})


def reject(action_id: int) -> dict:
    """Reject an action."""
    return request("POST", f"/approvals/{action_id}/reject")


def execute(action_id: int) -> dict:
    """Execute an already approved action."""
    return request("POST", f"/actions/{action_id}/execute")


def download_export(filename: str) -> bytes:
    """Download one generated ICS export."""
    return request("GET", f"/exports/{filename}", raw=True)


def export_schedule_ics(
    start_date: str,
    end_date: str,
    *,
    include_classes: bool = True,
    include_events: bool = True,
    include_deadlines: bool = True,
) -> dict:
    """Generate a multi-event ICS file for a date range."""
    return request(
        "POST",
        "/exports/ics",
        json_body={
            "start_date": start_date,
            "end_date": end_date,
            "include_classes": include_classes,
            "include_events": include_events,
            "include_deadlines": include_deadlines,
        },
    )


def deadlines(status: str = "") -> list[dict]:
    """List deadlines with an optional status filter."""
    return request("GET", "/deadlines", params={"status": status} if status else None)


def deadlines_summary() -> dict:
    """Fetch deadline status counts, overdue items, and upcoming deadlines."""
    return request("GET", "/deadlines/summary")


def create_deadline(
    title: str,
    due_at: str | None = None,
    *,
    course_code: str | None = None,
    summary: str | None = None,
    submission_channel: str = "online_public",
) -> dict:
    """Create a manual deadline."""
    return request(
        "POST",
        "/deadlines",
        json_body={
            "title": title,
            "due_at": due_at,
            "course_code": course_code,
            "summary": summary,
            "submission_channel": submission_channel,
        },
    )


def update_deadline_status(deadline_id: int, status: str) -> dict:
    """Update a deadline's lifecycle status."""
    return request("PATCH", f"/deadlines/{deadline_id}/status", json_body={"status": status})


def dismiss_deadline(deadline_id: int) -> dict:
    """Dismiss a deadline."""
    return request("POST", f"/deadlines/{deadline_id}/dismiss")


def set_deadline_due(deadline_id: int, due_at: str) -> dict:
    """Resolve a deadline that was saved without a date."""
    return request("POST", f"/deadlines/{deadline_id}/due", json_body={"due_at": due_at})


def sync_emails(force: bool = False) -> dict:
    """Run email synchronization."""
    return request("POST", "/sync/emails", params={"force": force})


def paste_email(message_id: str, subject: str, sender: str, body: str, received_at: str) -> dict:
    """Store a pasted email for local sync."""
    return request("POST", "/emails/paste", json_body={"message_id":message_id,"subject":subject,"sender":sender,"body":body,"received_at":received_at})


def distill_form(url: str) -> dict:
    """Distill Google Form field metadata."""
    return request("GET", "/forms/distill", params={"url": url}, timeout=LONG_TIMEOUT)


def prepare_form(url: str) -> dict:
    """Prepare evidence-backed answers and queue a form approval."""
    return request("POST", "/forms/prepare", json_body={"url": url}, timeout=LONG_TIMEOUT)


def submit_form_answers(action_id: int, answers: dict[str, str], remember_profile: bool = False) -> dict:
    """Add answers to a pending form action."""
    return request("POST", "/forms/answers", json_body={"action_id": action_id, "answers": answers, "remember_profile": remember_profile})


def student_profile() -> dict:
    """Read the local student profile used as form evidence."""
    return request("GET", "/profile")


def save_student_profile(profile: dict) -> dict:
    """Save the local student profile and its optional form details."""
    return request("PUT", "/profile", json_body=profile)
