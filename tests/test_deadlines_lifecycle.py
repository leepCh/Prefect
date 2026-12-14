"""Tests for manual deadline creation, lifecycle transitions, and summary metrics."""

from fastapi.testclient import TestClient
import pytest

from campus_chief.api.main import app
from campus_chief.config import settings
from campus_chief.services.console import (
    create_manual_deadline,
    get_deadline_summary,
    update_deadline_status,
)
from db.db import init_connection


def test_create_manual_deadline_is_idempotent_and_validates():
    init_connection(settings.db_path).close()

    created = create_manual_deadline(
        "Submit OS Lab 4",
        "2026-12-20T23:59:00+05:30",
        course_code="cs301",
        summary="Upload PDF to portal",
    )
    assert created["inserted"] is True
    assert created["course_code"] == "CS301"
    assert created["status"] == "pending"
    assert created["source_type"] == "manual"

    duplicate = create_manual_deadline(
        "Submit OS Lab 4",
        "2026-12-20T23:59:00+05:30",
        course_code="CS301",
    )
    assert duplicate["inserted"] is False
    assert duplicate["deadline_id"] == created["deadline_id"]

    with pytest.raises(ValueError, match="title"):
        create_manual_deadline("   ", "2026-12-20T23:59:00+05:30")

    with pytest.raises(ValueError, match="Naive"):
        create_manual_deadline("Naive date", "2026-12-20T23:59:00")


def test_update_deadline_status_and_needs_date_guard():
    init_connection(settings.db_path).close()

    undated = create_manual_deadline("Prepare presentation", None)
    assert undated["status"] == "needs_date"

    with pytest.raises(ValueError, match="needs_date"):
        update_deadline_status(undated["deadline_id"], "in_progress")

    dated = create_manual_deadline("Project milestone", "2026-12-22T18:00:00+05:30")
    in_prog = update_deadline_status(dated["deadline_id"], "in_progress")
    assert in_prog["status"] == "in_progress"

    submitted = update_deadline_status(dated["deadline_id"], "submitted")
    assert submitted["status"] == "submitted"

    with pytest.raises(KeyError):
        update_deadline_status(999999, "submitted")


def test_deadline_summary_counts_overdue_and_due_soon():
    init_connection(settings.db_path).close()

    create_manual_deadline("Overdue task", "2026-12-10T10:00:00+05:30")
    create_manual_deadline("Due soon task", "2026-12-16T10:00:00+05:30")
    done = create_manual_deadline("Already submitted", "2026-12-09T10:00:00+05:30")
    update_deadline_status(done["deadline_id"], "submitted")
    create_manual_deadline("Undated task", None)

    summary = get_deadline_summary(reference_iso="2026-12-14T12:00:00+05:30")
    assert summary["total"] == 4
    assert summary["overdue_count"] == 1
    assert summary["due_soon_count"] == 1
    assert summary["counts"]["submitted"] == 1
    assert summary["counts"]["needs_date"] == 1
    assert summary["overdue"][0]["title"] == "Overdue task"
    assert summary["due_soon"][0]["title"] == "Due soon task"


def test_deadline_lifecycle_api_endpoints():
    init_connection(settings.db_path).close()
    client = TestClient(app)

    resp = client.post(
        "/deadlines",
        json={
            "title": "DBMS Assignment 3",
            "due_at": "2026-12-18T23:59:00+05:30",
            "course_code": "CS302",
        },
    )
    assert resp.status_code == 200
    did = resp.json()["deadline_id"]

    patch_resp = client.patch(f"/deadlines/{did}/status", json={"status": "in_progress"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "in_progress"

    bad_status = client.patch(f"/deadlines/{did}/status", json={"status": "invalid_state"})
    assert bad_status.status_code == 422

    missing = client.patch("/deadlines/999999/status", json={"status": "submitted"})
    assert missing.status_code == 404

    summary_resp = client.get("/deadlines/summary", params={"reference_iso": "2026-12-14T09:00:00+05:30"})
    assert summary_resp.status_code == 200
    assert summary_resp.json()["counts"]["in_progress"] == 1
