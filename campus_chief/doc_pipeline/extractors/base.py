"""Shared extractor protocol."""

from abc import ABC, abstractmethod

from ..schema import ExtractedDocument


class Extractor(ABC):
    name = "base"

    @abstractmethod
    def run(self, path: str, meta: dict, doc_type: str) -> ExtractedDocument:
        """Extract a normalized document from one file."""
