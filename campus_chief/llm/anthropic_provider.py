"""Anthropic provider, loaded only when used."""

import base64
import os
from campus_chief.config import settings
from .base import LLMProvider
from .errors import LLMAuthError, LLMRateLimitError, LLMUnavailableError


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API with forced tool output for structured responses."""
    name = "anthropic"
    supports_vision = True
    supports_native_json = True

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        """Initialize from explicit credentials or environment settings."""
        self.api_key, self.model = api_key or os.getenv("ANTHROPIC_API_KEY") or settings.anthropic_api_key, model or os.getenv("ANTHROPIC_MODEL") or settings.anthropic_model

    def _complete(self, system: str, user: str, *, json_schema: dict | None, images: list[bytes] | None, temperature: float | None = None) -> str:
        """Call Anthropic Messages with optional forced structured tool use."""
        if not self.api_key or not self.model: raise LLMUnavailableError("ANTHROPIC_API_KEY and ANTHROPIC_MODEL must be configured")
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=self.api_key)
            content = [{"type":"text","text":user}]
            for image in images or []:
                content.append({"type":"image","source":{"type":"base64","media_type":"image/png","data":base64.b64encode(image).decode()}})
            kwargs = {"model":self.model,"max_tokens":4096,"system":system,"messages":[{"role":"user","content":content}]}
            if temperature is not None:
                kwargs["temperature"] = temperature
            if json_schema:
                kwargs["tools"]=[{"name":"emit_response","description":"Return the requested structured response","input_schema":json_schema}]
                kwargs["tool_choice"]={"type":"tool","name":"emit_response"}
                response=client.messages.create(**kwargs)
                for block in response.content:
                    if getattr(block,"type",None)=="tool_use":
                        import json
                        return json.dumps(block.input)
            else:
                response=client.messages.create(**kwargs)
                return "".join(getattr(b,"text","") for b in response.content)
            raise LLMUnavailableError("Anthropic returned no structured tool result")
        except Exception as exc:
            if exc.__class__.__name__=="RateLimitError": raise LLMRateLimitError(str(exc)) from exc
            if exc.__class__.__name__=="AuthenticationError": raise LLMAuthError(str(exc)) from exc
            if isinstance(exc, LLMUnavailableError): raise
            raise LLMUnavailableError(str(exc)) from exc
