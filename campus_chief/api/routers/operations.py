"""Thin REST wrappers for schedule, capture, approvals and actions."""

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from campus_chief.services.schedule import get_schedule_and_deadlines
from campus_chief.services.deadlines import log_verbal_deadline
from campus_chief.services.approvals import list_approvals, approve, reject
from campus_chief.services.actions import execute_approved_action
from campus_chief.services.emails import sync_emails
from campus_chief.services.forms import prepare_form_url, distill_web_form, submit_form_answers
from campus_chief.services.profile import get_student_profile, save_student_profile
from campus_chief.services.console import (
    create_manual_deadline,
    dismiss_deadline,
    get_deadline_summary,
    list_deadlines,
    list_documents,
    load_demo_seed,
    set_deadline_due,
    update_deadline_status,
)
from campus_chief.services.exports import build_schedule_ics, get_weekly_digest
from campus_chief.services.knowledge import search_knowledge_base
from campus_chief.config import settings
from pathlib import Path
from fastapi.responses import FileResponse
from campus_chief.services.emails import store_pasted_email

router = APIRouter()


class VerbalCapture(BaseModel):
    """A note and fixed reference timestamp for deadline extraction."""
    raw_note: str
    reference_iso: str


class ApproveRequest(BaseModel):
    """Optional edited approval payload."""
    edited_payload: dict | None = None


class DueDateRequest(BaseModel):
    """Resolved due timestamp for a deadline that was saved without a date."""
    due_at: str


class ManualDeadlineRequest(BaseModel):
    """Payload for creating a manual deadline directly."""
    title: str
    due_at: str | None = None
    course_code: str | None = None
    summary: str | None = None
    submission_channel: str = "online_public"


class DeadlineStatusRequest(BaseModel):
    """Target lifecycle status for an existing deadline."""
    status: str


class ScheduleExportRequest(BaseModel):
    """Date range and item toggles for generating a multi-event ICS file."""
    start_date: str
    end_date: str
    include_classes: bool = True
    include_events: bool = True
    include_deadlines: bool = True


class PasteEmail(BaseModel):
    """Email fields accepted by the local paste adapter."""
    message_id: str
    subject: str
    sender: str = ""
    body: str
    received_at: str


class FormPrepareRequest(BaseModel):
    """Google Form URL to distill and prepare for user review."""
    url: str


class FormAnswersRequest(BaseModel):
    """User values for missing fields on a pending form action."""
    action_id: int
    answers: dict[str, str]
    remember_profile: bool = False


class StudentProfileRequest(BaseModel):
    """Locally stored personal facts for evidence-backed form suggestions."""
    full_name: str
    roll_number: str
    college_email: str
    personal_email: str = ""
    branch: str
    current_semester: int
    additional_facts: dict[str, str] = Field(default_factory=dict)


@router.get("/schedule")
def schedule(start: str, end: str) -> dict:
    """Get daily timetable, calendar events and deadlines."""
    return get_schedule_and_deadlines(start, end)


@router.get("/schedule/digest")
def schedule_digest(start: str | None = None, days: int = 7) -> dict:
    """Summarize classes, events, and deadlines across a multi-day window."""
    try:
        return get_weekly_digest(start_date=start, days=days)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/capture/verbal")
def capture_verbal(body: VerbalCapture) -> dict:
    """Capture a spoken deadline as a pending approval."""
    return log_verbal_deadline(body.raw_note, body.reference_iso)


@router.get("/approvals")
def approvals(status: str = "awaiting_approval") -> list[dict]:
    """List approval cards, including approved actions for execution."""
    return list_approvals(status)


@router.post("/approvals/{action_id}/approve")
def approval_approve(action_id: int, body: ApproveRequest | None = None) -> dict:
    """Approve an action through REST."""
    try:
        return approve(action_id, body.edited_payload if body else None)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/approvals/{action_id}/reject")
def approval_reject(action_id: int) -> dict:
    """Reject an action through REST."""
    try:
        return reject(action_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/actions/{action_id}/execute")
def action_execute(action_id: int) -> dict:
    """Execute a previously approved action."""
    try:
        return execute_approved_action(action_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


@router.post("/emails/paste")
def paste_email(body: PasteEmail) -> dict[str, bool]:
    """Store an email for the paste source adapter."""
    return store_pasted_email(body.model_dump())


@router.post("/sync/emails")
def sync_email_endpoint(force: bool = False, max_results: int = 50) -> dict:
    """Run an email sync and return deadline approval cards."""
    return sync_emails(max_results=max_results, force=force)


@router.post("/forms/prepare")
def form_prepare(body: FormPrepareRequest) -> dict:
    """Distill a Google Form and queue evidence-backed answers for review."""
    result = prepare_form_url(body.url)
    if not result.get("action_id"):
        raise HTTPException(422, result.get("message", "Unsupported form"))
    return result


@router.get("/documents")
def documents_list() -> list[dict]:
    """List registered documents."""
    return list_documents()


@router.get("/deadlines")
def deadlines_list(status: str | None = None) -> list[dict]:
    """List deadlines, optionally filtered by status."""
    try:
        return list_deadlines(status)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/deadlines")
def deadline_create(body: ManualDeadlineRequest) -> dict:
    """Create a manual deadline directly."""
    try:
        return create_manual_deadline(
            body.title,
            body.due_at,
            course_code=body.course_code,
            summary=body.summary,
            submission_channel=body.submission_channel,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/deadlines/summary")
def deadlines_summary(reference_iso: str | None = None) -> dict:
    """Return status counts, overdue items, and upcoming deadlines."""
    try:
        return get_deadline_summary(reference_iso=reference_iso)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/deadlines/{deadline_id}/status")
def deadline_update_status(deadline_id: int, body: DeadlineStatusRequest) -> dict:
    """Update a deadline's lifecycle status."""
    try:
        return update_deadline_status(deadline_id, body.status)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/deadlines/{deadline_id}/due")
def deadline_set_due(deadline_id: int, body: DueDateRequest) -> dict[str, bool]:
    """Resolve a needs_date deadline from the Approvals or Dashboard UI."""
    try:
        parsed = datetime.fromisoformat(body.due_at)
    except ValueError as exc:
        raise HTTPException(422, "due_at must be an ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise HTTPException(422, "due_at must include a timezone offset")
    if not set_deadline_due(deadline_id, body.due_at):
        raise HTTPException(404, "Unknown or already-resolved deadline id")
    return {"updated": True}


@router.post("/deadlines/{deadline_id}/dismiss")
def deadline_dismiss(deadline_id: int) -> dict[str, bool]:
    """Dismiss a deadline."""
    if not dismiss_deadline(deadline_id):
        raise HTTPException(404, "Unknown deadline id")
    return {"dismissed": True}


@router.post("/dev/seed")
def dev_seed() -> dict[str, int]:
    """Load repeatable demo data when DEMO_MODE is enabled."""
    try:
        return load_demo_seed()
    except PermissionError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/forms/distill")
def form_distill(url: str) -> dict:
    """Read public fields from a Google Form in attached Chrome."""
    return distill_web_form(url)


@router.post("/forms/answers")
def form_answers(body: FormAnswersRequest) -> dict:
    """Add answers to an existing pending form approval card."""
    try:
        return submit_form_answers(body.action_id, body.answers, remember_profile=body.remember_profile)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/profile")
def student_profile_get() -> dict:
    """Read the locally stored student profile used by form preparation."""
    return get_student_profile()


@router.put("/profile")
def student_profile_put(body: StudentProfileRequest) -> dict[str, bool]:
    """Save the user's profile and optional application details locally."""
    try:
        return save_student_profile(body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/exports/ics")
def export_schedule_ics(body: ScheduleExportRequest) -> dict:
    """Generate a multi-event ICS calendar export for the selected date range."""
    try:
        return build_schedule_ics(
            body.start_date,
            body.end_date,
            include_classes=body.include_classes,
            include_events=body.include_events,
            include_deadlines=body.include_deadlines,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/exports/{filename}")
def export_download(filename: str) -> FileResponse:
    """Download one generated ICS export by a sanitized filename."""
    if Path(filename).name != filename or "/" in filename or "\\" in filename or not filename.endswith(".ics"):
        raise HTTPException(400, "Invalid export filename")
    target = settings.data_dir / "exports" / filename
    if not target.is_file():
        raise HTTPException(404, "Export not found")
    return FileResponse(target, media_type="text/calendar", filename=filename)
