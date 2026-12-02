"""Inspect PDFs and prepare page metadata before routing extraction."""

from __future__ import annotations

from pathlib import Path
import tempfile
import fitz
import pdfplumber


def inspect(path: str | Path) -> dict:
    """Return file, text-layer, table, OCR and thumbnail clues for a document."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
        try:
            from PIL import Image
            with Image.open(target) as image:
                width, height = image.size
            return {"path": str(target), "mime": "image", "pages": 1, "has_text_layer": False,
                    "has_tables": False, "needs_ocr": True, "text_sample": "", "thumbnail_path": str(target),
                    "width": width, "height": height}
        except Exception:
            return {"path": str(target), "mime": "unknown", "pages": 0, "has_text_layer": False,
                    "has_tables": False, "needs_ocr": False, "text_sample": "", "thumbnail_path": ""}
    if suffix == ".docx":
        try:
            from docx import Document
            document = Document(target)
            text = "\n".join(paragraph.text for paragraph in document.paragraphs)
            table_text = "\n".join(" | ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows)
            sample = (text + "\n" + table_text).strip()
            return {"path": str(target), "mime": "docx", "pages": 1, "has_text_layer": bool(sample.strip()),
                    "has_tables": bool(document.tables), "needs_ocr": False, "text_sample": sample[:2000], "thumbnail_path": ""}
        except Exception:
            return {"path": str(target), "mime": "unknown", "pages": 0, "has_text_layer": False,
                    "has_tables": False, "needs_ocr": False, "text_sample": "", "thumbnail_path": ""}
    if suffix != ".pdf":
        return {
            "path": str(target), "mime": "unknown", "pages": 0, "has_text_layer": False,
            "has_tables": False, "needs_ocr": False, "text_sample": "", "thumbnail_path": "",
        }
    with fitz.open(target) as document:
        pages = len(document)
        texts = [page.get_text("text") for page in document]
        sample = "\n".join(texts)[:2000]
        thumbnail_path = ""
        if pages:
            preview_dir = Path(tempfile.gettempdir()) / "campus-chief-previews"
            preview_dir.mkdir(parents=True, exist_ok=True)
            preview = preview_dir / f"{target.stem}-{abs(hash(str(target.resolve())))}.png"
            document[0].get_pixmap(matrix=fitz.Matrix(150 / 72, 150 / 72), alpha=False).save(preview)
            thumbnail_path = str(preview)
    has_text = sum(len(text.strip()) for text in texts) >= 50
    has_tables = False
    try:
        with pdfplumber.open(target) as pdf:
            detected = 0
            ruled = False
            for page in pdf.pages:
                tables = page.find_tables()
                detected += len(tables)
                ruled = ruled or len(page.lines) >= 8 or len(page.rects) >= 4
            has_tables = detected >= 2 or ruled
    except Exception:
        has_tables = False
    return {
        "path": str(target), "mime": "pdf", "pages": pages, "has_text_layer": has_text,
        "has_tables": has_tables, "needs_ocr": not has_text, "text_sample": sample,
        "thumbnail_path": thumbnail_path,
    }
