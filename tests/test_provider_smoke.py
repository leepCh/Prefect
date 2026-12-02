"""Opt-in provider SDK smoke checks; skipped without credentials and models."""

import os
import pytest

from campus_chief.llm.anthropic_provider import AnthropicProvider
from campus_chief.llm.openai_provider import OpenAIProvider
from campus_chief.llm.groq_provider import GroqProvider
from campus_chief.llm.grok_provider import GrokProvider
from campus_chief.llm.gemini_provider import GeminiProvider


def _available(key: str, model: str) -> bool:
    return bool(os.getenv(key) and os.getenv(model))


@pytest.mark.skipif(not _available("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"), reason="Anthropic credentials/model not configured")
def test_anthropic_provider_smoke():
    assert AnthropicProvider().generate_text("Reply with one word.", "Say ready")


@pytest.mark.skipif(not _available("OPENAI_API_KEY", "OPENAI_MODEL"), reason="OpenAI credentials/model not configured")
def test_openai_provider_smoke():
    assert OpenAIProvider().generate_text("Reply with one word.", "Say ready")


@pytest.mark.skipif(not _available("GROQ_API_KEY", "GROQ_MODEL"), reason="Groq credentials/model not configured")
def test_groq_provider_smoke():
    assert GroqProvider().generate_text("Reply with one word.", "Say ready")


@pytest.mark.skipif(not _available("XAI_API_KEY", "GROK_MODEL"), reason="xAI credentials/model not configured")
def test_grok_provider_smoke():
    assert GrokProvider().generate_text("Reply with one word.", "Say ready")


@pytest.mark.skipif(not _available("GEMINI_API_KEY", "GEMINI_MODEL"), reason="Gemini credentials/model not configured")
def test_gemini_provider_smoke():
    assert GeminiProvider().generate_text("Reply with one word.", "Say ready")
