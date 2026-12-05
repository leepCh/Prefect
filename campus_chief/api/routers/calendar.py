"""Thin calendar API wrappers around parser and repository services."""

from __future__ import annotations

import json
import re
from datetime import date
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from campus_chief.api.rejections import UploadRejected, rejection_response, response_for
from campus_chief.calendar.schemas import CalendarEventDraft
from campus_chief.calendar.conflicts import annotate_drafts, commit_guarded
from campus_chief.calendar.repository import list_events
from campus_chief.calendar.validation import normalize_title, validate_event_candidate
from campus_chief.config import settings
from campus_chief.doc_pipeline import parse_document
from campus_chief.llm.registry import get_llm
from campus_chief.services.documents import (
    document_has_calendar_events,
    find_document_by_sha,
    register_calendar_upload,
    sha256_bytes,
)
from campus_chief.knowledge.store import delete_document as delete_document_service
from campus_chief.doc_pipeline.ingest import inspect
from db.db import get_connection

router = APIRouter()


class CommitRequest(BaseModel):
    """Edited user-approved calendar drafts."""
    doc_id: str
    drafts: list[CalendarEventDraft]


@router.post("/calendar/parse")
async def parse_calendar(
    file: UploadFile = File(...),
    academic_year_hint: str | None = Form(default=None),
    mode: str = Form(default="text"),
    commit: bool = Form(default=False),
) -> dict:
    """Register, parse, and optionally commit a calendar PDF."""
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(422, "Upload must be a PDF")
    content = await file.read()
    digest = sha256_bytes(content)
    existing = find_document_by_sha(digest)
    if existing and document_has_calendar_events(existing["doc_id"]):
        return rejection_response(
            "duplicate_file",
            f"This exact calendar file was already committed ({existing['filename']}, uploaded {existing['ingested_at']}).",
            {"filename": existing["filename"], "uploaded_at": existing["ingested_at"]},
        )
    doc_id, path = await register_calendar_upload(file.filename or "upload.pdf", content)
    if mode not in {"text", "vision", "auto", "compare"}:
        raise HTTPException(422, "mode must be 'text', 'vision', 'auto', or 'compare'")
    metadata = inspect(path)
    if mode in {"text", "compare"} and metadata["needs_ocr"]:
        raise HTTPException(422, "This PDF has very little selectable text; use vision mode or install Tesseract OCR.")
    try:
        strategy = "vision_crop" if mode == "vision" else None
        result = parse_document(str(path), "academic_calendar", llm=get_llm(), strategy_override=strategy,
                                academic_year_hint=academic_year_hint)
        if mode == "auto" and not result.raw_text and result.extractor_used == "ocr":
            result = parse_document(str(path), "academic_calendar", llm=get_llm(), strategy_override="vision_crop",
                                    academic_year_hint=academic_year_hint)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    def convert_fields(fields) -> list[CalendarEventDraft]:
        drafts = []
        for field in fields:
            if field.name != "events" or not isinstance(field.value, list):
                continue
            for value in field.value:
                try:
                    drafts.append(CalendarEventDraft.model_validate(value))
                except Exception:
                    continue
        return drafts

    drafts = convert_fields(result.fields)
    comparison = convert_fields(result.raw_fields) if mode == "compare" else None
    warnings = list(result.warnings)
    year_match = re.search(r"(\d{4})\s*[-/]\s*(\d{2,4})", academic_year_hint or "")
    year_bounds = None
    if year_match:
        first = int(year_match.group(1))
        raw_year = year_match.group(2)
        second = int(raw_year) if len(raw_year) == 4 else (first // 100) * 100 + int(raw_year)
        if second < first:
            second += 100
        year_bounds = (date(first, 7, 1), date(second, 7, 31))
    accepted = []
    for draft in drafts:
        valid, reason = validate_event_candidate(draft.model_dump())
        if not valid:
            warnings.append(f"Dropped candidate '{draft.title}': {reason}")
            continue
        draft = draft.model_copy(update={"title": normalize_title(draft.title)})
        try:
            start_day, end_day = date.fromisoformat(draft.start_date), date.fromisoformat(draft.end_date)
        except ValueError as exc:
            warnings.append(f"Dropped invalid date for '{draft.title}': {exc}")
            continue
        if end_day < start_day:
            warnings.append(f"Dropped '{draft.title}' because it ends before it starts")
            continue
        if year_bounds and (start_day < year_bounds[0] or end_day > year_bounds[1]):
            warnings.append(f"'{draft.title}' is outside academic year {academic_year_hint}")
        accepted.append(draft)
    drafts, candidate_statuses = annotate_drafts(accepted)
    draft_payloads = []
    for draft, status in zip(drafts, candidate_statuses):
        payload = draft.model_dump()
        payload["match_status"] = status["status"]
        payload["conflict_with"] = status["detail"]
        draft_payloads.append(payload)
    committed = False
    commit_result = None
    if commit:
        try:
            commit_result = commit_guarded(doc_id, drafts)
        except UploadRejected as exc:
            return response_for(exc)
        committed = True
    extraction_path = None
    extraction_dir = settings.data_dir / "document_extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    sidecar = extraction_dir / f"{doc_id}.json"
    sidecar.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    extraction_path = str(sidecar)
    connection = get_connection(settings.db_path)
    try:
        metadata = {"extractor_used": result.extractor_used, "warnings": result.warnings,
                    "extraction_path": extraction_path,
                    "fields": [field.model_dump(mode="json") for field in result.fields]}
        connection.execute("UPDATE documents SET metadata_json=? WHERE doc_id=?", (json.dumps(metadata), doc_id))
        connection.commit()
    finally:
        connection.close()
    return {
        "doc_id": doc_id,
        "drafts": draft_payloads,
        "candidate_statuses": candidate_statuses,
        "comparison_drafts": [draft.model_dump() for draft in comparison] if comparison is not None else None,
        "warnings": warnings,
        "extractor_used": result.extractor_used,
        "extraction_path": extraction_path,
        "debug": {
            "raw_text": result.raw_text,
            "tables": result.tables,
            "raw_fields": [field.model_dump(mode="json") for field in result.raw_fields],
            "fields": [field.model_dump(mode="json") for field in result.fields],
            "diagnostics": result.diagnostics,
        },
        "committed": committed,
        "commit_result": commit_result,
    }


@router.post("/calendar/commit")
def calendar_commit(body: CommitRequest) -> dict:
    """Commit only new event drafts, rejecting conflicts and pure duplicates."""
    connection = get_connection(settings.db_path)
    try:
        exists = connection.execute("SELECT 1 FROM documents WHERE doc_id=?", (body.doc_id,)).fetchone()
    finally:
        connection.close()
    if not exists:
        raise HTTPException(404, "Unknown document id")
    try:
        return commit_guarded(body.doc_id, body.drafts)
    except UploadRejected as exc:
        return response_for(exc)


@router.get("/calendar/events")
def calendar_events(start: str, end: str) -> list[dict]:
    """Return calendar events overlapping the requested timestamps."""
    return list_events(start, end)


@router.delete("/calendar/uploads/{doc_id}")
def delete_calendar_upload(doc_id: str) -> dict[str, bool]:
    """Delete one committed calendar upload so a corrected file can replace it."""
    if not delete_document_service(doc_id):
        raise HTTPException(404, "Unknown document id")
    return {"deleted": True}


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: str) -> dict[str, bool]:
    """Delete a document and its calendar events and semantic vectors."""
    if not delete_document_service(doc_id):
        raise HTTPException(404, "Unknown document id")
    return {"deleted": True}
