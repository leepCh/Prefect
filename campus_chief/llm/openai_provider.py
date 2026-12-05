"""OpenAI Chat Completions provider, imported lazily to keep offline imports safe."""

import json
import os
from campus_chief.config import settings
from .base import LLMProvider
from .errors import LLMAuthError, LLMRateLimitError, LLMRequestError, LLMUnavailableError


class OpenAIProvider(LLMProvider):
    """OpenAI provider using native JSON Schema response format."""

    name = "openai"
    supports_vision = True
    supports_native_json = True
    strict_json_schema = True
    json_object_mode = False

    def __init__(self, api_key: str | None = None, model: str | None = None, base_url: str | None = None) -> None:
        """Initialize from explicit credentials or environment settings."""
        self.api_key = api_key or os.getenv("OPENAI_API_KEY") or settings.openai_api_key
        self.model = model or os.getenv("OPENAI_MODEL") or settings.openai_model
        self.base_url = base_url

    def _complete(self, system: str, user: str, *, json_schema: dict | None, images: list[bytes] | None, temperature: float | None = None) -> str:
        """Call the OpenAI-compatible chat completion endpoint."""
        if not self.api_key or not self.model:
            raise LLMUnavailableError("OPENAI_API_KEY and OPENAI_MODEL must be configured")
        try:
            from openai import OpenAI
            client = OpenAI(api_key=self.api_key, base_url=self.base_url)
            content = user
            if images:
                import base64
                content = [{"type":"text", "text":user}] + [{"type":"image_url", "image_url":{"url":"data:image/png;base64,"+base64.b64encode(i).decode()}} for i in images]
            kwargs = {"model": self.model, "messages": [{"role":"system","content":system},{"role":"user","content":content}]}
            if temperature is not None:
                kwargs["temperature"] = temperature
            if json_schema:
                if self.json_object_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                    schema_prompt = "\nReturn only a JSON object matching this schema:\n" + json.dumps(json_schema)
                    if isinstance(content, str):
                        kwargs["messages"][1]["content"] += schema_prompt
                    elif content and content[0].get("type") == "text":
                        content[0]["text"] += schema_prompt
                else:
                    kwargs["response_format"] = {"type":"json_schema","json_schema":{"name":"response","strict":self.strict_json_schema,"schema":json_schema}}
            return client.chat.completions.create(**kwargs).choices[0].message.content or ""
        except Exception as exc:
            if exc.__class__.__name__ == "RateLimitError":
                response = getattr(exc, "response", None)
                retry_after = None
                if response is not None:
                    try:
                        retry_after = float(response.headers.get("retry-after", "")) or None
                    except (TypeError, ValueError):
                        retry_after = None
                raise LLMRateLimitError(str(exc), retry_after=retry_after) from exc
            if exc.__class__.__name__ == "AuthenticationError": raise LLMAuthError(str(exc)) from exc
            if getattr(exc, "status_code", None) == 400:
                raise LLMRequestError(str(exc)) from exc
            raise LLMUnavailableError(str(exc)) from exc
