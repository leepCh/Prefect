"""Regression coverage for grounded chat, retrieval, calendar parsing and quick notes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from campus_chief.config import settings
from campus_chief.doc_pipeline import parse_document
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.knowledge.store import get_collection, ingest_document, reindex_all
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.console import list_deadlines, set_deadline_due
from campus_chief.services.deadlines import log_verbal_deadline
from campus_chief.services.documents import ingest_uploaded_pdf
from campus_chief.services.knowledge import answer_chat
from campus_chief.services.profile import get_student_profile
from db.db import get_connection, init_connection

KIT = Path(__file__).resolve().parents[1] / "campus_chief_test_kit"
DOCS = [
    ("03_CS301_Assignment3.pdf", "assignment_pdf", "CS301"),
    ("04_CS301_Syllabus.pdf", "course_plan", "CS301"),
    ("05_Student_Handbook_Excerpt.pdf", "ordinance_rules", None),
    ("06_Student_Profile_FormEvidence.pdf", "past_form_answer", None),
]


def _index_kit() -> None:
    init_connection(settings.db_path).close()
    for filename, doc_type, course_code in DOCS:
        ingest_document(KIT / filename, doc_type, course_code)


def _seed_calendar_events() -> None:
    connection = get_connection(settings.db_path)
    try:
        connection.execute(
            "INSERT INTO documents(doc_id,filename,doc_type,sha256) VALUES('doc_cal','calendar.pdf','academic_calendar','calendar-sha')"
        )
        rows = [
            ("Fall Final Examinations Begin", "exam_window", "2026-12-14T00:00:00+05:30", "2026-12-14T23:59:59+05:30", {}),
            ("Fall Final Examinations End", "exam_window", "2026-12-18T00:00:00+05:30", "2026-12-18T23:59:59+05:30", {}),
            ("Hostel Fee Payment Deadline (Spring)", "other", "2026-12-20T00:00:00+05:30", "2026-12-20T23:59:59+05:30", {"notes": "Late fee Rs. 500"}),
            ("Republic Day Holiday", "holiday", "2027-01-26T00:00:00+05:30", "2027-01-26T23:59:59+05:30", {}),
        ]
        for title, event_type, start_at, end_at, attributes in rows:
            connection.execute(
                "INSERT INTO calendar_events(source_doc_id,title,event_type,start_at,end_at,attributes_json) VALUES('doc_cal',?,?,?,?,?)",
                (title, event_type, start_at, end_at, json.dumps(attributes)),
            )
        connection.commit()
    finally:
        connection.close()


def test_grounded_chat_answers_from_documents_and_filters_calendar_noise(monkeypatch):
    _index_kit()
    _seed_calendar_events()
    fake = FakeProvider([
        "Assignment 3 is due December 12, 2026 at 11:59 PM IST, and late submissions lose 10% per day [03_CS301_Assignment3.pdf p.1].",
        "Final grades are 30% assignments and 35% final exam [04_CS301_Syllabus.pdf p.1].",
        "You need at least 75% attendance to sit the final exam [04_CS301_Syllabus.pdf p.1].",
        "Maintain at least 8.0 CGPA to keep your scholarship [05_Student_Handbook_Excerpt.pdf p.1].",
        "Your roll number is NIT21CS047 [06_Student_Profile_FormEvidence.pdf p.1].",
        "Fall final examinations run on December 14 and December 18 [calendar_events #1].",
    ])
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: fake)

    assignment = answer_chat("When is Assignment 3 due and what is the late penalty?")
    assert "December 12" in assignment["answer"]
    assert "11:59" in assignment["answer"]
    assert "10%" in assignment["answer"]
    assert assignment["citations"] == ["03_CS301_Assignment3.pdf p.1"]
    assignment_context = fake.calls[-1]["user"]
    assert "December 12, 2026" in assignment_context
    assert "Hostel Fee Payment Deadline" not in assignment_context
    assert "Republic Day Holiday" not in assignment_context
    assert fake.calls[-1]["temperature"] == 0

    grades = answer_chat("How is the final grade calculated?")
    assert "35%" in grades["answer"] and "30%" in grades["answer"]
    assert "Final Exam 35%" in fake.calls[-1]["user"]

    attendance = answer_chat("What attendance do I need to be allowed to sit the final?")
    assert "75%" in attendance["answer"]
    assert "Minimum 75% attendance" in fake.calls[-1]["user"]

    scholarship = answer_chat("What CGPA do I need to keep my scholarship?")
    assert "8.0" in scholarship["answer"]
    assert "CGPA of at least 8.0" in fake.calls[-1]["user"]

    assert not get_student_profile()["exists"]
    roll = answer_chat("What is my roll number?")
    assert "NIT21CS047" in roll["answer"]
    assert "NIT21CS047" in fake.calls[-1]["user"]
    assert roll["route"] == "documents"

    exams = answer_chat("When are the final exams?")
    assert "14" in exams["answer"] and "18" in exams["answer"]
    exam_context = fake.calls[-1]["user"]
    assert "Fall Final Examinations Begin" in exam_context
    assert "Fall Final Examinations End" in exam_context
    assert "Hostel Fee Payment Deadline" not in exam_context
    assert "Republic Day Holiday" not in exam_context
    assert "calendar_events #1" in exams["citations"]

    assert len(fake.calls) == 6
    assert all(call["temperature"] == 0 for call in fake.calls)


def test_chat_retrieves_assignment_deadline_and_late_penalty(monkeypatch):
    _index_kit()
    fake = FakeProvider([
        "Assignment 3 is due December 12, 2026 at 11:59 PM IST [03_CS301_Assignment3.pdf p.1].",
        "Late submissions lose 10% per day [03_CS301_Assignment3.pdf p.1].",
    ])
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: fake)

    deadline = answer_chat("deadline of assignment 3 dbms")
    assert deadline["route"] == "documents"
    assert "December 12" in deadline["answer"]
    assert any("03_CS301_Assignment3.pdf" in citation for citation in deadline["citations"])
    assert "December 12, 2026" in fake.calls[0]["user"]
    assert "03_CS301_Assignment3.pdf > CS301: Database Systems" in fake.calls[0]["user"]

    penalty = answer_chat("what is the late penalty")
    assert "10%" in penalty["answer"]
    assert any("03_CS301_Assignment3.pdf" in citation for citation in penalty["citations"])
    assert "lose 10% per day" in fake.calls[1]["user"]


def _force_stored_type(doc_id: str, doc_type: str) -> None:
    connection = get_connection(settings.db_path)
    try:
        connection.execute("UPDATE documents SET doc_type=? WHERE doc_id=?", (doc_type, doc_id))
        connection.commit()
    finally:
        connection.close()
    collection = get_collection()
    stored = collection.get(where={"doc_id": doc_id}, include=["metadatas"])
    ids = stored.get("ids") or []
    if ids:
        collection.update(
            ids=ids,
            metadatas=[{**(metadata or {}), "doc_type": doc_type} for metadata in stored.get("metadatas") or []],
        )


@pytest.mark.parametrize("stored_type", ["other", "course_plan", "auto"])
def test_search_ignores_stored_and_requested_doc_type(stored_type):
    result = ingest_document(KIT / "03_CS301_Assignment3.pdf", "other", "CS301")
    _force_stored_type(result["doc_id"], stored_type)
    found = search_knowledge_base(
        "deadline of assignment 3 dbms",
        doc_type="course_plan",
        course_code="OS",
        k=5,
    )
    assert any(item["filename"] == "03_CS301_Assignment3.pdf" for item in found["results"])


def test_ingest_auto_classifies_and_extracts_course_code():
    cases = [
        ("03_CS301_Assignment3.pdf", "assignment_pdf", "CS301"),
        ("04_CS301_Syllabus.pdf", "course_plan", "CS301"),
        ("05_Student_Handbook_Excerpt.pdf", "handbook", None),
        ("06_Student_Profile_FormEvidence.pdf", "profile", None),
        ("01_academic_calendar_2026-27.pdf", "academic_calendar", None),
        ("10_class_timetable_Sem5.pdf", "class_timetable", "CS301"),
    ]
    for filename, expected_type, expected_course in cases:
        result = ingest_uploaded_pdf(filename, (KIT / filename).read_bytes(), "auto")
        assert result["doc_type"] == expected_type
        assert result["course_code"] == expected_course


def test_reindex_all_rebuilds_chunks_and_updates_type():
    result = ingest_document(KIT / "03_CS301_Assignment3.pdf", "other")
    assert result["doc_type"] == "other"
    summary = reindex_all()
    assert summary["reindexed"] == 1
    connection = get_connection(settings.db_path)
    try:
        row = connection.execute("SELECT doc_type,chunk_count FROM documents WHERE doc_id=?", (result["doc_id"],)).fetchone()
    finally:
        connection.close()
    assert row["doc_type"] == "assignment_pdf"
    assert row["chunk_count"] > 0
    stored = get_collection().get(where={"doc_id": result["doc_id"]}, include=["metadatas"])
    assert stored["ids"]
    assert stored["metadatas"][0]["doc_type"] == "assignment_pdf"


def test_retrieval_rejects_irrelevant_queries_and_keeps_original_filenames(monkeypatch):
    _index_kit()
    assert search_knowledge_base("What is the capital of France?", k=5)["results"] == []
    assert search_knowledge_base("What is the cafeteria menu today?", k=5)["results"] == []
    assert search_knowledge_base("Who won the campus hackathon?", k=5)["results"] == []
    late = search_knowledge_base("late submission penalty", k=5)
    assert late["results"]
    assert any(item["filename"] == "03_CS301_Assignment3.pdf" for item in late["results"])
    electronic = search_knowledge_base("electronic devices exam", k=5)
    assert any(item["filename"] == "05_Student_Handbook_Excerpt.pdf" for item in electronic["results"])

    stored = get_collection().get(where={"filename": "03_CS301_Assignment3.pdf"}, include=["documents", "metadatas"])
    assert stored["ids"]
    metadata = stored["metadatas"][0]
    assert metadata["filename"] == "03_CS301_Assignment3.pdf"
    assert not metadata["filename"].startswith("doc_")
    assert metadata["section"]
    assert stored["documents"][0].startswith("[03_CS301_Assignment3.pdf > ")

    uploaded = ingest_uploaded_pdf("03_CS301_Assignment3.pdf", (KIT / "03_CS301_Assignment3.pdf").read_bytes(), "assignment_pdf", "CS301")
    assert uploaded["inserted"] is False


def test_upload_uses_original_filename_and_creates_chunks():
    init_connection(settings.db_path).close()
    result = ingest_uploaded_pdf(
        "03_CS301_Assignment3.pdf",
        (KIT / "03_CS301_Assignment3.pdf").read_bytes(),
        "assignment_pdf",
        "CS301",
    )
    assert result["inserted"] is True
    assert result["filename"] == "03_CS301_Assignment3.pdf"
    assert result["chunk_count"] > 0
    connection = get_connection(settings.db_path)
    try:
        row = connection.execute("SELECT filename,chunk_count FROM documents WHERE doc_id=?", (result["doc_id"],)).fetchone()
    finally:
        connection.close()
    assert row["filename"] == "03_CS301_Assignment3.pdf"
    assert row["chunk_count"] > 0


def test_small_talk_and_emotion_bypass_retrieval(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("casual and emotional messages must not retrieve or call the LLM")

    monkeypatch.setattr("campus_chief.services.knowledge.search_knowledge_base", fail)
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", fail)
    greeting = answer_chat("hi bro")
    assert greeting["route"] == "conversation"
    assert greeting["citations"] == []
    sad = answer_chat("i am sad")
    assert sad["route"] == "conversation"
    assert sad["citations"] == []
    assert "sorry" in sad["answer"].casefold()


def test_out_of_scope_and_missing_profile_do_not_hallucinate(monkeypatch):
    init_connection(settings.db_path).close()
    monkeypatch.setattr("campus_chief.services.knowledge.search_knowledge_base", lambda *args, **kwargs: {"results": [], "fallback": False})
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: (_ for _ in ()).throw(AssertionError("no context means no LLM")))
    capital = answer_chat("What is the capital of France?")
    assert capital["answer"] == "I couldn't find that in your records."
    assert capital["citations"] == []
    missing = answer_chat("What is my roll number?")
    assert "User Details" in missing["answer"] and "indexed documents" in missing["answer"]
    assert missing["citations"] == []


def test_calendar_table_parsing_uses_date_column_and_separate_notes():
    result = parse_document(str(KIT / "01_academic_calendar_2026-27.pdf"), "academic_calendar")
    events = next(field.value for field in result.fields if field.name == "events")
    assert len(events) == 20
    by_title = {event["title"]: event for event in events}
    winter = by_title["Winter Break Begins"]
    assert winter["start_date"] == "2026-12-21"
    assert winter["end_date"] == "2026-12-21"
    assert winter["notes"] == "Campus offices closed Dec 25 - Jan 1"
    assert winter["event_type"] == "holiday"
    reading = by_title["Reading Day"]
    assert reading["notes"] == "No classes"
    assert reading["event_type"] == "holiday"
    assert not any(re.match(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b", event["title"]) for event in events)
    assert not any("No classes" in event["title"] for event in events)


def test_quick_note_unresolved_date_is_saved_without_inventing(tmp_path):
    db_path = settings.db_path
    init_connection(db_path).close()
    result = log_verbal_deadline("Meeting with advisor sometime soon", "2026-12-05T10:00:00+05:30", db_path=db_path)
    assert result["deadline"]["due_at"] is None
    assert result["status"] == "needs_date"
    assert result["action_id"] is None
    connection = get_connection(db_path)
    try:
        row = connection.execute("SELECT due_at,status FROM deadlines WHERE deadline_id=?", (result["deadline_id"],)).fetchone()
    finally:
        connection.close()
    assert row["due_at"] is None
    assert row["status"] == "needs_date"
    assert [item["deadline_id"] for item in list_deadlines("needs_date")] == [result["deadline_id"]]

    resolved = "2026-12-08T17:00:00+05:30"
    assert set_deadline_due(result["deadline_id"], resolved)
    assert list_deadlines("needs_date") == []


def test_quick_note_relative_dates_resolve_against_ist():
    init_connection(settings.db_path).close()
    friday = log_verbal_deadline("CS301 lab report due next Friday at 5 PM", "2026-12-05T10:00:00+05:30")
    assert friday["deadline"]["due_at"] == "2026-12-11T17:00:00+05:30"
    january = log_verbal_deadline("Submit DBMS project proposal by January 15 at noon", "2026-12-05T10:00:00+05:30")
    assert january["deadline"]["due_at"] == "2027-01-15T12:00:00+05:30"
