"""Thin upload and chat HTTP wrappers."""

from typing import Literal
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from campus_chief.services.knowledge import answer_chat
from campus_chief.services.documents import ingest_uploaded_pdf
from campus_chief.knowledge.search import search_knowledge_base

router = APIRouter()


@router.post("/documents/ingest")
async def documents_ingest(
    file: UploadFile = File(...),
    doc_type: Literal["course_plan", "grade_card", "assignment_pdf", "ordinance_rules", "resume_portfolio", "past_form_answer"] = Form(...),
    course_code: str | None = Form(default=None),
) -> dict:
    """Save and index an uploaded non-calendar document."""
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(422, "Upload must be a PDF")
    try:
        return ingest_uploaded_pdf(file.filename or "upload.pdf", await file.read(), doc_type, course_code)
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc


class ChatRequest(BaseModel):
    """Chat question and optional course filter."""
    message: str
    course_code: str | None = None


@router.post("/chat")
def chat(body: ChatRequest) -> dict:
    """Answer with schedule facts or grounded document retrieval."""
    return answer_chat(body.message, body.course_code)


@router.get("/knowledge/search")
def knowledge_search(query: str, doc_type: str | None = None, course_code: str | None = None, k: int = 4) -> dict:
    """Search the knowledge base with document and course filters."""
    return search_knowledge_base(query, doc_type=doc_type, course_code=course_code, k=k)
