"""Keep tests from writing LLM audit records into a developer's real data dir."""

import pytest


@pytest.fixture(autouse=True)
def isolate_llm_output_log(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_OUTPUT_LOG", str(tmp_path / "llm_outputs.jsonl"))
    monkeypatch.setenv("LLM_ERROR_LOG", str(tmp_path / "llm_errors.jsonl"))


@pytest.fixture(autouse=True)
def isolate_data_dir(monkeypatch, tmp_path):
    """Keep every test away from the developer's real application data."""
    from campus_chief.config import settings

    data_dir = tmp_path / "app_data"
    monkeypatch.setattr(settings, "data_dir", data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
