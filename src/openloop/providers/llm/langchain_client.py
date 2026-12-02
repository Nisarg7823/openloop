"""Real model calls, behind the same port the stub implements.

Kept to the exact pattern given in the build plan: ``init_chat_model`` plus
``with_structured_output`` per contract. ``temperature`` is only passed when set -
current Claude models reject sampling parameters outright, which is why Phase 2 defaults
it to ``None``.
"""

from __future__ import annotations

from typing import Any

from openloop.config import LLMSettings
from openloop.domain.enums import Category, Urgency
from openloop.domain.models import Application, DraftBody, EmailMessage, TriageResult
from openloop.providers.llm.base import LLMError
from openloop.providers.llm.prompts import (
    COMPOSE_SYSTEM,
    COMPOSE_USER,
    TRIAGE_SYSTEM,
    TRIAGE_USER,
)


class LangChainLLM:
    def __init__(self, settings: LLMSettings) -> None:
        from langchain.chat_models import init_chat_model

        kwargs: dict[str, Any] = {"max_retries": settings.max_retries}
        if settings.temperature is not None:
            kwargs["temperature"] = settings.temperature
        if settings.effort is not None and settings.provider == "anthropic":
            # Verified against the installed langchain-anthropic==1.7.13: ChatAnthropic
            # takes this as a direct constructor field, forwarded through by
            # init_chat_model's **kwargs. Not applied for openai - that provider's
            # equivalent wasn't verified here and the project defaults to anthropic.
            kwargs["reasoning_effort"] = settings.effort

        model = init_chat_model(settings.resolved_model, model_provider=settings.provider, **kwargs)
        self._triage_model = model.with_structured_output(TriageResult)
        self._compose_model = model.with_structured_output(DraftBody)

    def triage(self, message: EmailMessage) -> TriageResult:
        prompt = [
            ("system", TRIAGE_SYSTEM),
            (
                "user",
                TRIAGE_USER.format(
                    sender_name=message.sender_name,
                    sender=message.sender,
                    subject=message.subject,
                    received_at=message.received_at.isoformat(),
                    body=message.excerpt(),
                ),
            ),
        ]
        try:
            result = self._triage_model.invoke(prompt)
        except Exception:
            # Degrading beats dying: one malformed response must not kill the run.
            # Low confidence correctly routes the message to a human instead.
            return TriageResult(
                category=Category.IRRELEVANT,
                confidence=0.0,
                requires_reply=False,
                urgency=Urgency.LOW,
                summary="Triage failed; routed to a human for review.",
                reasoning="The model call or its structured output failed validation.",
            )
        if not isinstance(result, TriageResult):
            raise LLMError(f"expected a TriageResult, got {type(result).__name__}")
        return result

    def compose(
        self,
        *,
        instruction: str,
        application: Application,
        last_message: EmailMessage | None,
        candidate_name: str,
        candidate_pitch: str,
    ) -> DraftBody:
        context = (
            f"Their last message:\nFrom: {last_message.sender_name}\n"
            f"Subject: {last_message.subject}\n\n{last_message.excerpt()}"
            if last_message is not None
            else "No prior inbound message on this thread - this is a cold follow-up."
        )
        prompt = [
            ("system", COMPOSE_SYSTEM),
            (
                "user",
                COMPOSE_USER.format(
                    candidate_name=candidate_name,
                    candidate_pitch=candidate_pitch or "(not provided)",
                    instruction=instruction,
                    company=application.company or "unknown",
                    role=application.role or "unknown",
                    context=context,
                ),
            ),
        ]
        try:
            result = self._compose_model.invoke(prompt)
        except Exception as exc:
            raise LLMError(f"compose failed: {exc}") from exc
        if not isinstance(result, DraftBody):
            raise LLMError(f"expected a DraftBody, got {type(result).__name__}")
        return result
