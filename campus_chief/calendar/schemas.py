"""Pydantic schemas for calendar event drafts."""

from typing import Literal
from pydantic import BaseModel, Field


class CalendarEventDraft(BaseModel):
    """A date-part-only event proposed from a calendar PDF."""
    title: str
    event_type: Literal["exam_window", "holiday", "timetable_override", "fest", "class", "other"]
    start_date: str
    end_date: str
    start_time: str | None = None
    end_time: str | None = None
    all_day: bool = True
    override_day_of_week: str | None = None
    original_label: str | None = None
    source_page: int = Field(ge=1)
    confidence: float = Field(ge=0, le=1)
    evidence: str
    notes: str | None = None


class CalendarExtraction(BaseModel):
    """Structured collection of proposed events."""
    events: list[CalendarEventDraft]
