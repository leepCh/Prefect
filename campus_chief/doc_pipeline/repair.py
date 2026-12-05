"""Constrained repair for low-confidence deterministic extraction results."""

import json
import re
import os
from typing import Literal
from pydantic import BaseModel, ConfigDict

from campus_chief.config import settings
from campus_chief.llm.groq_provider import GroqProvider
from campus_chief.llm.registry import FallbackLLM
from .config import LOW_CONFIDENCE
from .schema import ExtractedDocument, Field as ExtractedField


class RepairedFields(BaseModel):
    """One-string strict schema; the embedded field array is validated locally."""
    model_config = ConfigDict(extra="forbid")
    fields_json: str


class RepairField(BaseModel):
    """Validated member of the JSON array returned by the repair model."""
    model_config = ConfigDict(extra="forbid")
    name: str
    value: str
    confidence: float
    source: Literal["text", "table", "ocr", "vision"]


def needs_repair(document: ExtractedDocument) -> bool:
    if not document.raw_text:
        return False
    if any(field.confidence < LOW_CONFIDENCE for field in document.fields):
        return True
    if document.doc_type == "academic_calendar":
        events = [field for field in document.fields if field.name == "events" and isinstance(field.value, list) and field.value]
        if events:
            return any(float(event.get("confidence", 1)) < LOW_CONFIDENCE for field in events for event in field.value if isinstance(event, dict))
        return bool(re.search(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{4}\b|\b\d{4}-\d{1,2}-\d{1,2}\b", document.raw_text))
    if document.doc_type == "class_timetable":
        candidates = [field for field in document.fields if field.name == "slots" and isinstance(field.value, list) and field.value]
        return not candidates
    return not document.fields


def _repair_llm(llm):
    """Use GPT-OSS for structured repair while reserving Qwen for vision."""
    providers = getattr(llm, "providers", [])
    groq = next((provider for provider in providers if provider.name == "groq"), None)
    if groq is None and getattr(llm, "name", None) == "groq":
        groq = llm
    if groq is None:
        return llm
    provider = GroqProvider(
        api_key=groq.api_key,
        model=os.getenv("DOC_REPAIR_MODEL") or settings.doc_repair_model,
    )
    provider.json_object_mode = False
    provider.strict_json_schema = True
    alternatives = [item for item in providers if item.name != "groq"]
    return FallbackLLM([provider, *alternatives])


def repair(document: ExtractedDocument, llm) -> ExtractedDocument:
    """Attempt schema-validated normalization; preserve raw output on failure."""
    repair_llm = _repair_llm(llm)
    model = getattr(repair_llm, "model", None)
    providers = getattr(repair_llm, "providers", [])
    if providers:
        model = getattr(providers[0], "model", model)
    document.diagnostics.append({"stage": "repair", "status": "started", "model": model or "configured provider"})
    try:
        system = "Normalize the extracted fields. Do not invent values. Missing values must be omitted. Preserve original strings, especially dates and amounts. Return fields_json as a JSON-encoded array of objects with name, value (string; serialize list/object values as JSON text), confidence (0.0-1.0), and source (text/table/ocr/vision)."
        if document.doc_type == "academic_calendar":
            system += " For academic calendars, extract only events whose exact date is explicitly mapped in the raw text/table. Understand month grids by matching the day cell and its adjacent event cell. Relative phrases such as 'Third Week of July' are not exact dates and must be omitted. Include an events field whose value is a JSON-encoded array of CalendarEventDraft objects with title, event_type, start_date, end_date, all_day, source_page, confidence, and evidence. Use YYYY-MM-DD."
        if document.doc_type == "class_timetable":
            system += " For class timetables, map columns by their header names (Day, Time, Course Code, Course Name, Type, Room, Instructor). Never concatenate cells or take a value from the wrong column. Include a slots field whose value is a JSON-encoded array of objects with weekday (0=Monday..6=Sunday), start_time and end_time in 24-hour HH:MM, course_code, course_name, slot_type (lecture/lab/tutorial/other), room, instructor, notes, page and source_text. Do not guess an ambiguous AM/PM time; omit that row instead. Effective dates must come from explicit text only."
        fixed = repair_llm.generate_structured(
            system,
            "Document type: " + document.doc_type + "\nRaw extraction:\n" + (document.raw_text or "")[:60000]
            + "\nExisting fields:\n" + json.dumps([field.model_dump(mode="json") for field in document.fields], ensure_ascii=False),
            RepairedFields,
        )
        validated = fixed if isinstance(fixed, RepairedFields) else RepairedFields.model_validate(fixed)
        raw_fields = json.loads(validated.fields_json)
        if not isinstance(raw_fields, list):
            raise ValueError("fields_json must contain a JSON array")
        if raw_fields:
            repaired = []
            for raw_field in raw_fields:
                field = RepairField.model_validate(raw_field)
                try:
                    value = json.loads(field.value)
                except (json.JSONDecodeError, TypeError):
                    value = field.value
                repaired.append(ExtractedField(name=field.name, value=value, confidence=field.confidence, source=field.source))
            document.fields = repaired
            document.warnings = [warning for warning in document.warnings if "No exact event dates" not in warning and "No date-bearing calendar rows" not in warning]
            document.diagnostics[-1]["status"] = "succeeded"
            document.diagnostics[-1]["fields_returned"] = len(repaired)
        else:
            document.warnings.append("LLM repair returned no fields; kept deterministic extraction.")
            document.diagnostics[-1]["status"] = "empty"
    except Exception as exc:
        document.warnings.append(f"LLM repair failed; kept deterministic extraction: {exc}")
        document.diagnostics[-1]["status"] = "failed"
        document.diagnostics[-1]["error"] = str(exc)[:500]
    return document
