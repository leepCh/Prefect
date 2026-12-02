"""xAI OpenAI-compatible provider."""

import os
from campus_chief.config import settings
from .openai_provider import OpenAIProvider


class GrokProvider(OpenAIProvider):
    """OpenAI-compatible client configured for xAI."""

    name = "grok"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        """Initialize the OpenAI-compatible xAI endpoint."""
        super().__init__(api_key=api_key or os.getenv("XAI_API_KEY") or settings.xai_api_key, model=model or os.getenv("GROK_MODEL") or settings.grok_model, base_url="https://api.x.ai/v1")
