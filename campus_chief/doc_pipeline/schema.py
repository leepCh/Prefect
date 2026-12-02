"""Normalized document extraction result shared by every extractor."""

from typing import Any, Literal
from pydantic import BaseModel, Field as PydanticField


class Field(BaseModel):
    name: str
    value: Any
    confidence: float = PydanticField(ge=0, le=1)
    source: Literal["text", "table", "ocr", "vision"]


class ExtractedDocument(BaseModel):
    doc_type: str
    raw_text: str | None = None
    tables: list[list[list[str]]] | None = None
    fields: list[Field] = PydanticField(default_factory=list)
    raw_fields: list[Field] = PydanticField(default_factory=list)
    diagnostics: list[dict[str, Any]] = PydanticField(default_factory=list)
    warnings: list[str] = PydanticField(default_factory=list)
    extractor_used: str


class RouteDecision(BaseModel):
    doc_type: Literal["academic_calendar", "invoice", "scanned_letter", "form", "table_report", "contract", "unknown"]
    strategy: Literal["text_regex", "table", "ocr", "vision_crop", "form"]
    reason: str
