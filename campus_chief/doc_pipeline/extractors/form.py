"""Form extraction from label/value words and their PDF coordinates."""

import re
import pdfplumber

from ..schema import ExtractedDocument, Field
from .base import Extractor


class FormExtractor(Extractor):
    name = "form"

    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        raw_pages: list[str] = []
        fields: list[Field] = []
        with pdfplumber.open(path) as pdf:
            for page_no, page in enumerate(pdf.pages, start=1):
                words = page.extract_words() or []
                raw_pages.append(page.extract_text() or "")
                lines: dict[int, list[dict]] = {}
                for word in words:
                    lines.setdefault(round(word["top"] / 4), []).append(word)
                for line in lines.values():
                    line.sort(key=lambda item: item["x0"])
                    text = " ".join(item["text"] for item in line)
                    match = re.match(r"\s*([A-Za-z][A-Za-z /()-]{1,50})\s*[:：]\s*(.*?)\s*$", text)
                    if match and match.group(2).strip():
                        fields.append(Field(name=match.group(1).strip().lower().replace(" ", "_"), value=match.group(2).strip(), confidence=0.82, source="text"))
        return ExtractedDocument(doc_type=doc_type, raw_text="\n\f\n".join(raw_pages), fields=fields, extractor_used=self.name,
                                 warnings=[] if fields else ["No same-line label/value pairs found."])
