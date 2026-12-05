"""Deterministic timetable row parsing shared by the document pipeline."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_WEEKDAY_LOOKUP = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_TIME_TOKEN = re.compile(r"(?P<hour>\d{1,2})[.:](?P<minute>\d{2})(?:\s*(?P<meridiem>a\.?m\.?|p\.?m\.?))?", re.IGNORECASE)
_RANGE_SPLIT = re.compile(r"\s*(?:-|–|—|\bto\b|\buntil\b)\s*", re.IGNORECASE)
_NO_CLASS_EVENT = re.compile(r"reading\s*day|no\s+class|holiday|break|vacation|closed|day\s*off", re.IGNORECASE)
_EFFECTIVE = re.compile(
    r"effective\s*:?\s*([A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})\s*(?:-|–|—|to|until)\s*([A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})",
    re.IGNORECASE,
)
_TEXT_ROW = re.compile(
    r"^(?P<day>mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:rs?|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b\s*"
    r"(?P<time>\d{1,2}[.:]\d{2}(?:\s*(?:a\.?m\.?|p\.?m\.?))?\s*(?:-|–|—|to)\s*\d{1,2}[.:]\d{2}(?:\s*(?:a\.?m\.?|p\.?m\.?))?)\s*"
    r"(?P<rest>.+)$",
    re.IGNORECASE,
)

HEADER_ALIASES = {
    "day": "weekday", "weekday": "weekday", "days": "weekday",
    "time": "time", "timing": "time", "timings": "time", "slot": "time", "timingslot": "time",
    "coursecode": "course_code", "code": "course_code", "subjectcode": "course_code",
    "coursename": "course_name", "course": "course_name", "subject": "course_name", "title": "course_name",
    "subjectname": "course_name",
    "type": "slot_type", "slottype": "slot_type", "classtype": "slot_type", "category": "slot_type",
    "room": "room", "venue": "room", "location": "room", "classroom": "room",
    "instructor": "instructor", "faculty": "instructor", "teacher": "instructor",
    "taughtby": "instructor", "professor": "instructor", "ta": "instructor",
    "notes": "notes", "note": "notes", "remarks": "notes",
}
_TYPE_ALIASES = {
    "lecture": "lecture", "lec": "lecture", "theory": "lecture", "class": "lecture",
    "lab": "lab", "laboratory": "lab", "practical": "lab", "practicum": "lab",
    "tutorial": "tutorial", "tut": "tutorial", "recitation": "tutorial",
}


def clean_cell(value: Any) -> str:
    """Collapse whitespace and line breaks inside one PDF table cell."""
    return re.sub(r"\s+", " ", str(value or "").replace("\n", " ")).strip()


def parse_weekday(value: Any) -> int | None:
    """Map a weekday name or abbreviation to Monday=0 … Sunday=6."""
    text = re.sub(r"[^a-z]", "", str(value or "").lower())
    return _WEEKDAY_LOOKUP.get(text)


def _clock(text: str) -> tuple[int, int, str | None] | None:
    match = _TIME_TOKEN.search(text)
    if not match:
        return None
    hour, minute = int(match.group("hour")), int(match.group("minute"))
    if hour > 23 or minute > 59:
        return None
    meridiem = (match.group("meridiem") or "").replace(".", "").lower() or None
    return hour, minute, meridiem


def _to_24(hour: int, meridiem: str) -> int:
    if meridiem == "am":
        return 0 if hour == 12 else hour
    return 12 if hour == 12 else hour + 12


def _format(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def parse_time_range(value: Any) -> tuple[str | None, str | None, str | None]:
    """Return normalized HH:MM start/end or a reason when a row is ambiguous."""
    text = clean_cell(value)
    if not text:
        return None, None, "missing time"
    parts = _RANGE_SPLIT.split(text, maxsplit=1)
    if len(parts) != 2:
        return None, None, "expected a start and end time"
    left, right = _clock(parts[0]), _clock(parts[1])
    if left is None or right is None:
        return None, None, "could not read the time"
    left_marker, right_marker = left[2], right[2]
    if bool(left_marker) != bool(right_marker):
        return None, None, "ambiguous AM/PM"
    if left_marker and right_marker:
        start_hour, end_hour = _to_24(left[0], left_marker), _to_24(right[0], right_marker)
    else:
        if left[0] <= 12 and right[0] <= 12 and left[0] != 0 and right[0] != 0:
            return None, None, "ambiguous AM/PM"
        start_hour, end_hour = left[0], right[0]
    return _format(start_hour, left[1]), _format(end_hour, right[1]), None


def _parse_date_words(value: str) -> date | None:
    match = re.search(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", value)
    if not match:
        return None
    month = _MONTHS.get(match.group(1).lower())
    if month is None:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(2)))
    except ValueError:
        return None


def parse_effective_dates(text: str | None) -> tuple[str | None, str | None]:
    """Read an explicit 'Effective: <date> to <date>' line, never inventing dates."""
    match = _EFFECTIVE.search(text or "")
    if not match:
        return None, None
    start, end = _parse_date_words(match.group(1)), _parse_date_words(match.group(2))
    if start is None or end is None or end < start:
        return None, None
    return start.isoformat(), end.isoformat()


def _header_map(row: list[Any]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = re.sub(r"[^a-z0-9]", "", str(cell or "").lower())
        field = HEADER_ALIASES.get(key)
        if field and field not in mapping:
            mapping[field] = index
    return mapping


def _cell(cells: list[str], mapping: dict[str, int], field: str) -> str:
    index = mapping.get(field)
    return cells[index] if index is not None and index < len(cells) else ""


def _slot_type(value: str) -> str:
    return _TYPE_ALIASES.get(re.sub(r"[^a-z]", "", value.lower()), "other")


def _make_slot(
    *, weekday: int, start: str, end: str, code: str, name: str, slot_type: str,
    room: str, instructor: str, notes: str, page: int, source_text: str,
) -> dict:
    return {
        "weekday": weekday,
        "start_time": start,
        "end_time": end,
        "course_code": code,
        "course_name": name or None,
        "slot_type": slot_type,
        "room": room or None,
        "instructor": instructor or None,
        "notes": notes or None,
        "page": page,
        "source_text": source_text,
    }


def _split_code_and_name(value: str) -> tuple[str, str]:
    match = re.match(r"([A-Za-z]{2,}\s*-?\s*\d{2,}[A-Za-z]?)\b\s*(.*)$", value.strip())
    if match:
        return re.sub(r"\s+", "", match.group(1)), match.group(2).strip(" -–—")
    return "", value.strip()


def _parse_table(table: list[list[Any]], page: int) -> tuple[list[dict], list[dict], list[str]]:
    slots: list[dict] = []
    unparsed: list[dict] = []
    warnings: list[str] = []
    header_index = -1
    mapping: dict[str, int] = {}
    for index, row in enumerate(table[:6]):
        candidate = _header_map(row)
        if "weekday" in candidate and "time" in candidate and ("course_code" in candidate or "course_name" in candidate):
            header_index, mapping = index, candidate
            break
    if header_index < 0:
        return slots, unparsed, warnings
    for row in table[header_index + 1:]:
        cells = [clean_cell(cell) for cell in row]
        if not any(cells):
            continue
        source_text = " | ".join(cell for cell in cells if cell)
        day_raw = _cell(cells, mapping, "weekday")
        time_raw = _cell(cells, mapping, "time")
        if not day_raw and not time_raw:
            continue
        weekday = parse_weekday(day_raw)
        start, end, time_reason = parse_time_range(time_raw)
        code = _cell(cells, mapping, "course_code")
        name = _cell(cells, mapping, "course_name")
        if not code and name:
            code, name = _split_code_and_name(name)
        missing: list[str] = []
        if weekday is None:
            missing.append("missing or invalid weekday")
        if start is None:
            missing.append(time_reason or "missing or invalid time")
        if not code and not name:
            missing.append("missing course code and name")
        if missing:
            unparsed.append({
                "weekday": weekday, "start_time": start, "end_time": end, "course_code": code or None,
                "course_name": name or None, "page": page, "source_text": source_text,
                "reason": "; ".join(missing),
            })
            continue
        if end <= start:
            warnings.append(f"End time is not after start time for {day_raw} {start}-{end} {code}.")
        if not _cell(cells, mapping, "room"):
            warnings.append(f"Missing room for {day_raw} {start}-{end} {code}.")
        slots.append(_make_slot(
            weekday=weekday, start=start, end=end, code=code, name=name,
            slot_type=_slot_type(_cell(cells, mapping, "slot_type")),
            room=_cell(cells, mapping, "room"), instructor=_cell(cells, mapping, "instructor"),
            notes=_cell(cells, mapping, "notes"), page=page, source_text=source_text,
        ))
    return slots, unparsed, warnings


def _parse_text(raw_text: str) -> tuple[list[dict], list[dict]]:
    slots: list[dict] = []
    unparsed: list[dict] = []
    for page, chunk in enumerate((raw_text or "").split("\f"), start=1):
        for line in chunk.splitlines():
            text = clean_cell(line)
            if not text:
                continue
            match = _TEXT_ROW.match(text)
            if not match:
                continue
            start, end, reason = parse_time_range(match.group("time"))
            weekday = parse_weekday(match.group("day"))
            code, name = _split_code_and_name(match.group("rest"))
            if weekday is None or start is None or not code:
                unparsed.append({
                    "weekday": weekday, "start_time": start, "end_time": end, "course_code": code or None,
                    "course_name": name or None, "page": page, "source_text": text,
                    "reason": reason or "could not map weekday, time and course code",
                })
                continue
            slots.append(_make_slot(
                weekday=weekday, start=start, end=end, code=code, name=name, slot_type="other",
                room="", instructor="", notes="", page=page, source_text=text,
            ))
    return slots, unparsed


def holiday_slot_warnings(
    effective_start: str | None,
    effective_end: str | None,
    slots: list[dict],
    events: list[dict],
) -> list[str]:
    """Warn (without blocking) when timetable slots fall on committed no-class days."""
    if not effective_start or not effective_end or not slots or not events:
        return []
    try:
        start, end = date.fromisoformat(effective_start), date.fromisoformat(effective_end)
    except ValueError:
        return []
    if end < start:
        return []
    no_class_days: dict[date, str] = {}
    for event in events:
        event_type = str(event.get("event_type") or "")
        title = str(event.get("title") or "")
        if event_type != "holiday" and not _NO_CLASS_EVENT.search(f"{event_type} {title}"):
            continue
        try:
            event_start = date.fromisoformat(str(event.get("start_at") or "")[:10])
            event_end = date.fromisoformat(str(event.get("end_at") or "")[:10])
        except ValueError:
            continue
        current = max(start, event_start)
        last = min(end, event_end)
        while current <= last:
            no_class_days.setdefault(current, title or "no-class day")
            current += timedelta(days=1)
    if not no_class_days:
        return []
    by_weekday: dict[int, list[str]] = {}
    for slot in slots:
        code = str(slot.get("course_code") or slot.get("course_name") or "A class")
        by_weekday.setdefault(int(slot["weekday"]), [])
        if code not in by_weekday[int(slot["weekday"])]:
            by_weekday[int(slot["weekday"])].append(code)
    warnings = []
    for day, reason in sorted(no_class_days.items()):
        codes = by_weekday.get(day.weekday()) or []
        if codes:
            warnings.append(f"{', '.join(codes)} falls on {day.isoformat()} ({reason}); this is a no-class day.")
    return warnings[:10]


def validate_slots(slots: list[dict]) -> list[str]:
    """Return non-fatal warnings for overlapping or incomplete slots."""
    warnings: list[str] = []
    by_day: dict[int, list[dict]] = {}
    for slot in slots:
        by_day.setdefault(int(slot["weekday"]), []).append(slot)
        if slot.get("end_time") and slot.get("start_time") and slot["end_time"] <= slot["start_time"]:
            warnings.append(f"End time is not after start time for {slot.get('course_code')} on {WEEKDAYS[int(slot['weekday'])]}.")
        if not slot.get("course_code") and not slot.get("course_name"):
            warnings.append("A slot is missing both course code and course name.")
        if not slot.get("room"):
            warnings.append(f"Missing room for {slot.get('course_code') or slot.get('course_name')} on {WEEKDAYS[int(slot['weekday'])]}.")
    for day, day_slots in by_day.items():
        ordered = sorted(day_slots, key=lambda item: item["start_time"])
        for previous, current in zip(ordered, ordered[1:]):
            if current["start_time"] < previous["end_time"]:
                warnings.append(
                    f"Overlapping slots on {WEEKDAYS[day]}: {previous.get('course_code')} "
                    f"{previous['start_time']}-{previous['end_time']} and {current.get('course_code')} "
                    f"{current['start_time']}-{current['end_time']}."
                )
    return warnings


def parse_timetable_document(document: Any) -> dict:
    """Extract slots, effective dates and unparsed candidates from a pipeline result."""
    slots: list[dict] = []
    unparsed: list[dict] = []
    warnings: list[str] = []
    for page, table in enumerate(document.tables or [], start=1):
        table_slots, table_unparsed, table_warnings = _parse_table(table, page)
        slots.extend(table_slots)
        unparsed.extend(table_unparsed)
        warnings.extend(table_warnings)
    if not slots and document.raw_text:
        text_slots, text_unparsed = _parse_text(document.raw_text)
        slots.extend(text_slots)
        unparsed.extend(text_unparsed)
        if text_slots:
            warnings.append("No ruled table was detected; slots were read from text lines.")
    warnings.extend(validate_slots(slots))
    effective_start, effective_end = parse_effective_dates(document.raw_text)
    if effective_start is None or effective_end is None:
        warnings.append("Effective dates were not found in the PDF. Set them during review.")
    return {
        "slots": slots,
        "unparsed": unparsed,
        "warnings": warnings,
        "effective_start": effective_start,
        "effective_end": effective_end,
    }
