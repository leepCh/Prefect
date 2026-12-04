"""Declarative schemas and pure helpers for approval payloads.

Payload fields come from the code that creates each action:

* sync_calendar_event: deadlines.propose_deadline_action / log_verbal_deadline
* create_email_draft: actions.execute_approved_action (no dedicated producer yet)
* populate_web_form: services.forms.prepare_form

Unknown action types are kept read-only rather than inventing fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import html
import re

FORM_ACTION = "populate_web_form"
INTERNAL_KEYS = {"type", "reasoning", "result"}


@dataclass(frozen=True)
class FieldSpec:
    """One editable field and the native Streamlit control it maps to."""

    key: str
    label: str
    kind: str = "text"
    required: bool = False
    options: tuple[str, ...] = ()
    section: str = "Details"


ACTION_SCHEMAS: dict[str, tuple[FieldSpec, ...]] = {
    "sync_calendar_event": (
        FieldSpec("title", "Title", "text", required=True),
        FieldSpec("start_at", "Starts at", "datetime", required=True),
        FieldSpec("end_at", "Ends at", "datetime"),
    ),
    "create_email_draft": (
        FieldSpec("to", "To", "text", required=True),
        FieldSpec("subject", "Subject", "text", required=True),
        FieldSpec("body", "Message", "long_text"),
    ),
}

KNOWN_PAYLOAD_KEYS: dict[str, set[str]] = {
    "sync_calendar_event": {"type", "title", "start_at", "end_at", "reasoning"},
    "create_email_draft": {"type", "to", "subject", "body", "reasoning"},
    FORM_ACTION: {"type", "url", "fields", "auto_filled", "missing_inputs", "unsupported_fields", "reasoning"},
}

DATE_KEYS = {"start_date", "end_date", "date", "due_date"}
DATETIME_KEYS = {"start_at", "end_at", "due_at", "created_at", "resolved_at", "received_at"}


def schema_for(action_type: str) -> tuple[FieldSpec, ...] | None:
    """Return the editable field schema for an action type."""
    return ACTION_SCHEMAS.get(action_type)


def humanize_key(key: str) -> str:
    """Turn a payload key into a short human label."""
    return str(key).replace("_", " ").strip().title()


def clean_label(label: object) -> str:
    """Strip Google Forms markup from a question label."""
    text = html.unescape(re.sub(r"<[^>]*>", "", str(label or "")))
    return re.sub(r"\s+", " ", text).strip()


def is_form_section(field: dict) -> bool:
    """Recognize misclassified all-caps Google Form section headers."""
    label = clean_label(field.get("label"))
    return bool(label and label.isupper() and field.get("type") in {"time", "date", "unknown"})


def answers_map(payload: dict) -> dict[str, str]:
    """Map form field ids to their suggested answer text."""
    return {
        str(item.get("field_id")): str(item.get("value") or "")
        for item in payload.get("auto_filled") or []
        if item.get("field_id") is not None
    }


def sources_map(payload: dict) -> dict[str, str]:
    """Map form field ids to the evidence label for their answer."""
    return {
        str(item.get("field_id")): str(item.get("source") or "")
        for item in payload.get("auto_filled") or []
        if item.get("field_id") is not None
    }


def is_empty(value: object) -> bool:
    """Return whether a value should display as Not set."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) == 0
    return False


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def format_value(key: str, value: object) -> str:
    """Format one payload value for human review; empty values return ''."""
    if is_empty(value):
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        parsed = _parse_datetime(value) if key in DATE_KEYS | DATETIME_KEYS else None
        if parsed:
            if key in DATE_KEYS:
                return parsed.strftime("%a %d %b %Y")
            return parsed.strftime("%a %d %b %Y · %H:%M")
        return value.strip()
    if isinstance(value, (list, tuple)):
        parts = [format_value(key, item) for item in value]
        return ", ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = [f"{humanize_key(k)}: {format_value(k, v)}" for k, v in value.items() if not is_empty(v)]
        return ", ".join(parts)
    return str(value)


def display_value(key: str, value: object) -> str:
    """Format a value, using the explicit Not set label for blanks."""
    return format_value(key, value) or "Not set"


def validate_payload(action_type: str, payload: dict) -> dict[str, str]:
    """Validate a payload and return field-keyed error messages."""
    errors: dict[str, str] = {}
    if action_type == FORM_ACTION:
        answers = answers_map(payload)
        for field in payload.get("fields") or []:
            if not field.get("required"):
                continue
            if field.get("type") in {"unknown", "file_upload"}:
                continue
            field_id = str(field.get("field_id"))
            if not str(answers.get(field_id) or "").strip():
                errors[field_id] = f"{clean_label(field.get('label')) or 'This question'} is required."
        return errors
    schema = schema_for(action_type)
    if schema is None:
        return errors
    for spec in schema:
        if spec.required and is_empty(payload.get(spec.key)):
            errors[spec.key] = f"{spec.label} is required."
    if action_type == "sync_calendar_event":
        title = str(payload.get("title") or "").strip()
        if not title:
            errors["title"] = "Title cannot be empty."
        start = _parse_datetime(payload.get("start_at"))
        end = _parse_datetime(payload.get("end_at"))
        if start and end:
            start_naive = start.replace(tzinfo=None)
            end_naive = end.replace(tzinfo=None)
            if end_naive < start_naive:
                errors["end_at"] = "End must be after the start."
    return errors


def merge_form_answers(payload: dict, answers: dict[str, str]) -> dict:
    """Merge edited form answers while preserving every other payload key."""
    edited = dict(payload)
    auto = {str(item.get("field_id")): dict(item) for item in payload.get("auto_filled") or [] if item.get("field_id") is not None}
    missing = {str(item.get("field_id")): dict(item) for item in payload.get("missing_inputs") or [] if item.get("field_id") is not None}
    for field in payload.get("fields") or []:
        field_id = str(field.get("field_id"))
        if field_id not in answers or is_form_section(field):
            continue
        value = str(answers.get(field_id) or "").strip()
        if value:
            existing = auto.get(field_id)
            same_value = existing is not None and str(existing.get("value") or "").strip() == value
            source = existing.get("source") if same_value and existing else "user"
            auto[field_id] = {"field_id": field_id, "value": value, "source": source or "user"}
            missing.pop(field_id, None)
        else:
            auto.pop(field_id, None)
            if field.get("required") and field.get("type") not in {"unknown", "file_upload"}:
                missing[field_id] = {"field_id": field_id, "question": clean_label(field.get("label")) or field_id}
    edited["auto_filled"] = list(auto.values())
    edited["missing_inputs"] = list(missing.values())
    return edited


def diff_payload(action_type: str, original: dict, edited: dict) -> list[tuple[str, str, str]]:
    """Return only fields whose values changed, as (label, old, new)."""
    rows: list[tuple[str, str, str]] = []
    if action_type == FORM_ACTION:
        fields = original.get("fields") or edited.get("fields") or []
        old_answers = answers_map(original)
        new_answers = answers_map(edited)
        for field in fields:
            if is_form_section(field):
                continue
            field_id = str(field.get("field_id"))
            old_value = old_answers.get(field_id, "")
            new_value = new_answers.get(field_id, "")
            if old_value.strip() != new_value.strip():
                label = clean_label(field.get("label")) or field_id
                rows.append((label, old_value or "Not set", new_value or "Not set"))
        return rows
    schema = schema_for(action_type) or ()
    for spec in schema:
        old_value = display_value(spec.key, original.get(spec.key))
        new_value = display_value(spec.key, edited.get(spec.key))
        if old_value != new_value:
            rows.append((spec.label, old_value, new_value))
    return rows


def extra_payload_rows(action_type: str, payload: dict) -> list[tuple[str, str]]:
    """Show payload keys outside the declared schema without hiding them."""
    known = KNOWN_PAYLOAD_KEYS.get(action_type, set())
    rows: list[tuple[str, str]] = []
    for key, value in payload.items():
        if key in known or key in INTERNAL_KEYS:
            continue
        rows.append((humanize_key(key), display_value(key, value)))
    return rows


def date_or_today(value: object) -> date:
    """Read a date from a stored value, falling back to today."""
    parsed = _parse_datetime(value)
    if parsed:
        return parsed.date()
    return date.today()
