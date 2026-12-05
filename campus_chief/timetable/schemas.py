"""Pydantic schemas for timetable slots and commit requests."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SlotType = Literal["lecture", "lab", "tutorial", "other"]


class TimetableSlot(BaseModel):
    """One weekly timetable slot."""

    weekday: int = Field(ge=0, le=6)
    start_time: str
    end_time: str
    course_code: str
    course_name: str | None = None
    slot_type: SlotType = "other"
    room: str | None = None
    instructor: str | None = None
    notes: str | None = None
    page: int | None = None
    source_text: str | None = None


class TimetableCommitRequest(BaseModel):
    """Edited timetable metadata and slots approved by the user."""

    timetable_id: int
    name: str | None = None
    term_label: str | None = None
    effective_start: str | None = None
    effective_end: str | None = None
    slots: list[TimetableSlot]
