"""Optional Tesseract OCR fallback for image-only PDF pages."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import csv
from io import StringIO
from pathlib import Path
import fitz

from ..schema import ExtractedDocument, Field
from .base import Extractor


class OCRExtractor(Extractor):
    name = "ocr"

    @staticmethod
    def _read_tsv(image: str, page_no: int = 1) -> tuple[str, list[Field]]:
        result = subprocess.run(["tesseract", image, "stdout", "tsv"], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            return "", []
        grouped: dict[tuple[str, str, str, str], list[dict]] = {}
        for row in csv.DictReader(StringIO(result.stdout), delimiter="\t"):
            word = (row.get("text") or "").strip()
            if not word or int(row.get("level", 0) or 0) != 5:
                continue
            key = (row.get("block_num", ""), row.get("par_num", ""), row.get("line_num", ""), str(page_no))
            grouped.setdefault(key, []).append(row)
        lines, fields = [], []
        for key, words in grouped.items():
            text = " ".join(row["text"].strip() for row in words)
            if not text:
                continue
            x0 = min(int(row["left"]) for row in words)
            y0 = min(int(row["top"]) for row in words)
            x1 = max(int(row["left"]) + int(row["width"]) for row in words)
            y1 = max(int(row["top"]) + int(row["height"]) for row in words)
            confidences = [float(row["conf"]) for row in words if float(row.get("conf", -1)) >= 0]
            confidence = sum(confidences) / len(confidences) / 100 if confidences else 0.0
            fields.append(Field(name="ocr_line", value={"text": text, "page": page_no, "bbox": [x0, y0, x1 - x0, y1 - y0]},
                                confidence=max(0.0, min(confidence, 1.0)), source="ocr"))
            lines.append(text)
        return "\n".join(lines), fields

    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        if not shutil.which("tesseract"):
            return ExtractedDocument(doc_type=doc_type, extractor_used=self.name,
                                    warnings=["This scanned PDF needs OCR. Install Tesseract to enable local OCR; no text was guessed."])
        extracted: list[str] = []
        fields: list[Field] = []
        if meta.get("mime") == "image":
            raw, fields = self._read_tsv(path)
            return ExtractedDocument(doc_type=doc_type, raw_text=raw, fields=fields, extractor_used=self.name,
                                     warnings=[] if raw.strip() else ["OCR produced no readable text."])
        with tempfile.TemporaryDirectory(prefix="campus-chief-ocr-") as temp:
            with fitz.open(path) as pdf:
                for number, page in enumerate(pdf, start=1):
                    image = Path(temp) / f"page-{number}.png"
                    page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False).save(image)
                    raw_page, page_fields = self._read_tsv(str(image), number)
                    extracted.append(raw_page)
                    fields.extend(page_fields)
        raw = "\n\f\n".join(extracted)
        return ExtractedDocument(doc_type=doc_type, raw_text=raw, fields=fields, extractor_used=self.name,
                                 warnings=[] if raw.strip() else ["OCR produced no readable text."])
