"""SQLite-filtered semantic search over Chroma chunks."""

from __future__ import annotations

from campus_chief.config import settings
from campus_chief.knowledge.store import get_collection
from db.db import get_connection


def _where(doc_ids: list[str], doc_type: str | None, course_code: str | None) -> dict:
    """Build Chroma metadata filters for preselected document ids."""
    clauses: list[dict] = [{"doc_id": {"$in": doc_ids}}]
    if doc_type:
        clauses.append({"doc_type": doc_type})
    if course_code:
        clauses.append({"course_code": course_code})
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def search_knowledge_base(query: str, doc_type: str | None = None, course_code: str | None = None, k: int = 4) -> dict:
    """Filter candidate documents in SQLite, then perform semantic search."""
    connection = get_connection(settings.db_path)
    try:
        clauses, params = [], []
        if doc_type:
            clauses.append("doc_type=?")
            params.append(doc_type)
        if course_code:
            clauses.append("course_code=?")
            params.append(course_code)
        sql = "SELECT doc_id,filename FROM documents" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        docs = {row["doc_id"]: row["filename"] for row in connection.execute(sql, params)}
        fallback = False
        if not docs and doc_type == "course_plan":
            docs = {row["doc_id"]: row["filename"] for row in connection.execute("SELECT doc_id,filename FROM documents")}
            fallback = True
    finally:
        connection.close()
    if not docs:
        return {"results": [], "fallback": fallback}
    collection = get_collection()
    result = collection.query(query_texts=[query], n_results=min(k, max(1, len(docs) * 10)), where=_where(list(docs), doc_type if not fallback else None, course_code))
    results = []
    for text, metadata, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        filename = docs.get(metadata["doc_id"])
        if filename is not None:
            results.append({"text": text, "doc_id": metadata["doc_id"], "filename": filename, "page": metadata["page"], "score": 1.0 - distance, "citation": f"{filename} p.{metadata['page']}"})
    return {"results": results, "fallback": fallback}
