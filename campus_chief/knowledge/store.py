"""SQLite/Chroma document ingestion and deletion operations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

from campus_chief.config import settings
from campus_chief.knowledge.chunking import ExtractedPage, chunk_pages
from campus_chief.doc_pipeline import parse_document
from db.db import get_connection, init_connection

COLLECTION_NAME = "student_knowledge_base"


def get_collection() -> Any:
    """Return the persistent cosine collection with Chroma's default embedder."""
    client = chromadb.PersistentClient(path=str(settings.data_dir / "chroma_db"))
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=DefaultEmbeddingFunction(),
    )


def ingest_document(file: str | Path, doc_type: str, course_code: str | None = None) -> dict:
    """Extract, index and register a PDF idempotently by SHA-256."""
    path = Path(file)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    connection = init_connection(settings.db_path)
    try:
        existing = connection.execute("SELECT doc_id FROM documents WHERE sha256=?", (digest,)).fetchone()
        if existing:
            return {"doc_id": existing["doc_id"], "inserted": False}
    finally:
        connection.close()
    doc_id = "doc_" + digest[:16]
    extracted = parse_document(str(path), doc_type_hint=doc_type)
    if not extracted.raw_text or not extracted.raw_text.strip():
        raise ValueError("No text could be extracted from this PDF. If it is scanned, install Tesseract OCR and retry.")
    pages = [ExtractedPage(i, page_text, len(page_text), bool(extracted.tables))
             for i, page_text in enumerate(extracted.raw_text.split("\f"), start=1)]
    chunks = chunk_pages(pages)
    collection = get_collection()
    metadata = [{
        "doc_id": doc_id,
        "doc_type": doc_type,
        "course_code": course_code or "",
        "filename": path.name,
        "page": chunk["page"],
        "chunk_index": chunk["chunk_index"],
        "kind": "document",
    } for chunk in chunks]
    if chunks:
        collection.upsert(ids=[f"{doc_id}_p{c['page']}_c{c['chunk_index']}" for c in chunks], documents=[c["text"] for c in chunks], metadatas=metadata)
    connection = init_connection(settings.db_path)
    try:
        extraction_dir = settings.data_dir / "document_extractions"
        extraction_dir.mkdir(parents=True, exist_ok=True)
        extraction_path = extraction_dir / f"{doc_id}.json"
        extraction_path.write_text(extracted.model_dump_json(indent=2), encoding="utf-8")
        metadata = {"extractor_used": extracted.extractor_used, "warnings": extracted.warnings,
                    "extraction_path": str(extraction_path), "fields": [field.model_dump(mode="json") for field in extracted.fields]}
        connection.execute(
            "INSERT INTO documents(doc_id,filename,doc_type,course_code,sha256,page_count,chunk_count,stored_path,metadata_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (doc_id, path.name, doc_type, course_code, digest, len(pages), len(chunks), str(path.resolve()), json.dumps(metadata)),
        )
        connection.commit()
    except Exception:
        if 'extraction_path' in locals() and extraction_path.exists():
            extraction_path.unlink()
        if chunks:
            collection.delete(where={"doc_id": doc_id})
        raise
    finally:
        connection.close()
    return {"doc_id": doc_id, "inserted": True, "page_count": len(pages), "chunk_count": len(chunks)}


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
