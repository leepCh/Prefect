"""Thin upload and chat HTTP wrappers."""

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from campus_chief.services.knowledge import answer_chat
from campus_chief.services.documents import ingest_uploaded_pdf
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.knowledge.store import update_document_type

router = APIRouter()


@router.post("/documents/ingest")
async def documents_ingest(
    file: UploadFile = File(...),
    doc_type: str = Form(default="auto"),
    course_code: str | None = Form(default=None),
) -> dict:
    """Save and auto-classify an uploaded PDF; legacy type/course fields are optional."""
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(422, "Upload must be a PDF")
    try:
        return ingest_uploaded_pdf(file.filename or "upload.pdf", await file.read(), doc_type, course_code)
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc


class ChatRequest(BaseModel):
    """Chat question and legacy optional course field."""
    message: str
    course_code: str | None = None


@router.patch("/documents/{doc_id}/type")
def document_type(doc_id: str, doc_type: str = "auto") -> dict:
    """Correct an auto-detected document type."""
    result = update_document_type(doc_id, doc_type)
    if result is None:
        raise HTTPException(404, "Document not found")
    return result


@router.post("/chat")
def chat(body: ChatRequest) -> dict:
    """Answer with schedule facts or grounded document retrieval."""
    return answer_chat(body.message)


@router.get("/knowledge/search")
def knowledge_search(query: str, doc_type: str | None = None, course_code: str | None = None, k: int = 4) -> dict:
    """Search all indexed documents; legacy doc_type/course_code args are ignored."""
    return search_knowledge_base(query, doc_type=doc_type, course_code=course_code, k=k)
