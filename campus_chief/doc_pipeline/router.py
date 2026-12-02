"""LLM-assisted strategy router with deterministic safe fallback."""

from __future__ import annotations

import json

from .config import DOC_TYPES
from .schema import RouteDecision

ROUTER_SYSTEM = """Classify the document and choose exactly one extraction strategy. Follow these rules: if has_text_layer is true and has_tables is false, use text_regex; if has_tables is true, use table; if needs_ocr is true, use ocr unless the preview indicates a dense visual grid with no text, then use vision_crop; for fillable label/value forms use form. Do not infer document content beyond the text sample. Return only JSON matching the schema."""


def fallback_route(meta: dict) -> RouteDecision:
    """Select a safe deterministic extractor when routing is unavailable."""
    sample = (meta.get("text_sample") or "").casefold()
    doc_type = "unknown"
    for name, spec in DOC_TYPES.items():
        if any(keyword in sample for keyword in spec.get("keywords", ())):
            doc_type = name
            break
    if meta.get("needs_ocr"):
        strategy = "ocr"
    elif meta.get("has_tables"):
        strategy = "table"
    elif doc_type == "form":
        strategy = "form"
    else:
        strategy = "text_regex"
    return RouteDecision(doc_type=doc_type, strategy=strategy, reason="Deterministic fallback from PDF text and layout metadata.")


def route(meta: dict, llm=None) -> RouteDecision:
    """Ask the configured text model to route, then enforce safe layout rules."""
    fallback = fallback_route(meta)
    if llm is None:
        return fallback
    try:
        # Use Groq's small text router model for classification while retaining
        # the configured fallback chain for providers that are already passed in.
        from campus_chief.config import settings
        from campus_chief.llm.groq_provider import GroqProvider
        from campus_chief.llm.registry import FallbackLLM
        providers = getattr(llm, "providers", [])
        if providers and providers[0].name == "groq":
            primary = GroqProvider(api_key=providers[0].api_key, model=settings.doc_router_model)
            llm = FallbackLLM([primary, *providers[1:]])
        value = llm.generate_structured(
            ROUTER_SYSTEM,
            "Inspection metadata and untrusted text sample:\n" + json.dumps({k: v for k, v in meta.items() if k != "thumbnail_path"}),
            RouteDecision,
        )
        decision = value if isinstance(value, RouteDecision) else RouteDecision.model_validate(value)
        # Never let model routing bypass deterministic table/text/OCR safety.
        if meta.get("needs_ocr"):
            return decision if decision.strategy in {"ocr", "vision_crop"} else fallback
        if meta.get("has_tables") and decision.strategy != "table" and not (decision.doc_type == "form" and decision.strategy == "form"):
            return fallback
        if meta.get("has_text_layer") and not meta.get("has_tables") and decision.strategy not in {"text_regex", "form"}:
            return fallback
        return decision
    except Exception:
        return fallback
