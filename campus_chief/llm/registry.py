"""Lazy provider registry and ordered transient-error fallback."""

from __future__ import annotations
import os
from typing import Any
from pydantic import BaseModel
from campus_chief.config import settings
from .errors import LLMRateLimitError, LLMRequestError, LLMUnavailableError
from .base import LLMProvider


def configured_providers() -> list[dict[str, str | bool]]:
    """Return provider availability without revealing credentials."""
    specs = [("anthropic","ANTHROPIC_API_KEY","ANTHROPIC_MODEL"),("openai","OPENAI_API_KEY","OPENAI_MODEL"),("groq","GROQ_API_KEY","GROQ_MODEL"),("grok","XAI_API_KEY","GROK_MODEL"),("gemini","GEMINI_API_KEY","GEMINI_MODEL")]
    return [{"name":n,"configured":bool((os.getenv(k) or getattr(settings, k.lower())) and (os.getenv(m) or getattr(settings, m.lower())))} for n,k,m in specs]


def _construct(name: str) -> LLMProvider:
    """Construct one named provider without loading other SDKs."""
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    if name == "openai":
        from .openai_provider import OpenAIProvider
        return OpenAIProvider()
    if name == "groq":
        from .groq_provider import GroqProvider
        return GroqProvider()
    if name == "grok":
        from .grok_provider import GrokProvider
        return GrokProvider()
    if name == "gemini":
        from .gemini_provider import GeminiProvider
        return GeminiProvider()
    raise ValueError(f"Unknown LLM provider: {name}")


class FallbackLLM:
    """Try configured providers in order when transient failures occur."""
    def __init__(self, providers: list[LLMProvider]) -> None:
        """Store an ordered provider chain."""
        if not providers: raise ValueError("At least one LLM provider is required")
        self.providers = providers
        self.name = providers[0].name
        self.supports_vision = all(p.supports_vision for p in providers)

    def generate_text(self, system: str, user: str, *, temperature: float | None = None) -> str:
        """Generate text using the first available configured provider."""
        return self._run("generate_text", system, user, temperature=temperature)

    def generate_structured(self, system: str, user: str, schema: type[BaseModel], images: list[bytes] | None = None) -> BaseModel | list[BaseModel]:
        """Generate a validated response using the fallback chain."""
        return self._run("generate_structured", system, user, schema, images)

    def _run(self, method: str, *args: Any, **kwargs: Any) -> Any:
        """Run a provider method and advance after transient typed failures."""
        last = None
        for provider in self.providers:
            try: return getattr(provider, method)(*args, **kwargs)
            except (LLMRateLimitError, LLMRequestError, LLMUnavailableError) as exc: last = exc
        raise last or LLMUnavailableError("No provider available")


def get_llm() -> FallbackLLM:
    """Construct the configured provider chain on demand."""
    primary = (os.getenv("LLM_PROVIDER") or settings.llm_provider).strip().lower()
    fallbacks = os.getenv("LLM_FALLBACKS") if os.getenv("LLM_FALLBACKS") is not None else settings.llm_fallbacks
    names = [primary] + [n.strip().lower() for n in fallbacks.split(",") if n.strip()]
    return FallbackLLM([_construct(name) for name in names])
