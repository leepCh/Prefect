"""Seed and offline email sync checks."""

import json
from campus_chief.config import settings
from campus_chief.llm.fake import FakeProvider
from campus_chief.services.email_sources import RawEmail, SeedEmailSource
from campus_chief.services.emails import sync_emails
from db.db import init_connection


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
