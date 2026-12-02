"""Text-layer extraction with configurable common field patterns."""

import re
import fitz

from ..schema import ExtractedDocument, Field
from .base import Extractor
from ..config import COMMON_REGEX_RULES, DOC_TYPES


class TextRegexExtractor(Extractor):
    name = "text_regex"

    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        if meta.get("mime") == "docx":
            from docx import Document
            document = Document(path)
            texts = [paragraph.text for paragraph in document.paragraphs]
            texts.extend(" | ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows)
        elif meta.get("mime") == "pdf":
            with fitz.open(path) as pdf:
                texts = [page.get_text("text") for page in pdf]
        else:
            texts = []
        raw = "\n\f\n".join(texts)
        fields = []
        patterns = DOC_TYPES.get(doc_type, {}).get("regex_rules", COMMON_REGEX_RULES)
        for name, pattern in patterns:
            for value in dict.fromkeys(re.findall(pattern, raw, re.IGNORECASE)):
                fields.append(Field(name=name, value=value, confidence=0.85, source="text"))
        return ExtractedDocument(doc_type=doc_type, raw_text=raw, fields=fields, extractor_used=self.name,
                                 warnings=[] if raw.strip() else ["No selectable text found."])
