"""PDF table extraction using pdfplumber, retaining original cell grids."""

import pdfplumber

from ..schema import ExtractedDocument, Field
from .base import Extractor
from .text_regex import TextRegexExtractor


class TableExtractor(Extractor):
    name = "table"

    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        tables: list[list[list[str]]] = []
        text_pages: list[str] = []
        if meta.get("mime") == "docx":
            from docx import Document
            document = Document(path)
            for table in document.tables:
                tables.append([[cell.text.strip() for cell in row.cells] for row in table.rows])
            text_pages = [paragraph.text for paragraph in document.paragraphs]
            return ExtractedDocument(doc_type=doc_type, raw_text="\n".join(text_pages), tables=tables or None,
                                     fields=[Field(name="tables", value=tables, confidence=0.98, source="table")] if tables else [],
                                     extractor_used=self.name, warnings=[] if tables else ["No table found; use text extraction."])
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                text_pages.append(page.extract_text() or "")
                for table in page.extract_tables() or []:
                    rows = [[(cell or "").strip() for cell in row] for row in table]
                    if any(any(cell for cell in row) for row in rows):
                        tables.append(rows)
        raw = "\n\f\n".join(text_pages)
        if not tables:
            result = TextRegexExtractor().run(path, meta, doc_type)
            result.warnings.append("No table grid was extracted; used selectable-text fallback.")
            return result
        fields = [Field(name="tables", value=tables, confidence=0.95, source="table")]
        return ExtractedDocument(doc_type=doc_type, raw_text=raw, tables=tables, fields=fields, extractor_used=self.name)
