"""Knowledge retrieval and grounded chat service."""

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.llm.registry import get_llm
from campus_chief.timeutil import now_ist
from db.db import get_connection

DATE_TERMS = ("schedule", "calendar", "class", "timetable", "deadline", "due", "exam", "holiday")


def answer_chat(message: str, course_code: str | None = None) -> dict:
    """Answer date questions from SQLite or other questions from cited RAG context."""
    if any(term in message.casefold() for term in DATE_TERMS):
        connection = get_connection(settings.db_path)
        try:
            events = [dict(row) for row in connection.execute("SELECT event_id,title,event_type,start_at,end_at FROM calendar_events WHERE end_at >= ? ORDER BY start_at LIMIT 50", (now_ist().isoformat(timespec="seconds"),))]
            deadlines = [dict(row) for row in connection.execute("SELECT deadline_id,title,course_code,due_at,status FROM deadlines WHERE status='pending' AND due_at >= ? ORDER BY due_at LIMIT 50", (now_ist().isoformat(timespec="seconds"),))]
        finally:
            connection.close()
        facts = [f"{e['title']} ({e['event_type']}): {e['start_at']} to {e['end_at']} [calendar event {e['event_id']}]" for e in events]
        facts += [f"{d['title']} [{d['course_code'] or 'no course'}], due {d['due_at']} [deadline {d['deadline_id']}]" for d in deadlines]
        citations = [f"calendar_events #{e['event_id']}" for e in events] + [f"deadlines #{d['deadline_id']}" for d in deadlines]
        if not citations:
            citations = ["SQLite schedule and deadline records"]
        return {"answer": "\n".join(facts) if facts else "I do not know from the stored schedule or deadlines.", "citations": citations}
    found = search_knowledge_base(message, course_code=course_code)
    results = found["results"]
    context = "\n\n".join(f"[{item['citation']}] {item['text']}" for item in results)
    if not context:
        return {"answer": "I do not know from the indexed documents.", "citations": [], "fallback": found["fallback"]}
    answer = get_llm().generate_text(
        "Answer ONLY from the provided context; if it is not there, say you do not know. Include citations in square brackets.",
        f"Context:\n{context}\n\nQuestion: {message}",
    )
    return {"answer": answer, "citations": list(dict.fromkeys(item["citation"] for item in results)), "fallback": found["fallback"]}
