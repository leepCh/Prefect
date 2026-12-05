"""SQLite/Chroma document ingestion and deletion operations."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

from campus_chief.config import settings
from campus_chief.doc_pipeline import parse_document
from campus_chief.doc_pipeline.classify import (
    classify_document_type,
    extract_course_code,
    read_document_text,
)
from campus_chief.knowledge.chunking import ExtractedPage, chunk_pages
from db.db import get_connection, init_connection

COLLECTION_NAME = "student_knowledge_base"


def get_collection() -> Any:
    """Return the persistent cosine collection with Chroma's default embedder."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.data_dir / "chroma_db"))
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=DefaultEmbeddingFunction(),
    )


def _section_for(text: str, page: int) -> str:
    """Pick a readable section label from the first heading-like line."""
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip(" #-*\t")
        if not 3 <= len(line) <= 90:
            continue
        if line.endswith((".", ",", ";", ":")) or re.search(r"\d{1,2}[:/]\d", line):
            continue
        return line
    return f"Page {page}"


def _prepare_chunks(raw_text: str, display_name: str) -> tuple[list[ExtractedPage], list[dict]]:
    """Split extracted text into prefixed, page-aware chunks."""
    pages = [ExtractedPage(i, page_text, len(page_text), False)
             for i, page_text in enumerate(raw_text.split("\f"), start=1)]
    chunks = chunk_pages(pages)
    if not chunks:
        raise ValueError("No indexable text chunks could be created from this PDF.")
    for chunk in chunks:
        section = _section_for(chunk["text"], int(chunk["page"]))
        chunk["section"] = section
        chunk["text"] = f"[{display_name} > {section}]\n{chunk['text']}"
    return pages, chunks


def _upsert_chunks(doc_id: str, chunks: list[dict], doc_type: str, course_code: str | None, display_name: str) -> None:
    """Write document chunks and their metadata to Chroma."""
    collection = get_collection()
    metadata = [{
        "doc_id": doc_id,
        "doc_type": doc_type,
        "course_code": course_code or "",
        "filename": display_name,
        "page": chunk["page"],
        "chunk_index": chunk["chunk_index"],
        "section": chunk.get("section") or "",
        "kind": "document",
    } for chunk in chunks]
    collection.upsert(
        ids=[f"{doc_id}_p{c['page']}_c{c['chunk_index']}" for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=metadata,
    )


def _write_extraction(doc_id: str, extracted) -> Path:
    """Persist the extraction sidecar for later reindexing and review."""
    extraction_dir = settings.data_dir / "document_extractions"
    extraction_dir.mkdir(parents=True, exist_ok=True)
    extraction_path = extraction_dir / f"{doc_id}.json"
    extraction_path.write_text(extracted.model_dump_json(indent=2), encoding="utf-8")
    return extraction_path


def _detected_type(source_text: str, display_name: str, requested_type: str | None) -> str:
    """Use an explicit type when supplied, otherwise auto-classify the upload."""
    if requested_type and requested_type.casefold() not in {"", "auto"}:
        return requested_type
    return classify_document_type(source_text, display_name)


def ingest_document(
    file: str | Path,
    doc_type: str | None = None,
    course_code: str | None = None,
    source_name: str | None = None,
) -> dict:
    """Extract, index and register a PDF idempotently by SHA-256."""
    path = Path(file)
    display_name = Path(source_name).name if source_name else path.name
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    connection = init_connection(settings.db_path)
    try:
        existing = connection.execute(
            "SELECT doc_id,filename,doc_type,course_code FROM documents WHERE sha256=?", (digest,)
        ).fetchone()
        if existing:
            return {
                "doc_id": existing["doc_id"],
                "inserted": False,
                "filename": existing["filename"],
                "doc_type": existing["doc_type"],
                "course_code": existing["course_code"],
            }
    finally:
        connection.close()
    doc_id = "doc_" + digest[:16]
    source_text = read_document_text(path)
    resolved_type = _detected_type(source_text, display_name, doc_type)
    resolved_course = course_code or extract_course_code(source_text, display_name)
    extracted = parse_document(str(path), doc_type_hint=resolved_type)
    if not extracted.raw_text or not extracted.raw_text.strip():
        raise ValueError("No text could be extracted from this PDF. If it is scanned, install Tesseract OCR and retry.")
    pages, chunks = _prepare_chunks(extracted.raw_text, display_name)
    _upsert_chunks(doc_id, chunks, resolved_type, resolved_course, display_name)
    connection = init_connection(settings.db_path)
    try:
        extraction_path = _write_extraction(doc_id, extracted)
        metadata = {"extractor_used": extracted.extractor_used, "warnings": extracted.warnings,
                    "extraction_path": str(extraction_path), "fields": [field.model_dump(mode="json") for field in extracted.fields]}
        connection.execute(
            "INSERT INTO documents(doc_id,filename,doc_type,course_code,sha256,page_count,chunk_count,stored_path,metadata_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (doc_id, display_name, resolved_type, resolved_course, digest, len(pages), len(chunks), str(path.resolve()), json.dumps(metadata)),
        )
        connection.commit()
    except Exception:
        extraction_path = locals().get("extraction_path")
        if extraction_path and extraction_path.exists():
            extraction_path.unlink()
        get_collection().delete(where={"doc_id": doc_id})
        raise
    finally:
        connection.close()
    return {
        "doc_id": doc_id,
        "inserted": True,
        "filename": display_name,
        "doc_type": resolved_type,
        "course_code": resolved_course,
        "page_count": len(pages),
        "chunk_count": len(chunks),
    }


def _sidecar_path(row) -> Path:
    """Return an extraction sidecar path for an existing document row."""
    try:
        metadata = json.loads(row["metadata_json"] or "{}")
    except (TypeError, ValueError):
        metadata = {}
    sidecar = metadata.get("extraction_path")
    if sidecar:
        return Path(sidecar)
    return settings.data_dir / "document_extractions" / f"{row['doc_id']}.json"


def _document_text(row) -> str:
    """Read text from the stored source, falling back to the extraction sidecar."""
    stored_path = row["stored_path"]
    if stored_path:
        path = Path(stored_path).expanduser()
        if path.exists():
            text = read_document_text(path)
            if text.strip():
                return text
    sidecar = _sidecar_path(row)
    if sidecar.exists():
        try:
            return json.loads(sidecar.read_text(encoding="utf-8")).get("raw_text") or ""
        except (OSError, TypeError, ValueError):
            return ""
    return ""


def _reindex_row(connection, row) -> None:
    """Rebuild one document's chunks and refresh its auto-detected metadata."""
    doc_id = row["doc_id"]
    display_name = row["filename"]
    source_text = _document_text(row)
    if not source_text.strip():
        raise ValueError("No stored source or extraction text is available.")
    detected_type = classify_document_type(source_text, display_name)
    current_type = row["doc_type"]
    resolved_type = detected_type if detected_type != "other" or current_type in {None, "", "auto", "other"} else current_type
    resolved_course = extract_course_code(source_text, display_name) or row["course_code"]
    stored_path = row["stored_path"]
    path = Path(stored_path).expanduser() if stored_path else None
    extracted = parse_document(str(path), doc_type_hint=resolved_type) if path and path.exists() else None
    raw_text = extracted.raw_text if extracted is not None else source_text
    pages, chunks = _prepare_chunks(raw_text, display_name)
    collection = get_collection()
    collection.delete(where={"$and": [{"doc_id": doc_id}, {"kind": "document"}]})
    _upsert_chunks(doc_id, chunks, resolved_type, resolved_course, display_name)
    if extracted is not None:
        extraction_path = _write_extraction(doc_id, extracted)
        metadata = {
            "extractor_used": extracted.extractor_used,
            "warnings": extracted.warnings,
            "extraction_path": str(extraction_path),
            "fields": [field.model_dump(mode="json") for field in extracted.fields],
        }
        metadata_json = json.dumps(metadata)
    else:
        metadata_json = row["metadata_json"]
    connection.execute(
        "UPDATE documents SET doc_type=?, course_code=?, page_count=?, chunk_count=?, metadata_json=? WHERE doc_id=?",
        (resolved_type, resolved_course, len(pages), len(chunks), metadata_json, doc_id),
    )


def update_document_type(doc_id: str, doc_type: str = "auto") -> dict | None:
    """Correct a stored document type and update its Chroma metadata."""
    connection = init_connection(settings.db_path)
    try:
        row = connection.execute(
            "SELECT doc_id,filename,doc_type,course_code,stored_path,metadata_json FROM documents WHERE doc_id=?",
            (doc_id,),
        ).fetchone()
        if not row:
            return None
        source_text = _document_text(row)
        resolved_type = _detected_type(source_text, row["filename"], doc_type)
        resolved_course = extract_course_code(source_text, row["filename"]) or row["course_code"]
        connection.execute(
            "UPDATE documents SET doc_type=?, course_code=? WHERE doc_id=?",
            (resolved_type, resolved_course, doc_id),
        )
        connection.commit()
    finally:
        connection.close()
    collection = get_collection()
    document_filter = {"$and": [{"doc_id": doc_id}, {"kind": "document"}]}
    stored = collection.get(where=document_filter, include=["metadatas"])
    ids = stored.get("ids") or []
    if ids:
        metadatas = []
        for metadata in stored.get("metadatas") or []:
            updated = dict(metadata or {})
            updated["doc_type"] = resolved_type
            updated["course_code"] = resolved_course or ""
            metadatas.append(updated)
        collection.update(ids=ids, metadatas=metadatas)
    return {"doc_id": doc_id, "doc_type": resolved_type, "course_code": resolved_course}


def reindex_all() -> dict:
    """Rebuild every stored document's chunks, preserving SHA-256 dedupe rows."""
    connection = init_connection(settings.db_path)
    summary = {"reindexed": 0, "skipped": 0, "failed": []}
    try:
        rows = connection.execute(
            "SELECT doc_id,filename,doc_type,course_code,stored_path,metadata_json FROM documents ORDER BY doc_id"
        ).fetchall()
        for row in rows:
            try:
                if not _document_text(row).strip():
                    summary["skipped"] += 1
                    continue
                _reindex_row(connection, row)
                summary["reindexed"] += 1
            except Exception as exc:
                summary["failed"].append({"doc_id": row["doc_id"], "error": str(exc)})
        connection.commit()
    finally:
        connection.close()
    return summary


def index_calendar_event(event_id: int, doc_id: str, event_type: str, text: str) -> None:
    """Index a natural-language event line for semantic lookup."""
    collection = get_collection()
    collection.upsert(
        ids=[f"calendar_event_{event_id}"],
        documents=[text],
        metadatas=[{"kind": "calendar_event", "event_id": event_id, "doc_id": doc_id, "event_type": event_type, "page": 0}],
    )


def delete_document(doc_id: str) -> bool:
    """Delete SQLite data first, then remove document and calendar vectors."""
    connection = init_connection(settings.db_path)
    try:
        row = connection.execute("SELECT metadata_json FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        cursor = connection.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
        connection.commit()
    finally:
        connection.close()
    if cursor.rowcount:
        if row:
            try:
                sidecar = json.loads(row["metadata_json"] or "{}").get("extraction_path")
                extraction_root = (settings.data_dir / "document_extractions").resolve()
                if sidecar and Path(sidecar).resolve().parent == extraction_root:
                    Path(sidecar).unlink(missing_ok=True)
            except (OSError, ValueError, TypeError):
                pass
        collection = get_collection()
        collection.delete(where={"doc_id": doc_id})
    return cursor.rowcount > 0


def reconcile() -> int:
    """Remove Chroma records whose document id is absent from SQLite."""
    connection = get_connection(settings.db_path)
    try:
        live_ids = {row[0] for row in connection.execute("SELECT doc_id FROM documents")}
    finally:
        connection.close()
    collection = get_collection()
    all_records = collection.get(include=["metadatas"])
    orphan_ids = [record_id for record_id, metadata in zip(all_records["ids"], all_records["metadatas"] or []) if metadata.get("doc_id") not in live_ids]
    if orphan_ids:
        collection.delete(ids=orphan_ids)
    return len(orphan_ids)


if __name__ == "__main__":
    print(json.dumps(reindex_all(), indent=2))
