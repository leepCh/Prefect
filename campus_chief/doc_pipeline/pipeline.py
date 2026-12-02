"""Inspect, route, deterministically extract and validate a document."""

from __future__ import annotations

from time import perf_counter

from .config import DOC_TYPES
from .extractors.form import FormExtractor
from .extractors.ocr import OCRExtractor
from .extractors.table import TableExtractor
from .extractors.text_regex import TextRegexExtractor
from .extractors.vision_crop import VisionCropExtractor
from .ingest import inspect
from .repair import needs_repair, repair
from .router import route
from .schema import ExtractedDocument

EXTRACTOR_MAP = {
    "text_regex": TextRegexExtractor,
    "table": TableExtractor,
    "ocr": OCRExtractor,
    "form": FormExtractor,
}


def parse_document(path: str, doc_type_hint: str | None = None, *, llm=None, strategy_override: str | None = None, academic_year_hint: str | None = None) -> ExtractedDocument:
    """Return the unified extraction result for one PDF."""
    started = perf_counter()
    meta = inspect(path)
    diagnostics = [{
        "stage": "inspect", "status": "done", "mime": meta["mime"], "pages": meta["pages"],
        "has_text_layer": meta["has_text_layer"], "has_tables": meta["has_tables"], "needs_ocr": meta["needs_ocr"],
    }]
    if doc_type_hint:
        spec = DOC_TYPES.get(doc_type_hint, {})
        strategy = strategy_override or spec.get("default_strategy", "table" if meta["has_tables"] else "text_regex")
        if meta["needs_ocr"] and not strategy_override:
            strategy = "ocr"
        decision = {"doc_type": doc_type_hint, "strategy": strategy}
        diagnostics.append({"stage": "route", "status": "done", "doc_type": doc_type_hint, "strategy": strategy, "reason": "Document type was selected in the UI/API."})
    else:
        decision = route(meta, llm)
    doc_type = decision["doc_type"] if isinstance(decision, dict) else decision.doc_type
    strategy = decision["strategy"] if isinstance(decision, dict) else decision.strategy
    if not doc_type_hint:
        diagnostics.append({"stage": "route", "status": "done", "doc_type": doc_type, "strategy": strategy,
                            "reason": decision.reason if hasattr(decision, "reason") else "LLM-selected strategy."})
    if strategy == "vision_crop":
        result = VisionCropExtractor(llm).run(path, meta, doc_type)
    else:
        extractor_type = EXTRACTOR_MAP.get(strategy)
        if extractor_type is None:
            result = ExtractedDocument(doc_type=doc_type, extractor_used=strategy, warnings=[f"Unknown extraction strategy: {strategy}"])
        else:
            result = extractor_type().run(path, meta, doc_type)
    diagnostics.append({"stage": "extract", "status": "done", "extractor": result.extractor_used,
                        "raw_text_chars": len(result.raw_text or ""), "table_count": len(result.tables or []),
                        "fields_before_normalization": len(result.fields), "duration_ms": round((perf_counter() - started) * 1000, 1)})
    normalizer = DOC_TYPES.get(doc_type, {}).get("normalizer")
    if normalizer and result.raw_text:
        normalizer(result, academic_year_hint)
    result.raw_fields = [field.model_copy(deep=True) for field in result.fields]
    result.diagnostics = diagnostics
    if llm is not None and needs_repair(result):
        result = repair(result, llm)
    else:
        if llm is None:
            reason = "No LLM configured."
        elif doc_type == "academic_calendar" and not any(field.name == "events" and field.value for field in result.fields):
            reason = "No exact calendar dates were found; AI was skipped to avoid inventing dates."
        else:
            reason = "Deterministic extraction produced exact, high-confidence fields."
        result.diagnostics.append({"stage": "repair", "status": "skipped", "reason": reason})
    result.diagnostics.append({"stage": "complete", "status": "done", "event_count": sum(len(field.value) for field in result.fields if field.name == "events" and isinstance(field.value, list)),
                              "duration_ms": round((perf_counter() - started) * 1000, 1)})
    return result
