"""Keep tests from writing LLM audit records into a developer's real data dir."""

import pytest


@pytest.fixture(autouse=True)
def isolate_llm_output_log(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(tmp_path / "llm_outputs.jsonl"))
    monkeypatch.setenv("LLM_ERROR_LOG", str(tmp_path / "llm_errors.jsonl"))
