"""Class timetable parse, review and one-active-timetable API routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, File, HTTPException, UploadFile

from campus_chief.api.rejections import UploadRejected, rejection_response, response_for
from campus_chief.config import settings
from campus_chief.doc_pipeline import parse_document
from campus_chief.knowledge.store import delete_document as delete_document_service
from campus_chief.llm.registry import get_llm
from campus_chief.services.documents import register_timetable_upload, sha256_bytes
from campus_chief.timetable.repository import (
    commit_timetable,
    delete_timetable,
    get_active_timetable,
    get_timetable,
    get_week,
    list_slots,
    save_draft,
)
from campus_chief.timetable.schemas import TimetableCommitRequest
from db.db import get_connection

router = APIRouter()


def _field(result, name: str, default):
    return next((field.value for field in result.fields if field.name == name), default)


@router.post("/timetable/parse")
async def parse_timetable(file: UploadFile = File(...)) -> dict:
    """Parse a timetable PDF into a draft, rejecting a second active timetable first."""
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(422, "Upload must be a PDF")
    content = await file.read()
    digest = sha256_bytes(content)
    active = get_active_timetable()
    if active and active["file_sha256"] == digest:
        return rejection_response(
            "duplicate_file",
            f"This exact timetable file was already committed ({active['filename'] or active['name']}, "
            f"uploaded {active['created_at']}). Delete it first if you want to replace it.",
            {"filename": active["filename"] or active["name"], "uploaded_at": active["created_at"]},
        )
    if active:
        return rejection_response(
            "timetable_exists",
            f"A timetable is already active ({active['filename'] or active['name']}, "
            f"uploaded {active['created_at']}). Delete it first if you want to upload a different one.",
            {"filename": active["filename"] or active["name"], "uploaded_at": active["created_at"], "timetable_id": active["id"]},
        )
    filename = file.filename or "timetable.pdf"
    doc_id, path = await register_timetable_upload(filename, content)
    try:
        result = parse_document(str(path), "class_timetable", llm=get_llm())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    slots = _field(result, "slots", []) or []
    meta = _field(result, "timetable_meta", {}) or {}
    timetable_id = save_draft(
        doc_id,
        filename,
        digest,
        slots,
        effective_start=meta.get("effective_start"),
        effective_end=meta.get("effective_end"),
    )
    extraction_dir = settings.data_dir / "document_extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    sidecar = extraction_dir / f"{doc_id}.json"
    sidecar.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    connection = get_connection(settings.db_path)
    try:
        connection.execute(
            "UPDATE documents SET metadata_json=? WHERE doc_id=?",
            (json.dumps({
                "extractor_used": result.extractor_used,
                "warnings": result.warnings,
                "extraction_path": str(sidecar),
                "fields": [field.model_dump(mode="json") for field in result.fields],
            }), doc_id),
        )
        connection.commit()
    finally:
        connection.close()
    return {
        "timetable_id": timetable_id,
        "doc_id": doc_id,
        "filename": filename,
        "slots": slots,
        "unparsed": meta.get("unparsed", []),
        "warnings": result.warnings,
        "effective_start": meta.get("effective_start"),
        "effective_end": meta.get("effective_end"),
        "extractor_used": result.extractor_used,
        "extraction_path": str(sidecar),
    }


@router.post("/timetable/commit")
def timetable_commit(body: TimetableCommitRequest) -> dict:
    """Promote a reviewed draft to the single active timetable."""
    try:
        return commit_timetable(
            body.timetable_id,
            body.slots,
            name=body.name,
            term_label=body.term_label,
            effective_start=body.effective_start,
            effective_end=body.effective_end,
        )
    except UploadRejected as exc:
        return response_for(exc)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/timetable")
def timetable_get() -> dict:
    """Return the active timetable and its slots."""
    active = get_active_timetable()
    if not active:
        return {"timetable": None, "slots": []}
    return {"timetable": active, "slots": list_slots(active["id"])}


@router.get("/timetable/week")
def timetable_week() -> dict:
    """Return the active timetable as weekday-keyed grid data."""
    return get_week()


@router.delete("/timetable/{timetable_id}")
def timetable_delete(timetable_id: int) -> dict:
    """Delete a timetable; its source document is removed for a clean replacement."""
    source_doc_id = delete_timetable(timetable_id)
    if source_doc_id is None:
        raise HTTPException(404, "Unknown timetable id")
    if source_doc_id:
        delete_document_service(source_doc_id)
    return {"deleted": True, "source_doc_id": source_doc_id}
