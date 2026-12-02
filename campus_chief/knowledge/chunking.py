"""Page-preserving character-based text chunking."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExtractedPage:
    """Page text passed from the shared extraction pipeline into chunking."""
    page_no: int
    text_md: str
    n_chars: int
    has_tables: bool


def chunk_pages(pages: list[ExtractedPage], chunk_size: int = 2000, overlap: int = 320) -> list[dict]:
    """Split each page independently into overlapping character windows."""
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Require chunk_size > overlap >= 0")
    chunks: list[dict] = []
    for page in pages:
        text = page.text_md.strip()
        start = 0
        page_index = 0
        while start < len(text):
            end = min(len(text), start + chunk_size)
            if end < len(text):
                boundary = text.rfind("\n", start + chunk_size // 2, end)
                if boundary > start:
                    end = boundary
            content = text[start:end].strip()
            if content:
                chunks.append({"page": page.page_no, "chunk_index": page_index, "text": content})
                page_index += 1
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks
