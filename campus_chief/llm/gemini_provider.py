"""Google Gemini provider, loaded only when used."""

import os
from campus_chief.config import settings
from .base import LLMProvider
from .errors import LLMAuthError, LLMRateLimitError, LLMUnavailableError


class GeminiProvider(LLMProvider):
    """Gemini API with JSON MIME response configuration."""
    name = "gemini"
    supports_vision = True
    supports_native_json = True

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        """Initialize from explicit credentials or environment settings."""
        self.api_key, self.model = api_key or os.getenv("GEMINI_API_KEY") or settings.gemini_api_key, model or os.getenv("GEMINI_MODEL") or settings.gemini_model

    def _complete(self, system: str, user: str, *, json_schema: dict | None, images: list[bytes] | None, temperature: float | None = None) -> str:
        """Call Gemini with optional JSON response configuration."""
        if not self.api_key or not self.model: raise LLMUnavailableError("GEMINI_API_KEY and GEMINI_MODEL must be configured")
        try:
            from google import genai
            from google.genai import types
            client=genai.Client(api_key=self.api_key)
            parts=[user]
            for image in images or []: parts.append(types.Part.from_bytes(data=image,mime_type="image/png"))
            config={"system_instruction":system}
            if temperature is not None:
                config["temperature"] = temperature
            if json_schema:
                config["response_mime_type"]="application/json"
                config["response_schema"]=json_schema
            return client.models.generate_content(model=self.model,contents=parts,config=config).text or ""
        except Exception as exc:
            if exc.__class__.__name__ in {"TooManyRequests","ResourceExhausted"}: raise LLMRateLimitError(str(exc)) from exc
            if exc.__class__.__name__ in {"PermissionDenied","Unauthenticated"}: raise LLMAuthError(str(exc)) from exc
            raise LLMUnavailableError(str(exc)) from exc
