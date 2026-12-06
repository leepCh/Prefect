"""Email source adapters for seed data, pasted messages and IMAP."""

from __future__ import annotations

from dataclasses import dataclass
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
import imaplib
import json
import os
from typing import Protocol
from pathlib import Path
from datetime import datetime, timezone

from campus_chief.config import settings


@dataclass(frozen=True)
class RawEmail:
    """Raw message fields needed by the noise gate and classifier."""
    message_id: str
    subject: str
    sender: str
    body: str
    received_at: str


class EmailSource:
    """Adapter interface for retrieving raw messages."""
    def fetch(self, max_results: int = 50, watermark: int | None = None) -> list[RawEmail]:
        """Fetch messages newer than the supplied UTC epoch watermark."""
        raise NotImplementedError


class SeedEmailSource(EmailSource):
    """Read deterministic demo messages from seed/seed_emails.json."""
    def __init__(self, seed_path: str | Path | None = None) -> None:
        """Choose the supplied seed file or the repository default."""
        self.seed_path = Path(seed_path) if seed_path else Path(__file__).resolve().parents[2] / "seed" / "seed_emails.json"

    def fetch(self, max_results: int = 50, watermark: int | None = None) -> list[RawEmail]:
        """Load seed records up to the requested result limit."""
        data = json.loads(self.seed_path.read_text(encoding="utf-8"))
        return [RawEmail(**row) for row in data[:max_results]]


class PasteEmailSource(EmailSource):
    """Read messages submitted through the local paste endpoint."""
    def fetch(self, max_results: int = 50, watermark: int | None = None) -> list[RawEmail]:
        """Return locally pasted messages, ignoring the IMAP watermark.

        Pasted mail is user-supplied and already bounded by ``max_results``.
        The watermark tracks how far IMAP was read, so applying it here hid
        pasted messages whose received date was older than the last sync.
        Already-classified messages are filtered separately by message id.
        """
        from db.db import get_connection
        connection = get_connection(settings.db_path)
        try:
            rows = connection.execute("SELECT * FROM pasted_emails ORDER BY received_at DESC LIMIT ?", (max_results,))
            return [RawEmail(row["message_id"], row["subject"], row["sender"], row["body"], row["received_at"]) for row in rows]
        finally:
            connection.close()


class CompositeEmailSource(EmailSource):
    """Merge messages from several sources, de-duplicated by message id."""
    def __init__(self, *sources: EmailSource) -> None:
        """Store the ordered sources to merge."""
        self.sources = sources

    def fetch(self, max_results: int = 50, watermark: int | None = None) -> list[RawEmail]:
        """Return the newest messages across all sources without duplicates."""
        seen: set[str] = set()
        merged: list[RawEmail] = []
        for source in self.sources:
            for mail in source.fetch(max_results=max_results, watermark=watermark):
                if mail.message_id in seen:
                    continue
                seen.add(mail.message_id)
                merged.append(mail)
        merged.sort(key=lambda mail: mail.received_at, reverse=True)
        return merged[:max_results]


class EmailAuthError(RuntimeError):
    """IMAP credentials were rejected."""


class ImapEmailSource(EmailSource):
    """SSL-only IMAP reader, bounded by the local sync watermark."""
    def __init__(self, host: str | None = None, user: str | None = None, app_password: str | None = None) -> None:
        """Read IMAP credentials from explicit values or application settings."""
        self.host = host or settings.imap_host
        self.user = user or settings.imap_user
        self.app_password = app_password or settings.imap_app_password

    def fetch(self, max_results: int = 50, watermark: int | None = None) -> list[RawEmail]:
        """Fetch recent messages over SSL and report authentication errors clearly."""
        if not self.host or not self.user or not self.app_password:
            raise EmailAuthError("IMAP_HOST, IMAP_USER, and IMAP_APP_PASSWORD must be configured")
        client = None
        try:
            client = imaplib.IMAP4_SSL(self.host)
            client.login(self.user, self.app_password)
            client.select("INBOX", readonly=True)
            if watermark:
                since = datetime.fromtimestamp(watermark, timezone.utc).strftime("%d-%b-%Y")
                status, data = client.search(None, "SINCE", since)
            else:
                status, data = client.search(None, "ALL")
            if status != "OK":
                return []
            messages: list[RawEmail] = []
            for msg_id in (data[0].split() if data else [])[-max_results:]:
                status, fetched = client.fetch(msg_id, "(RFC822 INTERNALDATE)")
                if status != "OK":
                    continue
                raw = next((part[1] for part in fetched if isinstance(part, tuple)), None)
                if not raw:
                    continue
                parsed = message_from_bytes(raw)
                received = parsedate_to_datetime(parsed.get("Date")) if parsed.get("Date") else datetime.now(timezone.utc)
                if watermark and int(received.timestamp()) <= watermark:
                    continue
                body_parts = []
                if parsed.is_multipart():
                    for part in parsed.walk():
                        if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                            payload = part.get_payload(decode=True) or b""
                            body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
                else:
                    payload = parsed.get_payload(decode=True) or b""
                    body_parts.append(payload.decode(parsed.get_content_charset() or "utf-8", errors="replace"))
                subject = str(make_header(decode_header(parsed.get("Subject", ""))))
                msg_uid = parsed.get("Message-ID") or msg_id.decode()
                messages.append(RawEmail(msg_uid, subject, parsed.get("From", ""), "\n".join(body_parts), received.isoformat()))
            return messages
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailAuthError(f"IMAP authentication or retrieval failed: {exc}") from exc
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass


def _epoch(value: str) -> int:
    """Convert an aware ISO timestamp to UTC epoch seconds."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())
