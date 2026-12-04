"""Approval schema, validation and diff helpers."""

from ui.approvals_schema import (
    FORM_ACTION,
    answers_map,
    diff_payload,
    merge_form_answers,
    schema_for,
    validate_payload,
)


def test_sync_schema_requires_title_and_sane_dates():
    payload = {"title": "", "start_at": "2026-12-11T10:00:00+05:30", "end_at": "2026-12-11T09:00:00+05:30"}
    errors = validate_payload("sync_calendar_event", payload)
    assert "title" in errors
    assert "end_at" in errors


def test_sync_schema_accepts_complete_payload():
    payload = {"title": "Lab viva", "start_at": "2026-12-11T09:00:00+05:30", "end_at": "2026-12-11T10:00:00+05:30"}
    assert validate_payload("sync_calendar_event", payload) == {}


def test_unknown_action_type_has_no_schema():
    assert schema_for("delete_everything") is None


def test_create_email_schema_requires_to_and_subject():
    errors = validate_payload("create_email_draft", {"to": "", "subject": ""})
    assert set(errors) == {"to", "subject"}


def test_diff_reports_only_changed_fields():
    original = {"title": "Old title", "start_at": "2026-12-11T09:00:00+05:30", "end_at": "2026-12-11T10:00:00+05:30"}
    edited = {"title": "New title", "start_at": "2026-12-11T09:00:00+05:30", "end_at": "2026-12-11T10:00:00+05:30"}
    rows = diff_payload("sync_calendar_event", original, edited)
    assert rows == [("Title", "Old title", "New title")]


def test_form_merge_preserves_unknown_keys_and_updates_missing_inputs():
    payload = {
        "type": "populate_form",
        "url": "https://docs.google.com/forms/d/e/example",
        "custom_unknown": {"keep": "me"},
        "fields": [
            {"field_id": "1", "label": "Name", "type": "short_text", "required": True, "options": [], "fillable": True},
            {"field_id": "2", "label": "Why apply?", "type": "paragraph", "required": False, "options": [], "fillable": True},
        ],
        "auto_filled": [],
        "missing_inputs": [{"field_id": "1", "question": "Name"}, {"field_id": "2", "question": "Why apply?"}],
    }
    edited = merge_form_answers(payload, {"1": "Asha", "2": ""})
    assert edited["custom_unknown"] == {"keep": "me"}
    assert answers_map(edited) == {"1": "Asha"}
    assert [item["field_id"] for item in edited["missing_inputs"]] == ["2"]


def test_form_required_validation_uses_question_labels():
    payload = {
        "fields": [
            {"field_id": "1", "label": "College email", "type": "short_text", "required": True, "options": [], "fillable": True},
        ],
        "auto_filled": [],
    }
    errors = validate_payload(FORM_ACTION, payload)
    assert errors == {"1": "College email is required."}
