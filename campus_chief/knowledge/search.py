"""Hybrid BM25 + embedding search over all indexed document chunks."""

from __future__ import annotations

import logging
import math
import os
import re

from campus_chief.config import settings
from campus_chief.knowledge.store import get_collection
from db.db import get_connection

log = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an the is are am was were be been being of to in on for and or what when where "
    "how who which why do does did i my me we you your it its this that these those with "
    "at by from as if then than so about into over after before".split()
)
_GENERIC_TERMS = frozenset(
    "campus college university institute student students department course courses class "
    "classes tell please give know something anything information info".split()
)
_SEMANTIC_MIN_SCORE = 0.25
_RRF_K = 60
_TYPE_BOOST_RRF = 0.25
_TYPE_HINTS = (
    (("syllabus", "syllabi", "course plan", "course outline", "grading policy"), {"course_plan"}),
    (("assignment", "homework", "submission"), {"assignment_pdf"}),
    (("calendar", "holiday", "semester dates"), {"academic_calendar"}),
    (("timetable", "time table", "class schedule"), {"class_timetable"}),
    (("handbook", "ordinance", "regulation", "code of conduct"), {"handbook", "ordinance_rules"}),
    (("profile", "roll number", "registration number", "personal details"), {"profile", "past_form_answer", "form"}),
    (("grade card", "transcript", "marksheet", "marks"), {"grade_card"}),
)


def _where(doc_ids: list[str]) -> dict:
    """Build the Chroma filter for all preselected document chunks."""
    return {"$and": [{"doc_id": {"$in": doc_ids}}, {"kind": "document"}]}


def _hinted_types(query: str) -> set[str]:
    """Return document types mentioned by the query for an RRF tie-breaker."""
    text = (query or "").casefold()
    hinted: set[str] = set()
    for phrases, types in _TYPE_HINTS:
        if any(phrase in text for phrase in phrases):
            hinted.update(types)
    return hinted


def _tokens(text: str) -> list[str]:
    """Tokenize text for lexical matching."""
    return _TOKEN_RE.findall((text or "").casefold())


def _meaningful_query_terms(query: str) -> list[str]:
    """Return non-generic query terms that indicate a real lexical match."""
    return [term for term in _tokens(query) if term not in _STOPWORDS and term not in _GENERIC_TERMS]


def _term_matches(term: str, token: str) -> bool:
    """Match simple plurals and inflections with a conservative prefix check."""
    if term == token:
        return True
    stem = min(4, len(term), len(token))
    return stem >= 3 and term[:stem] == token[:stem]


def _bm25_scores(query: str, documents: list[str]) -> list[float]:
    """Compute a dependency-free BM25 score for every document."""
    query_terms = [term for term in _tokens(query) if term not in _STOPWORDS]
    if not query_terms or not documents:
        return [0.0 for _ in documents]
    corpus = [_tokens(document) for document in documents]
    count = len(corpus)
    average_length = sum(len(tokens) for tokens in corpus) / max(1, count)
    document_frequency: dict[str, int] = {}
    for tokens in corpus:
        for term in set(tokens):
            document_frequency[term] = document_frequency.get(term, 0) + 1
    scores = []
    for tokens in corpus:
        score = 0.0
        length = len(tokens)
        for term in query_terms:
            frequency = tokens.count(term)
            if not frequency:
                continue
            matches = document_frequency.get(term, 0)
            idf = math.log(1 + (count - matches + 0.5) / (matches + 0.5))
            score += idf * (frequency * 2.5) / (frequency + 1.5 * (1 - 0.75 + 0.75 * length / max(1.0, average_length)))
        scores.append(score)
    return scores


def _has_meaningful_lexical_match(query: str, document: str) -> bool:
    """Return whether a document contains a non-generic query term."""
    terms = _meaningful_query_terms(query)
    if not terms:
        return False
    tokens = set(_tokens(document))
    return any(_term_matches(term, token) for term in terms for token in tokens)


def _trace(query: str, results: list[dict], route: str) -> None:
    """Log retrieval details when explicitly requested for debugging."""
    if os.getenv("DEBUG_RETRIEVAL") != "1":
        return
    log.warning("retrieval route=%s query=%r kept=%d", route, query, len(results))
    for item in results:
        log.warning(
            "retrieval chunk doc=%s page=%s score=%.3f text=%r",
            item.get("filename"),
            item.get("page"),
            float(item.get("score") or 0.0),
            (item.get("text") or "")[:80],
        )


def search_knowledge_base(
    query: str,
    doc_type: str | None = None,
    course_code: str | None = None,
    k: int = 4,
) -> dict:
    """Search all documents; legacy doc_type/course_code args are ignored."""
    _ = doc_type, course_code
    connection = get_connection(settings.db_path)
    try:
        docs = {row["doc_id"]: row["filename"] for row in connection.execute("SELECT doc_id,filename FROM documents")}
    finally:
        connection.close()
    if not docs:
        return {"results": [], "fallback": False}

    collection = get_collection()
    where = _where(list(docs))
    try:
        stored = collection.get(where=where, include=["documents", "metadatas"])
    except Exception as exc:
        log.warning("retrieval collection get failed: %s", exc)
        return {"results": [], "fallback": False}
    ids = stored.get("ids") or []
    documents = stored.get("documents") or []
    metadatas = stored.get("metadatas") or []
    if not ids:
        _trace(query, [], "documents")
        return {"results": [], "fallback": False}

    try:
        semantic = collection.query(
            query_texts=[query],
            n_results=min(15, len(ids)),
            where=where,
        )
    except Exception as exc:
        log.warning("retrieval embedding query failed: %s", exc)
        semantic = {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}
    semantic_ids = semantic.get("ids", [[]])[0] if semantic.get("ids") else []
    semantic_distances = semantic.get("distances", [[]])[0] if semantic.get("distances") else []
    semantic_scores = {item_id: 1.0 - float(distance) for item_id, distance in zip(semantic_ids, semantic_distances)}
    hinted_types = _hinted_types(query)
    boost = _TYPE_BOOST_RRF / (_RRF_K + 1)

    lexical = _bm25_scores(query, documents)
    semantic_ranked = sorted(ids, key=lambda item_id: semantic_scores.get(item_id, -1.0), reverse=True)
    lexical_ranked = [ids[index] for index in sorted(range(len(ids)), key=lambda index: lexical[index], reverse=True)]
    semantic_rank = {item_id: rank for rank, item_id in enumerate(semantic_ranked)}
    lexical_rank = {item_id: rank for rank, item_id in enumerate(lexical_ranked)}

    candidates = []
    for index, item_id in enumerate(ids):
        document = documents[index]
        metadata = metadatas[index] or {}
        score = semantic_scores.get(item_id, 0.0)
        meaningful = _has_meaningful_lexical_match(query, document)
        if score < _SEMANTIC_MIN_SCORE and not (meaningful and lexical[index] > 0):
            continue
        combined = 1.0 / (_RRF_K + semantic_rank[item_id] + 1) + 1.0 / (_RRF_K + lexical_rank[item_id] + 1)
        if metadata.get("doc_type") in hinted_types:
            combined += boost
        filename = docs.get(metadata.get("doc_id"))
        if filename is None:
            continue
        candidates.append({
            "text": document,
            "doc_id": metadata.get("doc_id"),
            "filename": filename,
            "page": metadata.get("page", 0),
            "section": metadata.get("section"),
            "doc_type": metadata.get("doc_type"),
            "score": round(score, 4),
            "combined_score": round(combined, 6),
            "citation": f"{filename} p.{metadata.get('page', 0)}",
        })
    candidates.sort(key=lambda item: item["combined_score"], reverse=True)
    results = candidates[: max(1, min(k, 10))]
    _trace(query, results, "documents")
    return {"results": results, "fallback": False}
