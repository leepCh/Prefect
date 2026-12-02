"""Upload registration and ingestion orchestration services."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from campus_chief.config import settings
from campus_chief.knowledge.store import ingest_document
from db.db import init_connection


async def register_calendar_upload(filename: str, content: bytes) -> tuple[str, Path]:
    """Store calendar bytes and register their deterministic document identity."""
    digest = hashlib.sha256(content).hexdigest()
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
            (doc_id, filename, "academic_calendar", digest, str(path)),
        )
        connection.commit()
        return doc_id, path
    finally:
        connection.close()


def ingest_uploaded_pdf(filename: str, content: bytes, doc_type: str, course_code: str | None = None) -> dict:
    """Persist a non-calendar upload and ingest it into the knowledge base."""
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid4().hex}.pdf"
    path.write_bytes(content)
    result = ingest_document(path, doc_type, course_code)
    if not result.get("inserted"):
        path.unlink(missing_ok=True)
    return result
