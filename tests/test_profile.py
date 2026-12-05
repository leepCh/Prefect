"""Local student profile CRUD used by the forms workflow."""

import pytest

from campus_chief.config import settings
from campus_chief.services.profile import get_student_profile, save_student_profile


def test_profile_is_empty_until_user_saves_it(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    profile = get_student_profile()
    assert profile["exists"] is False
    assert profile["full_name"] == ""


def test_profile_create_and_update_persists_optional_form_facts(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    payload = {
        "full_name": "Alex Student",
        "roll_number": "R1",
        "college_email": "alex@nitc.ac.in",
        "personal_email": "alex@example.com",
        "branch": "CSED",
        "current_semester": 8,
        "additional_facts": {"faculty_advisor": "Dr. Example", "learning_goals": "Build reliable AI systems"},
    }
    assert save_student_profile(payload) == {"saved": True}
    loaded = get_student_profile()
    assert loaded["exists"] is True
    assert loaded["full_name"] == "Alex Student"
    assert loaded["additional_facts"] == payload["additional_facts"]

    payload["roll_number"] = "R2"
    save_student_profile(payload)
    assert get_student_profile()["roll_number"] == "R2"


def test_profile_rejects_missing_required_details(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    with pytest.raises(ValueError, match="Full name"):
        save_student_profile({"full_name": "", "roll_number": "", "college_email": "", "branch": "", "current_semester": 1})
