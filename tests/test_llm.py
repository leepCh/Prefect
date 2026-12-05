"""Provider-neutral structured output and fallback tests."""

import pytest
import json
import os
from types import SimpleNamespace
from pydantic import BaseModel

from campus_chief.llm.errors import LLMOutputError, LLMRequestError, LLMUnavailableError
from campus_chief.llm.fake import FakeProvider
from campus_chief.llm.registry import FallbackLLM
from campus_chief.llm.errors import LLMRateLimitError
from campus_chief.llm.audit import recent_records
from campus_chief.llm.groq_provider import GroqProvider
from campus_chief.doc_pipeline.repair import _repair_llm
from campus_chief.api.main import app, llm_providers, llm_logs


class Item(BaseModel):
    name: str
    count: int


def test_valid_and_fenced_json():
    for raw in ['{"name":"x","count":2}', '```json\n{"name":"x","count":2}\n```']:
        assert FakeProvider([raw]).generate_structured("s", "u", Item) == Item(name="x", count=2)


def test_raw_model_output_is_logged_without_prompt_and_with_private_permissions(monkeypatch, tmp_path):
    path = tmp_path / "private" / "responses.jsonl"
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(path))
    monkeypatch.setenv("GROQ_API_KEY", "super-secret-api-key")
    fake = FakeProvider(["model response includes super-secret-api-key"])
    fake.name = "audit-test"
    fake.model = "test-model"
    assert fake.generate_text("do not log this system prompt", "do not log this document") == "model response includes super-secret-api-key"
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert record["provider"] == "audit-test"
    assert record["model"] == "test-model"
    assert record["output"] == "model response includes [REDACTED]"
    assert "do not log" not in path.read_text(encoding="utf-8")
    assert os.stat(path).st_mode & 0o077 == 0


def test_model_errors_are_written_to_separate_file(monkeypatch, tmp_path):
    outputs = tmp_path / "logs" / "llm_outputs.jsonl"
    errors = tmp_path / "logs" / "llm_errors.jsonl"
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(outputs))
    monkeypatch.setenv("LLM_ERROR_LOG", str(errors))
    fake = FakeProvider([LLMUnavailableError("provider unavailable")] * 3)
    with pytest.raises(LLMUnavailableError):
        fake.generate_text("system", "user")
    assert not outputs.exists()
    entries = [json.loads(line) for line in errors.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 3  # Every provider attempt is logged.
    assert all(entry["status"] == "error" and entry["error"] == "provider unavailable" for entry in entries)


def test_legacy_combined_log_moves_errors_to_error_file(monkeypatch, tmp_path):
    outputs = tmp_path / "llm_outputs.jsonl"
    errors = tmp_path / "llm_errors.jsonl"
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(outputs))
    monkeypatch.setenv("LLM_ERROR_LOG", str(errors))
    outputs.write_text(
        '{"status":"ok","output":"answer"}\n'
        '{"status":"error","error":"old failure"}\n',
        encoding="utf-8",
    )
    assert [entry["output"] for entry in recent_records()] == ["answer"]
    assert json.loads(errors.read_text(encoding="utf-8").splitlines()[0])["error"] == "old failure"


def test_invalid_then_repaired_json():
    fake = FakeProvider(['{"name":"x","count":"bad"}', '{"name":"x","count":2}'])
    assert fake.generate_structured("s", "u", Item).count == 2
    assert "previous output was invalid" in fake.calls[1]["user"]
    assert recent_records(errors=True)[-1]["operation"] == "structured_validation_retry"


def test_repeated_invalid_json_fails():
    with pytest.raises(LLMOutputError):
        FakeProvider(["no", "no", "no"]).generate_structured("s", "u", Item)


def test_terminal_schema_validation_failure_is_logged_as_error():
    with pytest.raises(LLMOutputError):
        FakeProvider(["no", "no", "no"]).generate_structured("s", "u", Item)
    from campus_chief.llm.audit import recent_records
    errors = recent_records(errors=True)
    assert errors[-1]["operation"] == "structured_validation"
    assert errors[-1]["error_type"] == "LLMOutputError"


def test_fallback_chain_uses_next_provider():
    result = FallbackLLM([FakeProvider([LLMUnavailableError("offline")] * 3), FakeProvider(['{"name":"ok","count":1}'])])
    assert result.generate_structured("s", "u", Item).name == "ok"


def test_rate_limit_uses_fallback_without_waiting_for_retry_after():
    first = FakeProvider([LLMRateLimitError("limited", retry_after=0.01)] * 3)
    second = FakeProvider(["ready"])
    assert FallbackLLM([first, second]).generate_text("s", "u") == "ready"
    assert len(first.calls) == 1


def test_nonretryable_provider_request_error_uses_fallback_once():
    first = FakeProvider([LLMRequestError("bad request")] * 3)
    second = FakeProvider(["ready"])
    assert FallbackLLM([first, second]).generate_text("s", "u") == "ready"
    assert len(first.calls) == 1


def test_groq_structured_requests_use_json_object_mode(monkeypatch):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = self
            self.completions = self

        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"name":"x","count":1}'))])

    import openai
    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    provider = GroqProvider(api_key="key", model="qwen-test")
    assert provider._complete("sys", "user", json_schema=Item.model_json_schema(), images=None)
    assert captured["response_format"] == {"type": "json_object"}
    assert "Return only a JSON object" in captured["messages"][1]["content"]


def test_groq_provider_uses_groq_endpoint_and_settings(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-secret")
    monkeypatch.setenv("GROQ_MODEL", "groq-model-id")
    provider = GroqProvider()
    assert provider.name == "groq"
    assert provider.api_key == "groq-secret"
    assert provider.model == "groq-model-id"
    assert provider.base_url == "https://api.groq.com/openai/v1"
    assert provider.strict_json_schema is False


def test_document_repair_uses_gpt_oss_and_keeps_qwen_for_vision(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")
    monkeypatch.setenv("GROQ_MODEL", "qwen/qwen3.8-27b")
    repair_llm = _repair_llm(GroqProvider())
    provider = repair_llm.providers[0]
    assert provider.model == "openai/gpt-oss-20b"
    assert provider.json_object_mode is False
    assert provider.strict_json_schema is True


def test_provider_listing_never_exposes_keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")
    monkeypatch.setenv("OPENAI_MODEL", "model-name")
    monkeypatch.setenv("GROQ_API_KEY", "groq-secret-value")
    monkeypatch.setenv("GROQ_MODEL", "groq-model-name")
    result = llm_providers()
    assert "secret-value" not in str(result)
    assert "groq-secret-value" not in str(result)
    assert {row["name"] for row in result["providers"]} == {"anthropic", "openai", "groq", "grok", "gemini"}
    assert "/llm/providers" in app.openapi()["paths"]
    assert "/llm/logs" in app.openapi()["paths"]


def test_llm_log_endpoint_shows_recent_records(monkeypatch, tmp_path):
    from pathlib import Path
    output_path = tmp_path / "llm_outputs.jsonl"
    error_path = tmp_path / "llm_errors.jsonl"
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(output_path))
    monkeypatch.setenv("LLM_ERROR_LOG", str(error_path))
    fake = FakeProvider(["visible test result"])
    fake.generate_text("s", "u")
    result = llm_logs(limit=3)
    assert result["outputs"][-1]["output"] == "visible test result"
    assert "errors" in result["paths"]
    output_path.unlink(missing_ok=True)
    error_path.unlink(missing_ok=True)
