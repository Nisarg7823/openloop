"""A fake inbox good enough to be the default. Not a test mock: a real port implementation.

The repo clones and runs end to end with no API key and no Google project because of
this adapter.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from openloop.domain.models import EmailMessage
from openloop.providers.mail.base import MailError


class FixtureMailProvider:
    """Loads ``fixtures/inbox.json`` and serves it like a real mailbox.

    Fixture timestamps are relative (``days_ago``), converted to absolute timestamps at
    load time against one ``now``. An absolute date in the committed fixture would rot:
    a thread meant to be "stale by 9 days" would become stale by 200 days, and the
    deadline branch would silently stop being tested.
    """

    def __init__(self, path: Path, *, now: datetime | None = None) -> None:
        self._path = path
        self.sent: list[dict[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []
        self._messages = self._load(path, now or datetime.now(UTC))

    def fetch(self, since: datetime, limit: int) -> list[EmailMessage]:
        matching = [m for m in self._messages if m.received_at >= since]
        matching.sort(key=lambda m: m.received_at)
        return matching[:limit]

    def create_draft(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str:
        self.drafts.append(
            {
                "to": to,
                "subject": subject,
                "body": body,
                "thread_id": thread_id,
                "in_reply_to": in_reply_to,
            }
        )
        return f"fixture-draft-{len(self.drafts)}"

    def send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str:
        self.sent.append(
            {
                "to": to,
                "subject": subject,
                "body": body,
                "thread_id": thread_id,
                "in_reply_to": in_reply_to,
            }
        )
        return f"fixture-sent-{len(self.sent)}"

    @staticmethod
    def _load(path: Path, now: datetime) -> list[EmailMessage]:
        if not path.is_file():
            raise MailError(f"fixture mailbox not found at {path}")
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise MailError(f"fixture mailbox at {path} is not valid JSON: {exc}") from exc

        raw_messages = data.get("messages")
        if not isinstance(raw_messages, list):
            raise MailError(f"fixture mailbox at {path} has no 'messages' array")

        return [FixtureMailProvider._parse(raw, now) for raw in raw_messages]

    @staticmethod
    def _parse(raw: dict[str, Any], now: datetime) -> EmailMessage:
        days_ago = raw.get("days_ago")
        if days_ago is None:
            raise MailError(f"message {raw.get('id', '<unknown>')} has no timestamp")
        received_at = now - timedelta(days=float(days_ago))

        body = raw.get("body", "")
        deadline_hours = raw.get("deadline_hours_from_now")
        if deadline_hours is not None:
            deadline_date = (now + timedelta(hours=float(deadline_hours))).date()
            body = body.replace("{deadline}", deadline_date.isoformat())

        return EmailMessage(
            id=raw["id"],
            thread_id=raw["thread_id"],
            sender=raw["sender"],
            sender_name=raw.get("sender_name", ""),
            recipients=tuple(raw.get("recipients", ())),
            subject=raw.get("subject", ""),
            body=body,
            received_at=received_at,
            is_outbound=raw.get("is_outbound", False),
            labels=tuple(raw.get("labels", ())),
        )
