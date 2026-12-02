"""Human approval queue operations exposed through REST only."""

from __future__ import annotations

import json
from pathlib import Path
from campus_chief.config import settings
from db.db import init_connection


def list_pending(db_path: str | Path | None = None) -> list[dict]:
    """List awaiting approval cards in creation order."""
    return list_approvals("awaiting_approval", db_path)


def list_approvals(status: str = "awaiting_approval", db_path: str | Path | None = None) -> list[dict]:
    """List cards by status or all executable and pending cards."""
    connection = init_connection(db_path or settings.db_path)
    try:
        if status == "all":
            rows = connection.execute("SELECT * FROM approval_queue WHERE status IN ('awaiting_approval','approved') ORDER BY created_at,action_id")
        elif status in {"awaiting_approval", "approved", "rejected", "executed", "failed"}:
            rows = connection.execute("SELECT * FROM approval_queue WHERE status=? ORDER BY created_at,action_id", (status,))
        else:
            raise ValueError("Unsupported approval status")
        result = [dict(row) for row in rows]
        for item in result:
            item["payload"] = json.loads(item.pop("payload_json"))
        return result
    finally:
        connection.close()


def approve(action_id: int, edited_payload: dict | None = None, db_path: str | Path | None = None) -> dict:
    """Approve a pending card, optionally replacing its payload."""
    connection = init_connection(db_path or settings.db_path)
    try:
        row = connection.execute("SELECT * FROM approval_queue WHERE action_id=?", (action_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown action id: {action_id}")
        if row["status"] != "awaiting_approval":
            raise ValueError(f"Action {action_id} is {row['status']}, not awaiting approval")
        if edited_payload is None:
            connection.execute("UPDATE approval_queue SET status='approved',resolved_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE action_id=?", (action_id,))
        else:
            connection.execute("UPDATE approval_queue SET status='approved',payload_json=?,resolved_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE action_id=?", (json.dumps(edited_payload), action_id))
        connection.commit()
        return {"action_id": action_id, "status": "approved"}
    finally:
        connection.close()


def reject(action_id: int, db_path: str | Path | None = None) -> dict:
    """Reject a pending approval card."""
    connection = init_connection(db_path or settings.db_path)
    try:
        row = connection.execute("SELECT status FROM approval_queue WHERE action_id=?", (action_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown action id: {action_id}")
        if row["status"] != "awaiting_approval":
            raise ValueError(f"Action {action_id} is {row['status']}, not awaiting approval")
        connection.execute("UPDATE approval_queue SET status='rejected',resolved_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE action_id=?", (action_id,))
        connection.commit()
        return {"action_id": action_id, "status": "rejected"}
    finally:
        connection.close()
