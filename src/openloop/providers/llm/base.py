"""The LLM port. Nodes depend on this Protocol, never on a concrete chat model."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from openloop.domain.models import Application, DraftBody, EmailMessage, TriageResult


class LLMError(RuntimeError):
    """Raised by a client on a provider error or a validation failure."""


@runtime_checkable
class LLMClient(Protocol):
    def triage(self, message: EmailMessage) -> TriageResult: ...

    def compose(
        self,
        *,
        instruction: str,
        application: Application,
        last_message: EmailMessage | None,
        candidate_name: str,
        candidate_pitch: str,
    ) -> DraftBody: ...
