"""Normalization and safety checks for calendar event candidates."""

from __future__ import annotations

import re

_SEPARATOR_START = re.compile(r"^[\s/—]+")
_SEPARATOR_END = re.compile(r"[\s/—]+$")
_INNER_SEPARATOR = re.compile(r"\s+(?:[/—]+\s*)+")
_WHITESPACE = re.compile(r"\s+")


def normalize_title(title: str | None) -> str:
    """Remove stray table separators and collapse whitespace in a title."""
    text = str(title or "").strip()
    text = _SEPARATOR_START.sub("", text)
    text = _SEPARATOR_END.sub("", text)
    text = _INNER_SEPARATOR.sub(" ", text)
    return _WHITESPACE.sub(" ", text).strip()


def validate_event_candidate(candidate: dict) -> tuple[bool, str | None]:
    """Return whether a calendar candidate is safe to commit and why not."""
    title = normalize_title(candidate.get("title"))
    if not title:
        return False, "title is missing"
    if title.isdigit():
        return False, "title is only digits"
    if len(title) < 4:
        return False, "title is shorter than 4 characters"
    start_date = str(candidate.get("start_date") or "").strip()
    end_date = str(candidate.get("end_date") or "").strip()
    if not start_date or not end_date:
        return False, "date is missing"
    return True, None
