"""Google Forms data shaping and evidence safeguards."""

import json
from urllib.parse import parse_qs, urlsplit

from campus_chief.config import settings
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.forms import build_prefilled_url, distill_web_form, parse_public_load_data, prepare_form, submit_form_answers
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


def test_non_google_form_is_clear_unsupported_result():
    assert distill_web_form("https://example.com/form")["supported"] is False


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
