"""Document registry and extraction thresholds; add document types here."""

import re
from datetime import date

from .schema import Field


def _classify_event(title: str, notes: str | None = None) -> str:
    """Classify an event from its title and separately stored notes."""
    text = f"{title} {notes or ''}".casefold()
    if re.search(r"exam|assessment|mid[- ]?sem|end[- ]?sem|final examination|buffer day", text):
        return "exam_window"
    if re.search(r"reading\s*day|no\s+class|holiday|vacation|break|closed|day\s*off", text):
        return "holiday"
    if re.search(r"fest", text):
        return "fest"
    if re.search(r"timetable|\btt\b", text):
        return "timetable_override"
    if re.search(r"\bclass(?:es)?\b|lecture|lab|tutorial", text):
        return "class"
    return "other"


def _calendar_header_events(tables: list[list[list[str]]], academic_year_hint: str | None) -> list[dict]:
    """Read rows from tables that have explicit Date/Day/Event/Notes headers."""
    from .extractors.date_rows import _one_date

    weekdays = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    events: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for table in tables:
        header_index = None
        columns: dict[str, int] = {}
        for index, row in enumerate(table):
            names = {str(cell).strip().casefold(): column for column, cell in enumerate(row) if str(cell).strip()}
            if "date" in names and ("event" in names or "events" in names):
                columns = names
                header_index = index
                break
        if header_index is None:
            continue
        date_column = columns.get("date")
        event_column = columns.get("event", columns.get("events"))
        day_column = columns.get("day")
        notes_column = columns.get("notes")
        if date_column is None or event_column is None:
            continue
        for row in table[header_index + 1:]:
            cells = [re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row]
            if max(date_column, event_column) >= len(cells):
                continue
            parsed = _one_date(cells[date_column], academic_year_hint)
            title = re.sub(r"\s+", " ", cells[event_column]).strip(" .,:;|-")
            if parsed is None or not title or title.casefold() in {"event", "events"}:
                continue
            notes = cells[notes_column].strip(" .,:;|-") if notes_column is not None and notes_column < len(cells) else ""
            confidence = 0.9
            if day_column is not None and day_column < len(cells):
                day_name = cells[day_column].strip()[:3].casefold()
                if day_name in weekdays and weekdays[day_name] != parsed.weekday():
                    confidence = 0.6
            key = (title.casefold(), parsed.isoformat())
            if key in seen:
                continue
            seen.add(key)
            evidence = " | ".join(cell for cell in cells if cell)
            events.append({
                "title": title[:240],
                "start_date": parsed.isoformat(),
                "end_date": parsed.isoformat(),
                "start_time": None,
                "end_time": None,
                "all_day": True,
                "notes": notes or None,
                "event_type": _classify_event(title, notes),
                "original_label": evidence[:500],
                "source_page": 1,
                "confidence": confidence,
                "evidence": evidence[:500],
            })
    return events


def _normalize_calendar(document, academic_year_hint: str | None) -> None:
    """Add conservative calendar event candidates to the shared field contract."""
    from .extractors.date_rows import extract_date_rows
    raw_text = document.raw_text or ""
    grid_events = _calendar_month_grid(document.tables or [])
    header_events = _calendar_header_events(document.tables or [], academic_year_hint)
    if header_events:
        events = header_events
    elif document.tables:
        row_texts = []
        for table in document.tables:
            for row in table:
                if row and row[0].strip().casefold() in {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}:
                    continue
                clean_cells = [re.sub(r"\s+", " ", cell).strip() for cell in row if cell and cell.strip()]
                if clean_cells:
                    row_texts.append(" | ".join(clean_cells))
        table_text = "\n".join(row_texts)
        events = extract_date_rows(table_text, academic_year_hint)
        text_events = extract_date_rows(raw_text, academic_year_hint)
        events.extend(event for event in text_events if not re.match(r"\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\d{1,2}\b", event["original_label"], re.IGNORECASE))
        if not events and not grid_events:
            events = extract_date_rows(raw_text, academic_year_hint)
    else:
        events = extract_date_rows(raw_text, academic_year_hint)
    events.extend(grid_events)
    unique = {(event["title"].casefold(), event["start_date"], event["end_date"]): event for event in events}
    events = list(unique.values())
    if events:
        source = "table" if document.tables else "text"
        normalized = []
        for event in events:
            event_type = event.get("event_type")
            if not event_type or event_type == "other":
                event_type = _classify_event(event["title"], event.get("notes"))
            normalized.append({**event, "event_type": event_type, "confidence": event.get("confidence", 0.82)})
        document.fields.append(Field(name="events", value=normalized, confidence=0.82, source=source))
    else:
        relative = re.search(r"(?:first|second|third|fourth|last)\s+(?:week|sunday|monday|tuesday|wednesday|thursday|friday|saturday)", raw_text, re.IGNORECASE)
        if relative:
            document.warnings.append("This calendar gives relative dates (for example, 'Third Week of July'), not exact dates. Nothing can be added to the dated calendar until exact dates are available.")
        else:
            document.warnings.append("No exact event dates were found in the extracted text or tables. Check the extraction details below.")


def _calendar_month_grid(tables: list[list[list[str]]]) -> list[dict]:
    """Read day/event pairs from generic weekday-by-month calendar grids."""
    month_names = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
                   "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    candidates = []
    for table in tables:
        header = None
        for row_index, row in enumerate(table):
            groups = []
            for index in range(len(row) - 1):
                if row[index].strip().casefold() != "date":
                    continue
                match = re.fullmatch(r"([A-Za-z]{3})[- /](\d{2,4})", row[index + 1].strip())
                if match and match.group(1).casefold()[:3] in month_names:
                    year_value = int(match.group(2))
                    groups.append((index, index + 1, month_names[match.group(1).casefold()[:3]], year_value if year_value > 99 else 2000 + year_value))
            if len(groups) >= 3:
                header = (row_index, groups)
                break
        if not header:
            continue
        header_index, groups = header
        gathered: dict[tuple[str, str, int, int], set[int]] = {}
        evidence: dict[tuple[str, str, int, int], str] = {}
        for row in table[header_index + 1:]:
            if not row or row[0].strip().casefold() not in {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}:
                continue
            weekday = row[0].strip().title()
            for date_column, event_column, month, year in groups:
                if date_column >= len(row) or event_column >= len(row):
                    continue
                day_match = re.search(r"\b(\d{1,2})\b", row[date_column])
                if not day_match:
                    continue
                day = int(day_match.group(1))
                try:
                    date(year, month, day)
                except ValueError:
                    continue
                label = row[event_column]
                label = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4}\b", "", label)
                label = re.sub(r"^\s*\d+\s*(?:\n|$)", "", label)
                label = re.sub(r"^\s*\d+(?:st|nd|rd|th)\s*", "", label, flags=re.IGNORECASE)
                label = label.strip(" \n-–—")
                label = re.sub(r"\s+", " ", label)
                if not label or label.isdigit():
                    continue
                label = label[:240]
                if re.search(r"exam|assessment|mid[- ]sem|end[- ]?sem|buffer day", label, re.IGNORECASE):
                    event_type = "exam_window"
                elif re.search(r"timetable|\bTT\b", label, re.IGNORECASE):
                    event_type = "timetable_override"
                elif re.search(r"holiday|vacation|closed|jayanti|day off", label, re.IGNORECASE):
                    event_type = "holiday"
                elif re.search(r"festival|cultural|fest", label, re.IGNORECASE):
                    event_type = "fest"
                else:
                    event_type = "other"
                key = (label, event_type, month, year)
                gathered.setdefault(key, set()).add(day)
                evidence[key] = f"{weekday} {day} {month:02d} {year}: {label}"
        for (label, event_type, month, year), days in gathered.items():
            runs: list[list[int]] = []
            for day in sorted(days):
                if not runs or day > runs[-1][-1] + 1:
                    runs.append([day])
                else:
                    runs[-1].append(day)
            for run in runs:
                candidates.append({
                    "title": label,
                    "start_date": date(year, month, run[0]).isoformat(),
                    "end_date": date(year, month, run[-1]).isoformat(),
                    "start_time": None, "end_time": None, "all_day": True,
                    "override_day_of_week": "Friday" if "friday tt" in label.casefold() else None,
                    "original_label": label, "source_page": 1, "confidence": 0.88,
                    "evidence": evidence[(label, event_type, month, year)], "event_type": event_type,
                })
    return candidates

def _normalize_timetable(document, academic_year_hint: str | None) -> None:
    """Add timetable slots and effective dates to the shared field contract."""
    from ..timetable.parsing import parse_timetable_document

    parsed = parse_timetable_document(document)
    for warning in parsed["warnings"]:
        if warning not in document.warnings:
            document.warnings.append(warning)
    has_slots = bool(parsed["slots"])
    source = "table" if document.tables and has_slots else "text"
    document.fields.append(Field(name="slots", value=parsed["slots"], confidence=0.9 if has_slots else 0.0, source=source))
    document.fields.append(Field(
        name="timetable_meta",
        value={
            "effective_start": parsed["effective_start"],
            "effective_end": parsed["effective_end"],
            "unparsed": parsed["unparsed"],
        },
        confidence=0.9 if has_slots else 0.4,
        source=source,
    ))
    if not has_slots:
        document.warnings.append(
            "No timetable slots were found in the extracted tables or text. Check the extraction details or edit the file."
        )


DOC_TYPES = {
    "class_timetable": {
        "default_strategy": "table",
        "normalizer": _normalize_timetable,
        "keywords": ("class timetable", "timetable", "lecture", "lab", "weekday"),
    },
    "academic_calendar": {
        "default_strategy": "table",
        "normalizer": _normalize_calendar,
        # General calendar vocabularies, not institution-specific dates.
        "keywords": ("academic calendar", "exam", "holiday", "timetable", "instructional day"),
    },
    "invoice": {"default_strategy": "table", "keywords": ("invoice", "invoice number", "amount due", "total due")},
    "form": {"default_strategy": "form", "keywords": ("application form", "name:", "date of birth")},
    "contract": {"default_strategy": "text_regex", "keywords": ("agreement", "contract", "whereas")},
}

COMMON_REGEX_RULES = [
    ("email", r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"),
    ("date", r"\b(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b"),
    ("amount", r"(?:₹|INR|USD|\$)\s?[\d,]+(?:\.\d{2})?"),
]

ROUTER_MODEL = "openai/gpt-oss-20b"
LOW_CONFIDENCE = 0.60
