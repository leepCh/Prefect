"""Structured upload rejections shared by calendar and timetable routes."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


class UploadRejected(Exception):
    """A deterministic guard rejected an upload or commit."""

    def __init__(self, reason: str, message: str, details: dict[str, Any] | None = None) -> None:
        """Store the machine reason, human message and optional evidence."""
        self.reason = reason
        self.message = message
        self.details = details or {}
        super().__init__(message)


def rejection_response(reason: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    """Build the documented HTTP 409 rejection body."""
    return JSONResponse(
        status_code=409,
        content={"status": "rejected", "reason": reason, "message": message, "details": details or {}},
    )


def response_for(exc: UploadRejected) -> JSONResponse:
    """Convert a caught guard exception to its HTTP response."""
    return rejection_response(exc.reason, exc.message, exc.details)
