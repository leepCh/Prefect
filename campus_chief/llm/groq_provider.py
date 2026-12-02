"""Groq provider using its OpenAI-compatible Chat Completions API."""

import os

from campus_chief.config import settings
from .openai_provider import OpenAIProvider


class GroqProvider(OpenAIProvider):
    """OpenAI-compatible provider configured for Groq's API and rate limits."""

    name = "groq"
    strict_json_schema = False
    json_object_mode = True

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        """Initialize from GROQ_API_KEY and GROQ_MODEL without model defaults."""
        super().__init__(
            api_key=api_key or os.getenv("GROQ_API_KEY") or settings.groq_api_key,
            model=model or os.getenv("GROQ_MODEL") or settings.groq_model,
            base_url="https://api.groq.com/openai/v1",
        )

