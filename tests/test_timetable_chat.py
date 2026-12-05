"""Chat answers grounded in the active timetable."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from campus_chief.api.main import app
from campus_chief.config import settings
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.knowledge import answer_chat
from db.db import init_connection

KIT = Path(__file__).resolve().parents[1] / "campus_chief_test_kit"


@pytest.fixture
def active_timetable(tmp_path, monkeypatch):
    """Commit fixture timetable 10 into an isolated database."""
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    monkeypatch.setattr(settings, "api_token", None)
    monkeypatch.delenv("API_TOKEN", raising=False)
    init_connection(settings.db_path).close()
    client = TestClient(app)
    content = (KIT / "10_class_timetable_Sem5.pdf").read_bytes()
    parsed = client.post("/timetable/parse", files={"file": ("10.pdf", content, "application/pdf")}).json()
    response = client.post("/timetable/commit", json={
        "timetable_id": parsed["timetable_id"],
        "slots": parsed["slots"],
        "effective_start": parsed["effective_start"],
        "effective_end": parsed["effective_end"],
    })
    assert response.status_code == 200
    return client


def test_monday_classes_answer_only_mentions_monday(active_timetable, monkeypatch):
    fake = FakeProvider(["CS301 Database Systems is at 10:00 and CS305 Operating Systems is at 11:30 on Monday [timetable #1]."])
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: fake)
    result = answer_chat("What classes do I have on Monday?")
    assert result["route"] == "documents"
    assert "CS301" in result["answer"] and "10:00" in result["answer"]
    assert "CS305" in result["answer"] and "11:30" in result["answer"]
    context = fake.calls[0]["user"]
    assert "MA201" not in context
    assert "Tuesday" not in context
    assert fake.calls[0]["temperature"] == 0


def test_database_systems_lab_answer(active_timetable, monkeypatch):
    fake = FakeProvider(["The Database Systems lab is Friday 14:00-16:00 (2:00 PM-4:00 PM) in Lab L-3 [timetable #1]."])
    monkeypatch.setattr("campus_chief.services.knowledge.get_llm", lambda: fake)
    result = answer_chat("Where is my Database Systems lab?")
    assert result["route"] == "documents"
    assert "Lab L-3" in result["answer"]
    assert "Friday" in result["answer"]
    assert "14:00-16:00" in result["answer"]
    assert "2:00 PM-4:00 PM" in result["answer"]
    assert "Lab L-3" in fake.calls[0]["user"]
    assert fake.calls[0]["temperature"] == 0
