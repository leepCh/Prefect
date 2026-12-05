"""Knowledge retrieval and grounded chat service."""

import re

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.llm.registry import get_llm
from campus_chief.services.profile import get_student_profile
from campus_chief.timeutil import now_ist
from db.db import get_connection

DATE_TERMS = ("schedule", "calendar", "class", "timetable", "deadline", "due", "exam", "holiday")
CASUAL_REPLIES = {
    "hi": "Hey bro! What’s up? I’m here if you want to chat or ask about campus stuff.",
    "hello": "Hey! How’s it going? Want to chat, or look something up from your campus info?",
    "hey": "Hey bro! What’s up?",
    "how are you": "Doing good, thanks for asking! What’s on your mind?",
    "thanks": "Anytime, bro!",
    "thank you": "You’re welcome!",
    "bye": "See you, bro! Take care.",
}


def _casual_reply(message: str) -> str | None:
    """Handle simple social turns without treating them as campus fact questions."""
    text = " ".join(message.casefold().replace("'", "").strip().rstrip("!?. ,").split())
    if text in CASUAL_REPLIES:
        return CASUAL_REPLIES[text]
    if text in {"hi bro", "hello bro", "hey bro", "yo", "sup", "whats up", "what is up"}:
        return "Hey bro! I’m here. What’s on your mind?"
    if text in {"im good", "i am good", "good", "not much", "nothing much"}:
        return "Nice! Want to chat, or is there anything you want help with?"
    return None


def _answer_profile_question(message: str) -> dict | None:
    """Answer personal-detail questions directly from the saved local profile."""
    text = " ".join(message.casefold().replace("'", "").split())
    cues = ("my ", " me ", "profile", "student details", "user details")
    if not any(cue in f" {text} " for cue in cues):
        return None
    fields = (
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
    requested = next((item for item in fields if any(term in text for term in item[0])), None)
    if requested is None and not any(term in text for term in ("profile", "student details", "user details")):
        return None
    profile = get_student_profile()
    if not profile.get("exists"):
        return {"answer": "Your User Details profile is empty. Open the User Details page and save your details first.", "citations": ["local student profile"]}
    if requested:
        _, key, label = requested
        value = (profile.get("additional_facts") or {}).get(key) if key not in profile else profile.get(key)
        if value in (None, ""):
            return {"answer": f"Your {label} is not saved yet. Add it on the User Details page.", "citations": ["local student profile"]}
        return {"answer": f"Your {label} is {value}.", "citations": ["local student profile"]}
    labels = (("Name", "full_name"), ("Roll number", "roll_number"), ("College email", "college_email"), ("Branch", "branch"), ("Current semester", "current_semester"))
    lines = [f"{label}: {profile.get(key)}" for label, key in labels if profile.get(key) not in (None, "")]
    return {"answer": "\n".join(lines) if lines else "Your User Details profile has no saved information yet.", "citations": ["local student profile"]}


def _twelve_hour(value: str) -> str:
    """Format HH:MM as a friendly 12-hour time."""
    hour, minute = (int(part) for part in value.split(":"))
    suffix = "AM" if hour < 12 else "PM"
    hour = hour % 12 or 12
    return f"{hour}:{minute:02d} {suffix}"


def _timetable_answer(message: str) -> dict | None:
    """Answer class questions from filtered active-timetable slots, never a full dump."""
    from campus_chief.timetable.parsing import WEEKDAYS
    from campus_chief.timetable.repository import active_slots, get_active_timetable

    active = get_active_timetable()
    if not active:
        return None
    text = message.casefold()
    weekday = next(
        (index for index, name in enumerate(WEEKDAYS)
         if re.search(rf"\b{name[:3].lower()}(?:{name[3:].lower()})?\b", text)),
        None,
    )
    course_words = [word for word in re.findall(r"[a-z]{4,}", text) if word not in {"what", "where", "when", "which", "have", "does", "with", "class", "classes", "timetable", "schedule", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow", "showing", "show"}]
    type_filter = next((kind for kind in ("lab", "lecture", "tutorial") if kind in text), None)
    asks_schedule = weekday is not None or any(term in text for term in ("class", "classes", "timetable", "lecture", "lab", "tutorial"))
    if not asks_schedule:
        return None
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
    slots = slots[:10]
    citation = f"timetable #{active['id']}"
    if not slots:
        return {"answer": "I could not find a timetable slot matching that question.", "citations": [citation], "route": "timetable"}
    lines = []
    for slot in slots:
        day = WEEKDAYS[int(slot["weekday"])]
        start, end = slot["start_time"], slot["end_time"]
        room = f", {slot['room']}" if slot.get("room") else ""
        name = f" {slot['course_name']}" if slot.get("course_name") else ""
        lines.append(
            f"{slot['course_code']}{name} ({slot.get('slot_type') or 'other'}): {day} "
            f"{start}-{end} ({_twelve_hour(start)}-{_twelve_hour(end)}){room}"
        )
    return {"answer": "\n".join(lines), "citations": [citation], "route": "timetable"}


def answer_chat(message: str, course_code: str | None = None) -> dict:
    """Answer date questions from SQLite or other questions from cited RAG context."""
    casual = _casual_reply(message)
    if casual is not None:
        return {"answer": casual, "citations": [], "route": "conversation"}
    personal_answer = _answer_profile_question(message)
    if personal_answer is not None:
        return personal_answer
    timetable_answer = _timetable_answer(message)
    if timetable_answer is not None:
        return timetable_answer
    if any(term in message.casefold() for term in DATE_TERMS):
        connection = get_connection(settings.db_path)
        try:
            events = [dict(row) for row in connection.execute("SELECT event_id,title,event_type,start_at,end_at FROM calendar_events WHERE end_at >= ? ORDER BY start_at LIMIT 50", (now_ist().isoformat(timespec="seconds"),))]
            deadlines = [dict(row) for row in connection.execute("SELECT deadline_id,title,course_code,due_at,status FROM deadlines WHERE status='pending' AND due_at >= ? ORDER BY due_at LIMIT 50", (now_ist().isoformat(timespec="seconds"),))]
        finally:
            connection.close()
        facts = [f"{e['title']} ({e['event_type']}): {e['start_at']} to {e['end_at']} [calendar event {e['event_id']}]" for e in events]
        facts += [f"{d['title']} [{d['course_code'] or 'no course'}], due {d['due_at']} [deadline {d['deadline_id']}]" for d in deadlines]
        from campus_chief.timetable.parsing import WEEKDAYS
        from campus_chief.timetable.repository import active_slots
        for slot in active_slots()[:10]:
            facts.append(
                f"{slot['course_code']} {slot.get('course_name') or ''} ({slot.get('slot_type') or 'other'}) weekly on "
                f"{WEEKDAYS[int(slot['weekday'])]} {slot['start_time']}-{slot['end_time']}"
                f"{', ' + slot['room'] if slot.get('room') else ''} [timetable slot {slot['id']}]"
            )
        citations = [f"calendar_events #{e['event_id']}" for e in events] + [f"deadlines #{d['deadline_id']}" for d in deadlines]
        if not citations:
            citations = ["SQLite schedule and deadline records"]
        return {"answer": "\n".join(facts) if facts else "I couldn’t find any matching events or deadlines in your saved schedule. If you expected something here, check that your calendar or email data was added.", "citations": citations, "route": "schedule"}
    found = search_knowledge_base(message, course_code=course_code)
    results = found["results"]
    context = "\n\n".join(f"[{item['citation']}] {item['text']}" for item in results)
    if not context:
        return {"answer": "I couldn’t find evidence for that in your indexed campus documents, so I don’t want to guess. Try adding the relevant document or asking me something casual instead.", "citations": [], "fallback": found["fallback"], "route": "documents"}
    answer = get_llm().generate_text(
        "You are a friendly, conversational campus assistant. Answer factual campus questions ONLY with claims supported by the provided context. Never fill gaps with general knowledge or invented details. If the context does not support an answer, say so briefly and warmly. Keep the tone natural and relaxed, and include citations in square brackets for factual claims.",
        f"Context:\n{context}\n\nQuestion: {message}",
    )
    return {"answer": answer, "citations": list(dict.fromkeys(item["citation"] for item in results)), "fallback": found["fallback"], "route": "documents"}
