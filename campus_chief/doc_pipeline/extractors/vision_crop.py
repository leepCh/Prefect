"""Last-resort, small-region visual extraction; never used for text-layer PDFs."""

import fitz
import os
from pydantic import BaseModel, Field

from ..schema import ExtractedDocument, Field as OutputField
from .base import Extractor


class VisionResult(BaseModel):
    visible_text: list[str] = Field(default_factory=list)


class VisionCropExtractor(Extractor):
    name = "vision_crop"

    def __init__(self, llm=None) -> None:
        self.llm = llm
        providers = getattr(llm, "providers", [])
        groq = next((provider for provider in providers if provider.name == "groq"), None)
        if groq is not None:
            from campus_chief.config import settings
            from campus_chief.llm.groq_provider import GroqProvider
            self.llm = GroqProvider(api_key=groq.api_key,
                                    model=os.getenv("GROQ_VISION_MODEL") or settings.groq_vision_model)

    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        if meta.get("has_text_layer"):
            return ExtractedDocument(doc_type=doc_type, extractor_used=self.name,
                                    warnings=["Vision was blocked because this PDF has a text layer; use text/table extraction."])
        if not self.llm or not getattr(self.llm, "supports_vision", False):
            return ExtractedDocument(doc_type=doc_type, extractor_used=self.name,
                                    warnings=["A vision-capable provider is not configured; no values were guessed."])
        images = []
        if meta.get("mime") == "image":
            from io import BytesIO
            from PIL import Image
            with Image.open(path) as image:
                width, height = image.size
                for top in (0.0, 0.5):
                    crop = image.crop((0, int(height * top), width, int(height * (top + 0.5))))
                    output = BytesIO()
                    crop.save(output, format="PNG")
                    images.append(output.getvalue())
        else:
            with fitz.open(path) as pdf:
                for page in list(pdf)[:3]:
                    rect = page.rect
                    # Smaller vertically stacked regions reduce tiny-text pressure.
                    for top in (0.0, 0.5):
                        clip = fitz.Rect(rect.x0, rect.y0 + rect.height * top, rect.x1, rect.y0 + rect.height * (top + 0.5))
                        images.append(page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), clip=clip, alpha=False).tobytes("png"))
        try:
            result = self.llm.generate_structured(
                "Extract only what is visibly present. If a cell is unclear, return an empty list. Do not infer.",
                "Read this page crop and return visible text only.", VisionResult, images=images[:3],
            )
            visible = result.visible_text
            return ExtractedDocument(doc_type=doc_type, raw_text="\n".join(visible),
                                     fields=[OutputField(name="visible_text", value=value, confidence=0.55, source="vision") for value in visible],
                                     extractor_used=self.name)
        except Exception as exc:
            return ExtractedDocument(doc_type=doc_type, extractor_used=self.name, warnings=[f"Visual extraction failed: {exc}"])
