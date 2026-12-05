"""Upload registration and ingestion orchestration services."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from campus_chief.config import settings
from campus_chief.knowledge.store import ingest_document
from db.db import init_connection


def sha256_bytes(content: bytes) -> str:
    """Return the deterministic sha256 identity for uploaded bytes."""
    return hashlib.sha256(content).hexdigest()


def find_document_by_sha(digest: str, db_path: str | Path | None = None) -> dict | None:
    """Return the registered document for a sha256 digest, if any."""
    connection = init_connection(db_path or settings.db_path)
    try:
        row = connection.execute(
            "SELECT doc_id, filename, doc_type, sha256, ingested_at FROM documents WHERE sha256=?",
            (digest,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def document_has_calendar_events(doc_id: str, db_path: str | Path | None = None) -> bool:
    """Return whether a document has committed calendar events."""
    connection = init_connection(db_path or settings.db_path)
    try:
        return connection.execute(
            "SELECT 1 FROM calendar_events WHERE source_doc_id=? LIMIT 1", (doc_id,)
        ).fetchone() is not None
    finally:
        connection.close()


async def register_upload(filename: str, content: bytes, doc_type: str) -> tuple[str, Path]:
    """Store bytes under their deterministic document identity and register them."""
    digest = sha256_bytes(content)
    doc_id = "doc_" + digest[:16]
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{doc_id}.pdf"
    path.write_bytes(content)
    connection = init_connection(settings.db_path)
    try:
        existing = connection.execute("SELECT doc_id FROM documents WHERE sha256=?", (digest,)).fetchone()
        if existing:
            return existing["doc_id"], path
        connection.execute(
            "INSERT INTO documents(doc_id,filename,doc_type,sha256,stored_path) VALUES(?,?,?,?,?)",
            (doc_id, filename, doc_type, digest, str(path)),
        )
        connection.commit()
        return doc_id, path
    finally:
        connection.close()


async def register_calendar_upload(filename: str, content: bytes) -> tuple[str, Path]:
    """Store calendar bytes and register their deterministic document identity."""
    return await register_upload(filename, content, "academic_calendar")


async def register_timetable_upload(filename: str, content: bytes) -> tuple[str, Path]:
    """Store timetable bytes and register their deterministic document identity."""
    return await register_upload(filename, content, "class_timetable")


def ingest_uploaded_pdf(filename: str, content: bytes, doc_type: str = "auto", course_code: str | None = None) -> dict:
    """Persist an upload, auto-classify it, and ingest it into the knowledge base."""
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid4().hex}.pdf"
    path.write_bytes(content)
    result = ingest_document(path, doc_type, course_code, source_name=filename)
    if not result.get("inserted"):
        path.unlink(missing_ok=True)
    return result
