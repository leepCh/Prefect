"""Knowledge retrieval and grounded chat service."""

import json
import logging
import os
import re

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.llm.registry import get_llm
from campus_chief.services.profile import get_student_profile
from db.db import init_connection

log = logging.getLogger(__name__)

FALLBACK_ANSWER = "I couldn't find that in your records."
SYSTEM_PROMPT = (
    "You are a friendly, conversational campus assistant. Answer factual campus questions "
    "ONLY with claims supported by the provided context. Never fill gaps with general "
    "knowledge or invented details. If the context does not support an answer, say so "
    "briefly and warmly. The context may include documents, calendar events, deadlines, "
    "the active timetable, and local profile fields. Synthesize a direct answer and never "
    "dump raw rows or the context itself. Prefer the user's documents for assignment, "
    "syllabus, handbook, and profile facts. Include citations in square brackets exactly "
    "as shown in the context for every factual claim. Keep the tone natural and relaxed. "
    "For small talk, be warm. If the user seems distressed, respond with empathy and "
    "suggest campus counselling or emergency help when appropriate."
)
CASUAL_REPLIES = {
    "hi": "Hey bro! What’s up? I’m here if you want to chat or ask about campus stuff.",
    "hello": "Hey! How’s it going? Want to chat, or look something up from your campus info?",
    "hey": "Hey bro! What’s up?",
    "how are you": "Doing good, thanks for asking! What’s on your mind?",
    "thanks": "Anytime, bro!",
    "thank you": "You’re welcome!",
    "bye": "See you, bro! Take care.",
}
_SERIOUS_TERMS = (
    "suicid", "kill myself", "kill me", "end my life", "self harm", "self-harm",
    "hurt myself", "dont want to live", "don't want to live", "no reason to live",
)
_EMOTIONAL_TERMS = (
    "sad", "unhappy", "depressed", "depressing", "anxious", "anxiety", "stressed",
    "stress", "overwhelmed", "lonely", "alone", "crying", "cry", "feeling down",
    "bad day", "hopeless", "not okay", "not ok", "feeling low", "i am low",
)
_PROFILE_FIELDS = (
    (("roll", "registration number"), "roll_number", "roll number"),
    (("full name", "my name", "who am i"), "full_name", "name"),
    (("college email", "nitc email"), "college_email", "college email"),
    (("personal email", "alternate email"), "personal_email", "alternate email"),
    (("email",), "college_email", "college email"),
    (("branch", "department"), "branch", "branch / department"),
    (("semester",), "current_semester", "current semester"),
    (("mobile", "phone"), "mobile_number", "mobile number"),
    (("advisor",), "faculty_advisor", "faculty advisor"),
)
_STOPWORDS = frozenset(
    "a an the is are am was were be been being of to in on for and or what when where "
    "how who which why do does did i my me we you your it its this that these those with "
    "at by from as if then than so about into over after before".split()
)
_WEAK_RECORD_TERMS = frozenset(
    "class classes date dates deadline deadlines due exam exams late time today tomorrow".split()
)


def _normalize(message: str) -> str:
    """Normalize a short message for rule-based matching."""
    return " ".join(message.casefold().replace("'", "").strip().rstrip("!?. ,").split())


def _casual_reply(message: str) -> str | None:
    """Handle simple social turns without treating them as campus fact questions."""
    text = _normalize(message)
    if text in CASUAL_REPLIES:
        return CASUAL_REPLIES[text]
    if text in {"hi bro", "hello bro", "hey bro", "yo", "sup", "whats up", "what is up"}:
        return "Hey bro! I’m here. What’s on your mind?"
    if text in {"im good", "i am good", "good", "not much", "nothing much"}:
        return "Nice! Want to chat, or is there anything you want help with?"
    return None


def _emotional_reply(message: str) -> str | None:
    """Respond to emotional messages with empathy, without academic steering."""
    text = f" {_normalize(message)} "
    if any(term in text for term in _SERIOUS_TERMS):
        return (
            "I’m really sorry you’re going through this. Please reach out to campus counselling, "
            "a trusted person, or local emergency services right now if you are in immediate danger. "
            "You deserve support, and you don’t have to handle this alone."
        )
    if any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) for term in _EMOTIONAL_TERMS):
        return (
            "I’m sorry you’re feeling that way — that sounds really heavy. I’m here to listen if you "
            "want to talk about it."
        )
    return None


def _profile_request(message: str):
    """Return the requested profile field tuple, or None when this is not a profile question."""
    text = " ".join(message.casefold().replace("'", "").split())
    cues = ("my ", " me ", "profile", "student details", "user details")
    if not any(cue in f" {text} " for cue in cues):
        return None
    requested = next((item for item in _PROFILE_FIELDS if any(term in text for term in item[0])), None)
    if requested is not None:
        return requested
    if any(term in text for term in ("profile", "student details", "user details")):
        return ("profile", None, "profile")
    return None


def _profile_value(profile: dict, key: str):
    """Read a profile value from either a column or the additional facts map."""
    if key in profile:
        return profile.get(key)
    return (profile.get("additional_facts") or {}).get(key)


def _answer_profile_question(message: str) -> dict | None:
    """Answer directly only when the local User Details profile already has the value."""
    requested = _profile_request(message)
    if requested is None:
        return None
    profile = get_student_profile()
    if not profile.get("exists"):
        return None
    _, key, label = requested
    if key is None:
        labels = (("Name", "full_name"), ("Roll number", "roll_number"), ("College email", "college_email"),
                  ("Branch", "branch"), ("Current semester", "current_semester"))
        lines = [f"{name}: {profile.get(field)}" for name, field in labels if profile.get(field) not in (None, "")]
        if lines:
            return {"answer": "\n".join(lines), "citations": [], "route": "profile"}
        return None
    value = _profile_value(profile, key)
    if value in (None, ""):
        return None
    return {"answer": f"Your {label} is {value}.", "citations": [], "route": "profile"}


def _profile_missing_answer(message: str) -> str:
    """Explain that a requested personal fact was not found in either evidence source."""
    requested = _profile_request(message)
    label = requested[2] if requested and requested[2] else "details"
    return (
        f"I couldn't find your {label} in your User Details profile or your indexed documents. "
        "Add it on the User Details page, or upload a document that contains it."
    )


def _twelve_hour(value: str) -> str:
    """Format HH:MM as a friendly 12-hour time."""
    hour, minute = (int(part) for part in value.split(":"))
    suffix = "AM" if hour < 12 else "PM"
    hour = hour % 12 or 12
    return f"{hour}:{minute:02d} {suffix}"


def _query_terms(message: str) -> list[str]:
    """Return meaningful lowercase query terms for record filtering."""
    terms = [term for term in re.findall(r"[a-z0-9]+", message.casefold()) if term not in _STOPWORDS]
    return [term for term in terms if len(term) > 1 or term.isdigit()]


def _term_matches(term: str, token: str) -> bool:
    """Match simple plurals and inflections conservatively."""
    if term == token:
        return True
    stem = min(4, len(term), len(token))
    return stem >= 3 and term[:stem] == token[:stem]


def _is_relevant(text: str, terms: list[str]) -> bool:
    """Return whether a record matches at least one distinctive query term."""
    tokens = set(re.findall(r"[a-z0-9]+", (text or "").casefold()))
    matched = {term for term in terms if any(_term_matches(term, token) for token in tokens)}
    if not matched:
        return False
    if len(matched) >= 2:
        return True
    term = next(iter(matched))
    return len(term) >= 5 and term not in _WEAK_RECORD_TERMS


def _schedule_context(message: str, terms: list[str], citations: list[str], facts: list[str]) -> None:
    """Append only relevant calendar events and deadlines to the context."""
    connection = init_connection(settings.db_path)
    try:
        event_rows = connection.execute(
            "SELECT event_id,title,event_type,start_at,end_at,attributes_json FROM calendar_events ORDER BY start_at"
        ).fetchall()
        deadline_rows = connection.execute(
            "SELECT deadline_id,title,course_code,due_at,status,summary FROM deadlines "
            "WHERE status IN ('pending','in_progress','needs_date') ORDER BY due_at"
        ).fetchall()
    finally:
        connection.close()
    selected_events = []
    for row in event_rows:
        attributes = {}
        try:
            attributes = json.loads(row["attributes_json"] or "{}")
        except (TypeError, ValueError):
            attributes = {}
        haystack = " ".join(str(part or "") for part in (
            row["title"], row["event_type"], attributes.get("notes"), attributes.get("original_label"),
            attributes.get("evidence"),
        ))
        if not _is_relevant(haystack, terms):
            continue
        selected_events.append(row)
        if len(selected_events) >= 5:
            break
    for event in selected_events:
        citation = f"calendar_events #{event['event_id']}"
        citations.append(citation)
        facts.append(f"[{citation}] {event['title']} ({event['event_type']}): {event['start_at']} to {event['end_at']}")
    selected_deadlines = []
    for row in deadline_rows:
        haystack = " ".join(str(part or "") for part in (row["title"], row["course_code"], row["summary"]))
        if not _is_relevant(haystack, terms):
            continue
        selected_deadlines.append(row)
        if len(selected_deadlines) >= 5:
            break
    for deadline in selected_deadlines:
        citation = f"deadlines #{deadline['deadline_id']}"
        citations.append(citation)
        due = deadline["due_at"] or "needs a date"
        facts.append(f"[{citation}] {deadline['title']} ({deadline['status']}), due {due}")


def _timetable_context(message: str, citations: list[str], facts: list[str]) -> None:
    """Append only timetable slots that match an explicit class/schedule question."""
    from campus_chief.timetable.parsing import WEEKDAYS
    from campus_chief.timetable.repository import active_slots, get_active_timetable

    active = get_active_timetable()
    if not active:
        return
    text = message.casefold()
    weekday = next(
        (index for index, name in enumerate(WEEKDAYS)
         if re.search(rf"\b{name[:3].lower()}(?:{name[3:].lower()})?\b", text)),
        None,
    )
    course_words = [
        word for word in re.findall(r"[a-z]{4,}", text)
        if word not in {"what", "where", "when", "which", "have", "does", "with", "class", "classes",
                        "timetable", "schedule", "monday", "tuesday", "wednesday", "thursday", "friday",
                        "saturday", "sunday", "today", "tomorrow", "showing", "show"}
    ]
    type_filter = next((kind for kind in ("lab", "lecture", "tutorial") if kind in text), None)
    asks_schedule = weekday is not None or any(term in text for term in ("class", "classes", "timetable", "lecture", "lab", "tutorial"))
    if not asks_schedule:
        return
    slots = active_slots()
    if weekday is not None:
        slots = [slot for slot in slots if slot["weekday"] == weekday]
    if course_words:
        named = [
            slot for slot in slots
            if str(slot.get("course_code") or "").casefold() in text
            or str(slot.get("course_name") or "").casefold() in text
            or any(word in str(slot.get("course_name") or "").casefold() for word in course_words)
        ]
        if named:
            slots = named
    if type_filter:
        filtered = [slot for slot in slots if slot.get("slot_type") == type_filter]
        if filtered:
            slots = filtered
    if not slots:
        return
    citation = f"timetable #{active['id']}"
    citations.append(citation)
    for slot in slots[:10]:
        day = WEEKDAYS[int(slot["weekday"])]
        start, end = slot["start_time"], slot["end_time"]
        room = f", {slot['room']}" if slot.get("room") else ""
        name = f" {slot['course_name']}" if slot.get("course_name") else ""
        facts.append(
            f"[{citation}] {slot['course_code']}{name} ({slot.get('slot_type') or 'other'}): {day} "
            f"{start}-{end} ({_twelve_hour(start)}-{_twelve_hour(end)}){room}"
        )


def _build_context(message: str) -> tuple[str, list[str], list[str], dict]:
    """Collect document, event, deadline, and timetable evidence for a substantive question."""
    terms = _query_terms(message)
    found = search_knowledge_base(message, k=5)
    facts: list[str] = []
    citations: list[str] = []
    for item in found.get("results", []):
        citations.append(item["citation"])
        facts.append(f"[{item['citation']}] {item['text']}")
    _schedule_context(message, terms, citations, facts)
    _timetable_context(message, citations, facts)
    return "\n\n".join(facts), facts, list(dict.fromkeys(citations)), found


def _cited_only(answer: str, citations: list[str]) -> list[str]:
    """Keep only sources the generated answer actually references."""
    return [citation for citation in dict.fromkeys(citations) if citation in answer]


def answer_chat(message: str, course_code: str | None = None) -> dict:
    """Answer casual turns directly and route every substantive question through the LLM."""
    _ = course_code  # Kept for API compatibility; retrieval never hard-filters by course.
    casual = _casual_reply(message)
    if casual is not None:
        return {"answer": casual, "citations": [], "route": "conversation"}
    emotional = _emotional_reply(message)
    if emotional is not None:
        return {"answer": emotional, "citations": [], "route": "conversation"}
    personal_answer = _answer_profile_question(message)
    if personal_answer is not None:
        return personal_answer

    context, facts, citations, found = _build_context(message)
    if not facts:
        if _profile_request(message) is not None:
            return {"answer": _profile_missing_answer(message), "citations": [], "route": "profile", "fallback": found.get("fallback", False)}
        return {"answer": FALLBACK_ANSWER, "citations": [], "fallback": found.get("fallback", False), "route": "documents"}

    answer = get_llm().generate_text(
        SYSTEM_PROMPT,
        f"Context:\n{context}\n\nQuestion: {message}\n\nAnswer using only the context and cite sources in square brackets.",
        temperature=0,
    )
    if os.getenv("DEBUG_RETRIEVAL") == "1":
        log.warning("chat route=documents context_items=%d citations=%d", len(facts), len(citations))
    return {
        "answer": answer,
        "citations": _cited_only(answer, citations),
        "fallback": found.get("fallback", False),
        "route": "documents",
    }
