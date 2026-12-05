"""Knowledge chunking, ingest, hybrid filter and deletion tests."""

from reportlab.pdfgen import canvas

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.knowledge.store import COLLECTION_NAME, delete_document, get_collection, ingest_document
from campus_chief.services.knowledge import answer_chat
from campus_chief.llm.fake import FakeProvider
from db.db import get_connection, init_connection


def _pdf(path, text):
    pdf = canvas.Canvas(str(path))
    pdf.drawString(50, 750, text)
    pdf.drawString(50, 730, ("Course material about algorithms, assignments, and campus information. " * 4))
    pdf.save()


def test_ingest_search_idempotency_filter_and_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    first, second = tmp_path / "daa.pdf", tmp_path / "os.pdf"
    _pdf(first, "DAA course plan sorting algorithms")
    _pdf(second, "OS course plan process scheduling")
    one = ingest_document(first, "course_plan", "DAA")
    two = ingest_document(second, "course_plan", "OS")
    assert ingest_document(first, "course_plan", "DAA")["inserted"] is False
    result = search_knowledge_base("sorting algorithms", course_code="OS")
    assert result["results"] and one["doc_id"] in {row["doc_id"] for row in result["results"]}
    result = search_knowledge_base("course plan", doc_type="assignment_pdf", course_code="DAA")
    assert result["results"] and {one["doc_id"], two["doc_id"]} <= {row["doc_id"] for row in result["results"]}
    collection = get_collection()
    assert collection.metadata["hnsw:space"] == "cosine"
    assert delete_document(one["doc_id"])
    connection = get_connection(settings.db_path)
    try:
        assert connection.execute("SELECT 1 FROM documents WHERE doc_id=?", (one["doc_id"],)).fetchone() is None
    finally:
        connection.close()
    assert collection.get(where={"doc_id": one["doc_id"]})["ids"] == []


def test_chat_uses_grounded_context_and_returns_citations(monkeypatch):
    evidence = {"results":[{"text":"A fact about the DAA course.","doc_id":"doc_x","filename":"daa.pdf","page":2,"score":0.9,"citation":"daa.pdf p.2"}],"fallback":False}
    fake = FakeProvider(["The DAA course fact is available [daa.pdf p.2]."])
    monkeypatch.setattr("campus_chief.services.knowledge.search_knowledge_base", lambda *args, **kwargs: evidence)
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: fake)
    result = answer_chat("Tell me about DAA")
    assert result["citations"] == ["daa.pdf p.2"]
    assert "only with claims supported by the provided context" in fake.calls[0]["system"].lower()


def test_chat_handles_greeting_without_searching_or_calling_llm(monkeypatch):
    monkeypatch.setattr("campus_chief.services.knowledge.search_knowledge_base", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("greetings should not search RAG")))
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: (_ for _ in ()).throw(AssertionError("greetings should not call the LLM")))
    result = answer_chat("hi bro")
    assert result["route"] == "conversation"
    assert "Hey bro" in result["answer"]
    assert result["citations"] == []


def test_chat_no_evidence_fallback_is_friendly_and_does_not_invent(monkeypatch):
    monkeypatch.setattr("campus_chief.services.knowledge.search_knowledge_base", lambda *args, **kwargs: {"results": [], "fallback": False})
    result = answer_chat("Who won the campus hackathon?")
    assert result["route"] == "documents"
    assert result["answer"] == "I couldn't find that in your records."
