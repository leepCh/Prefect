"""Google Forms data shaping and evidence safeguards."""

import json
from urllib.parse import parse_qs, urlsplit

from campus_chief.config import settings
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.forms import _connect_browser, build_prefilled_url, distill_web_form, execute_form_action, parse_public_load_data, prepare_form, submit_form_answers
from db.db import init_connection


def test_parse_public_load_data_and_prefilled_url():
    data = [None, [
        [12345, "Full name", None, 0, [["Alice", "Bob"], True]],
        [23456, "Program", None, 4, [["CS", "EE"]]],
    ]]
    fields = parse_public_load_data(data)
    assert fields[0]["field_id"] == "12345"
    assert fields[0]["label"] == "Full name"
    assert fields[0]["required"] is True
    assert "short_text" == fields[0]["type"]
    url = build_prefilled_url("https://docs.google.com/forms/d/e/x/viewform", [{"field_id":"12345","value":"A & B"}])
    query = parse_qs(urlsplit(url).query)
    assert query["usp"] == ["pp_url"]
    assert query["entry.12345"] == ["A & B"]
    replaced = build_prefilled_url("https://docs.google.com/forms/d/e/x/viewform?usp=sf_link&entry.12345=old", [{"field_id":"12345","value":"New value"}])
    replaced_query = parse_qs(urlsplit(replaced).query)
    assert replaced_query["usp"] == ["pp_url"]
    assert replaced_query["entry.12345"] == ["New value"]


def test_parse_form_skips_section_headings_and_marks_unsupported_types():
    data = [
        [219, "APPLICANT DETAILS", None, 8, None],
        [1, "Full Name", None, 0, [[11, None, 1]]],
        [2, "Alternate Email ID", None, 0, [[12, None, 0]]],
        [3, "Resume Upload", None, 13, [[13, None, 1]]],
        [4, "Programming Proficiency", None, 7, [[41, [["Beginner"], ["Advanced"]], 0, ["Python"]]]],
    ]
    fields = parse_public_load_data(data)
    assert [field["label"] for field in fields] == ["Full Name", "Alternate Email ID", "Resume Upload", "Programming Proficiency"]
    assert fields[0]["required"] is True
    assert fields[1]["required"] is False
    assert fields[2]["type"] == "file_upload" and fields[2]["fillable"] is False
    assert fields[3]["type"] == "checkbox_grid" and fields[3]["fillable"] is False


def test_execute_form_action_opens_prefilled_form_without_submitting(monkeypatch):
    opened = []
    monkeypatch.setattr("campus_chief.services.forms.open_prefilled_form", opened.append)
    result = execute_form_action({
        "url": "https://docs.google.com/forms/d/e/x/viewform",
        "auto_filled": [{"field_id": "123", "value": "Alex Student"}],
        "missing_inputs": [{"field_id": "456", "question": "Phone"}],
    })
    assert result["opened"] is True
    assert result["submitted"] is False
    assert parse_qs(urlsplit(opened[0]).query)["entry.123"] == ["Alex Student"]
    assert "click Submit" in result["message"]


def test_non_google_form_is_clear_unsupported_result():
    assert distill_web_form("https://example.com/form")["supported"] is False


def test_form_browser_uses_configured_cdp_url(monkeypatch):
    monkeypatch.setattr(settings, "browser_cdp_url", "http://127.0.0.1:9333")

    class Chromium:
        def connect_over_cdp(self, url):
            return url

    class Playwright:
        chromium = Chromium()

    assert _connect_browser(Playwright()) == "http://127.0.0.1:9333"


def test_prepare_form_rejects_uncited_facts_and_queues_card(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    connection = init_connection(settings.db_path)
    connection.execute("INSERT INTO student_profile(id,full_name,roll_number,college_email,branch,current_semester) VALUES(1,'Alex Student','R1','alex@example.edu','CSE',3)")
    connection.commit()
    connection.close()
    monkeypatch.setattr("campus_chief.services.forms.search_knowledge_base", lambda *args, **kwargs: {"results":[]})
    fake = FakeProvider([json.dumps({"auto_filled":[{"field_id":"1","value":"invented","source":"unknown"}],"missing_inputs":[]})])
    monkeypatch.setattr("campus_chief.services.forms.get_llm", lambda: fake)
    result = prepare_form("https://docs.google.com/forms/d/e/x/viewform", [{"field_id":"1","label":"Name"}])
    assert result["auto_filled"] == []
    assert result["missing_inputs"] == [{"field_id":"1","question":"Name"}]
    assert result["action_id"]
    submitted = submit_form_answers(result["action_id"], {"1":"Alex Student"})
    assert submitted["auto_filled"] == [{"field_id":"1","value":"Alex Student","source":"user"}]
    assert submitted["missing_inputs"] == []


def test_prepare_form_directly_uses_saved_profile_for_matching_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    connection = init_connection(settings.db_path)
    connection.execute(
        "INSERT INTO student_profile(id,full_name,roll_number,college_email,personal_email,branch,current_semester,preferences_json) VALUES(1,?,?,?,?,?,?,?)",
        ("Alex Student", "R1", "alex@nitc.ac.in", "alex.personal@example.com", "CSED", 8, json.dumps({"faculty_advisor": "Dr. Example"})),
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr("campus_chief.services.forms.search_knowledge_base", lambda *args, **kwargs: {"results": []})
    fake = FakeProvider([json.dumps({"auto_filled": [], "missing_inputs": [
        {"field_id": "1", "question": "Full Name"},
        {"field_id": "2", "question": "NITC Email ID"},
        {"field_id": "3", "question": "Current Semester"},
        {"field_id": "4", "question": "Faculty Advisor name"},
    ]})])
    monkeypatch.setattr("campus_chief.services.forms.get_llm", lambda: fake)
    result = prepare_form("https://docs.google.com/forms/d/e/x/viewform", [
        {"field_id": "1", "label": "Full Name", "type": "short_text", "fillable": True},
        {"field_id": "2", "label": "NITC Email ID", "type": "short_text", "fillable": True},
        {"field_id": "3", "label": "Current Semester", "type": "multiple_choice", "options": ["VII", "VIII"], "fillable": True},
        {"field_id": "4", "label": "Name of the Faculty Advisor", "type": "short_text", "fillable": True},
    ])
    assert {item["field_id"]: item["value"] for item in result["auto_filled"]} == {
        "1": "Alex Student", "2": "alex@nitc.ac.in", "3": "VIII", "4": "Dr. Example",
    }
    assert result["missing_inputs"] == []


def test_user_supplied_form_answer_can_be_remembered_in_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    connection = init_connection(settings.db_path)
    connection.execute(
        "INSERT INTO student_profile(id,full_name,roll_number,college_email,branch,current_semester) VALUES(1,?,?,?,?,?)",
        ("Alex Student", "R1", "alex@nitc.ac.in", "CSED", 8),
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr("campus_chief.services.forms.search_knowledge_base", lambda *args, **kwargs: {"results": []})
    fake = FakeProvider([json.dumps({"auto_filled": [], "missing_inputs": [{"field_id": "10", "question": "Mobile Number"}]})])
    monkeypatch.setattr("campus_chief.services.forms.get_llm", lambda: fake)
    prepared = prepare_form("https://docs.google.com/forms/d/e/x/viewform", [
        {"field_id": "10", "label": "Mobile Number", "type": "short_text", "fillable": True},
    ])
    saved = submit_form_answers(prepared["action_id"], {"10": "9876543210"}, remember_profile=True)
    assert saved["profile_updated"] == 1
    assert saved["auto_filled"][0]["source"] == "user"
    connection = init_connection(settings.db_path)
    try:
        facts = json.loads(connection.execute("SELECT preferences_json FROM student_profile WHERE id=1").fetchone()[0])
        assert facts["mobile_number"] == "9876543210"
    finally:
        connection.close()
