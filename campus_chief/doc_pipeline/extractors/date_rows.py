"""Generic deterministic extraction for date-bearing text and table rows."""

from __future__ import annotations

import re
from datetime import date

from campus_chief.timeutil import now_ist

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
          "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12}
MONTH_PATTERN = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE_PATTERN = rf"(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH_PATTERN}(?:\s+\d{{2,4}})?|{MONTH_PATTERN}\s+\d{{1,2}}(?!\d)(?:,?\s+\d{{2,4}})?)"
DATE_RE = re.compile(DATE_PATTERN, re.IGNORECASE)
RANGE_RE = re.compile(rf"(?P<left>{DATE_PATTERN}|\d{{1,2}})\s*(?:-|–|—|to|through|until)\s*(?P<right>{DATE_PATTERN})", re.IGNORECASE)


def _year_for(month: int, hint: str | None) -> int:
    match = re.search(r"(\d{4})\s*[-/]\s*(\d{2,4})", hint or "")
    if not match:
        return now_ist().year
    first = int(match.group(1))
    raw = match.group(2)
    second = int(raw) if len(raw) == 4 else (first // 100) * 100 + int(raw)
    if second < first:
        second += 100
    # NITC monsoon calendars begin in July; treat July through December as the
    # first calendar year when an academic-year hint omits the year per date.
    return first if month >= 7 else second


def _one_date(value: str, hint: str | None, inherited_month: int | None = None) -> date | None:
    value = value.strip().replace(",", "")
    value = re.sub(r"^(\d{1,2})(?:st|nd|rd|th)\b", r"\1", value, flags=re.IGNORECASE)
    iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", value)
    if iso:
        try:
            return date(*(int(part) for part in iso.groups()))
        except ValueError:
            return None
    numeric = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", value)
    if numeric:
        try:
            # Campus calendars commonly use day.month.year notation.
            return date(int(numeric.group(3)), int(numeric.group(2)), int(numeric.group(1)))
        except ValueError:
            return None
    month_match = re.search(MONTH_PATTERN, value, re.IGNORECASE)
    if month_match:
        name = month_match.group(0).lower()
        month = MONTHS.get("sept" if name.startswith("sept") else name[:3])
        day_match = re.search(r"\d{1,2}", value)
        year_match = re.search(r"\b(\d{4})\b", value)
        if not day_match or month is None:
            return None
        year = int(year_match.group(1)) if year_match else _year_for(month, hint)
    elif inherited_month and re.fullmatch(r"\d{1,2}", value):
        month, day = inherited_month, int(value)
        try:
            return date(_year_for(month, hint), month, day)
        except ValueError:
            return None
    else:
        return None
    try:
        return date(year, month, int(day_match.group(0)))
    except ValueError:
        return None


def _date_span(line: str, hint: str | None) -> tuple[date, date] | None:
    match = RANGE_RE.search(line)
    if match:
        right = _one_date(match.group("right"), hint)
        left = _one_date(match.group("left"), hint, right.month if right else None)
        return (left, right) if left and right and right >= left else None
    found = DATE_RE.search(line)
    parsed = _one_date(found.group(0), hint) if found else None
    return (parsed, parsed) if parsed else None


def extract_date_rows(text: str, academic_year_hint: str | None = None) -> list[dict]:
    """Return date-bearing row candidates without assigning document semantics."""
    result = []
    seen: set[tuple[str, date, date]] = set()
    for page_no, page in enumerate(text.split("\f"), start=1):
        for raw_line in page.splitlines():
            line = raw_line.strip().strip("| ")
            if not line or re.fullmatch(r"[-|\s]+", line):
                continue
            span = _date_span(line, academic_year_hint)
            if not span:
                continue
            start, end = span
            date_match = RANGE_RE.search(line) or DATE_RE.search(line)
            title = line[:date_match.start()].strip(" .,:;|-\t") + " " + line[date_match.end():].strip(" .,:;|-\t")
            title = re.sub(r"\s*\|\s*", " — ", title).strip(" .,:;—:-")
            title = re.sub(r"\b(?:on|from|during)$", "", title, flags=re.IGNORECASE).strip(" .,:;—:-")
            title = re.sub(r"^\d+\s*[.)]?\s*", "", title)
            title = title.strip(" .,:;—:-")
            title = re.sub(r"\s+", " ", title)
            if not title or title.casefold() in {"event", "date", "dates", "event — dates"}:
                continue
            key = (title.casefold(), start, end)
            if key in seen:
                continue
            seen.add(key)
            result.append({"title": title[:240], "start_date": start.isoformat(), "end_date": end.isoformat(),
                           "all_day": True, "original_label": line[:500], "source_page": page_no,
                           "confidence": 0.85, "evidence": line[:500]})
    return result
