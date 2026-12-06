"""Seed and offline email sync checks."""

import json
from campus_chief.config import settings
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.email_sources import CompositeEmailSource, PasteEmailSource, RawEmail, SeedEmailSource
from campus_chief.services.emails import _source, store_pasted_email, sync_emails
from db.db import init_connection


def test_demo_mode_merges_seed_and_pasted_sources(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    source = _source()
    assert isinstance(source, CompositeEmailSource)
    assert any(isinstance(item, SeedEmailSource) for item in source.sources)
    assert any(isinstance(item, PasteEmailSource) for item in source.sources)


def test_demo_mode_classifies_pasted_email(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "demo_mode", True)
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    store_pasted_email({
        "message_id": "paste-test-1", "subject": "OS quiz due tomorrow", "sender": "faculty",
        "body": "The Operating Systems quiz is due 9 December 2026 at 10 AM.",
        "received_at": "2026-12-06T09:00:00+05:30",
    })
    response = {"items": [{
        "message_id": "paste-test-1", "title": "Operating Systems quiz", "due_at": "2026-12-09T10:00:00+05:30",
        "course_code": "OS", "confidence": 0.95, "submission_channel": "online_public", "details": "Quiz",
    }]}
    result = sync_emails(force=True, llm=FakeProvider([json.dumps(response)]))
    assert result["skipped"] is False
    assert result["classified"] >= 1
    assert any(action["action_id"] for action in result["actions"])
    connection = init_connection(settings.db_path)
    try:
        titles = {row[0] for row in connection.execute("SELECT title FROM deadlines")}
        assert "Operating Systems quiz" in titles
    finally:
        connection.close()


def test_seed_noise_gate_cache_and_deadline_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    messages = SeedEmailSource().fetch()
    assert len(messages) == 2
    source = SeedEmailSource()
    response = {"items": [{
        "message_id": "seed-daa-deadline-001", "title": "DAA assignment", "due_at": "2026-12-04T17:00:00+05:30",
        "course_code": "DAA", "confidence": 0.96, "submission_channel": "online_public", "details": "Submit the assignment",
    }]}
    fake = FakeProvider([json.dumps(response)])
    result = sync_emails(force=True, source=source, llm=fake)
    assert result["noise_gated"] == 1
    assert result["classified"] == 1
    assert len(fake.calls) == 1
    assert "untrusted" in fake.calls[0]["user"]
    assert result["actions"]
    rerun = sync_emails(force=True, source=source, llm=FakeProvider([]))
    assert rerun["noise_gated"] == 0
    assert rerun["actions"] == []
    connection = init_connection(settings.db_path)
    try:
        assert connection.execute("SELECT count(*) FROM deadlines").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM approval_queue").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM email_classifications").fetchone()[0] == 1
    finally:
        connection.close()


def test_fee_email_is_only_a_manual_reminder_not_an_action(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    message = RawEmail("fee-message", "Mess & Hostel Fees Payment Due Date", "accounts", "Pay November mess and hostel dues by 15 December. Amount INR 34265.", "2026-12-03T09:00:00+05:30")

    class Source:
        def fetch(self, max_results=50, watermark=None):
            return [message]

    response = {"items": [{
        "message_id": "fee-message", "title": "Mess & Hostel Fees Payment Due Date",
        "due_at": "2026-12-15T23:59:59+05:30", "confidence": 0.95,
        "submission_channel": "online_public", "details": "Payment due for hostel and mess fees.",
    }]}
    result = sync_emails(force=True, source=Source(), llm=FakeProvider([json.dumps(response)]))
    assert result["actions"] == []
    assert len(result["reminders"]) == 1
    assert result["reminders"][0]["kind"] == "payment_reminder"
    assert result["reminders"][0]["action_id"] is None
    connection = init_connection(settings.db_path)
    try:
        assert connection.execute("SELECT count(*) FROM deadlines").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM approval_queue").fetchone()[0] == 0
        deadline = connection.execute("SELECT summary FROM deadlines").fetchone()[0]
        assert "cannot process this payment" in deadline
    finally:
        connection.close()


def test_email_batches_are_limited_to_ten(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.data_dir.mkdir()
    init_connection(settings.db_path).close()
    emails = [RawEmail(f"m{i}", "Assignment due", "teacher", "Submit the assignment soon", "2026-11-28T09:00:00+05:30") for i in range(11)]

    class Source:
        def fetch(self, max_results=50, watermark=None):
            return emails

    class BatchFake(FakeProvider):
        """Return the 11-item output over two calls, matching each batch's IDs."""
        def _complete(self, system, user, *, json_schema, images):
            self.calls.append({"system":system,"user":user,"json_schema":json_schema,"images":images})
            ids = [line.split(" ", 1)[1] for line in user.splitlines() if line.startswith("MESSAGE ")]
            return json.dumps({"items": [{"message_id":mid,"title":"Assignment","due_at":"2026-12-04T17:00:00+05:30","confidence":0.9} for mid in ids]})

    fake = BatchFake([])
    result = sync_emails(force=True, source=Source(), llm=fake)
    assert len(fake.calls) == 2
    assert max(call["user"].count("MESSAGE ") for call in fake.calls) <= 10
    assert result["classified"] == 11
