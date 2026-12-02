"""The mail port. Graph nodes depend on this Protocol, never on a concrete provider."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from openloop.domain.models import EmailMessage


class MailError(RuntimeError):
    """Raised by a provider on a configuration, network, or data problem."""


@runtime_checkable
class MailProvider(Protocol):
    """Fetches mail and sends or drafts replies. Providers return an opaque reference string."""

    def fetch(self, since: datetime, limit: int) -> list[EmailMessage]: ...

    def create_draft(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str: ...

    def send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str: ...
