"""Keyword-based document type and course-code detection for uploads."""

from __future__ import annotations

import re
from pathlib import Path

_TYPE_WEIGHTS: dict[str, tuple[tuple[str, int], ...]] = {
    "class_timetable": (
        (r"\bclass\s+timetable\b", 5),
        (r"\btime\s*table\b", 5),
        (r"\btimetable\b", 4),
        (r"\beffective:\s*[^\n]+\bto\b", 2),
        (r"\blecture\b", 1),
        (r"\blab\b", 1),
    ),
    "academic_calendar": (
        (r"\bacademic\s+calendar\b", 6),
        (r"\bcalendar\b", 4),
        (r"\blist\s+of\s+holidays\b", 4),
        (r"\bimportant\s+dates\b", 4),
        (r"\bholiday\b", 2),
        (r"\bsemester\s+(?:begins|starts|ends)\b", 2),
        (r"\b(?:mid|end)[- ]?sem\w*\b", 2),
    ),
    "assignment_pdf": (
        (r"\bassignment\s*\d*\b", 3),
        (r"\bhomework\b", 4),
        (r"\bdue\s+date\b", 3),
        (r"\bsubmission\b", 2),
        (r"\bsubmit\b", 1),
        (r"\bgrading\s+rubric\b", 2),
    ),
    "course_plan": (
        (r"\bcourse\s+syllabus\b", 6),
        (r"\bsyllabus\b", 5),
        (r"\bcourse\s+plan\b", 4),
        (r"\bcourse\s+outline\b", 4),
        (r"\bcourse\s+overview\b", 3),
        (r"\bgrading\s+policy\b", 3),
        (r"\brequired\s+textbook\b", 2),
    ),
    "handbook": (
        (r"\bstudent\s+handbook\b", 6),
        (r"\bhandbook\b", 5),
        (r"\bordinance\b", 4),
        (r"\bacademic\s+regulations?\b", 4),
        (r"\bcode\s+of\s+conduct\b", 3),
    ),
    "profile": (
        (r"\bstudent\s+profile\b", 6),
        (r"\bprofile\s+form\b", 5),
        (r"\bpersonal\s+details\b", 4),
        (r"\broll\s+number\b", 4),
        (r"\bregistration\s+number\b", 4),
        (r"\bdate\s+of\s+birth\b", 3),
    ),
    "grade_card": (
        (r"\bgrade\s+card\b", 6),
        (r"\bmarks?\s*sheet\b", 5),
        (r"\btranscript\b", 5),
        (r"\bsemester\s+grade\b", 3),
    ),
}
_FILENAME_HINTS = (
    ("class_timetable", ("timetable", "time-table", "time_table")),
    ("academic_calendar", ("calendar",)),
    ("assignment_pdf", ("assignment", "homework")),
    ("course_plan", ("syllabus", "course-plan", "course_plan")),
    ("handbook", ("handbook", "ordinance")),
    ("profile", ("profile",)),
    ("grade_card", ("grade-card", "grade_card", "marksheet", "transcript")),
)
_COURSE_CODE = re.compile(r"\b([A-Za-z]{2,4})[\s-]?(\d{3,4})\b")
_NON_COURSE_PREFIXES = frozenset(
    "room hall lab block floor page roll door flat unit hostel bus route seat regd".split()
)


def classify_document_type(text: str, filename: str = "") -> str:
    """Return the most likely supported document type using keyword weights."""
    name = Path(filename or "").name.casefold()
    for doc_type, hints in _FILENAME_HINTS:
        if any(hint in name for hint in hints):
            return doc_type
    haystack = (text or "").casefold()
    if not haystack:
        return "other"
    head = haystack[:2000]
    scores: dict[str, int] = {}
    for doc_type, patterns in _TYPE_WEIGHTS.items():
        score = 0
        for pattern, weight in patterns:
            score += weight * len(re.findall(pattern, haystack))
            score += weight * len(re.findall(pattern, head))
        scores[doc_type] = score
    best_type, best_score = max(scores.items(), key=lambda item: item[1])
    return best_type if best_score > 0 else "other"


def extract_course_code(text: str, filename: str = "") -> str | None:
    """Extract a compact course code such as CS301 from the filename or text."""
    name = Path(filename or "").name
    candidates = [name, text or ""]
    for candidate in candidates:
        for match in _COURSE_CODE.finditer(candidate):
            if match.group(1).casefold() in _NON_COURSE_PREFIXES:
                continue
            return f"{match.group(1).upper()}{match.group(2)}"
    return None


def read_document_text(path: str | Path) -> str:
    """Read selectable text from a PDF or DOCX without invoking the extractor."""
    target = Path(path)
    if target.suffix.lower() == ".pdf":
        try:
            import fitz

            with fitz.open(target) as document:
                return "\n".join(page.get_text("text") for page in document)
        except Exception:
            return ""
    if target.suffix.lower() == ".docx":
        try:
            from docx import Document

            document = Document(target)
            return "\n".join(paragraph.text for paragraph in document.paragraphs)
        except Exception:
            return ""
    return ""


def detect_document_metadata(path: str | Path, filename: str | None = None) -> tuple[str, str | None]:
    """Return auto-detected document type and course code for a file."""
    text = read_document_text(path)
    display_name = filename or Path(path).name
    return classify_document_type(text, display_name), extract_course_code(text, display_name)
