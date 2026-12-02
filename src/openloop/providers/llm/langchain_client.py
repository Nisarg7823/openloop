"""Real model calls, behind the same port the stub implements.

Kept to the exact pattern given in the build plan: ``init_chat_model`` plus
``with_structured_output`` per contract. ``temperature`` is only passed when set -
current Claude models reject sampling parameters outright, which is why Phase 2 defaults
it to ``None``.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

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

_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _truncate_oversized_strings(model_cls: type[_ModelT], args: dict[str, Any]) -> dict[str, Any]:
    """Shrink any string argument past its field's ``max_length``. A real model can
    write a field like ``rationale`` a little longer than our cap without the actual
    content being wrong - truncating it recovers the response instead of losing it
    (and the draft it belongs to) to a validation error over a cosmetic field.
    """
    fixed = dict(args)
    for name, field in model_cls.model_fields.items():
        value = fixed.get(name)
        if not isinstance(value, str):
            continue
        max_length = next((m.max_length for m in field.metadata if hasattr(m, "max_length")), None)
        if max_length is not None and len(value) > max_length:
            fixed[name] = value[: max_length - 1].rstrip() + "…"
    return fixed


def _parse_structured(model_cls: type[_ModelT], raw_result: dict[str, Any]) -> _ModelT | None:
    """Given an ``include_raw=True`` structured-output result, return the parsed
    model - recovering from a pure string-length overflow locally first. Returns
    ``None`` when there's nothing usable: a refusal, no tool call at all, or a
    validation failure that truncation doesn't fix (e.g. a missing required field).
    """
    parsed = raw_result.get("parsed")
    if parsed is not None:
        return parsed  # type: ignore[no-any-return]

    raw_message = raw_result.get("raw")
    tool_calls = getattr(raw_message, "tool_calls", None) or []
    if not tool_calls:
        return None

    try:
        return model_cls(**_truncate_oversized_strings(model_cls, tool_calls[0].get("args", {})))
    except ValidationError:
        return None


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
        # include_raw=True: a validation failure (e.g. a field over its max_length)
        # would otherwise raise before we ever see the model's actual tool-call
        # arguments, with no chance to recover - see _parse_structured.
        self._triage_model = model.with_structured_output(TriageResult, include_raw=True)
        self._compose_model = model.with_structured_output(DraftBody, include_raw=True)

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
            raw_result = self._triage_model.invoke(prompt)
            result = _parse_structured(TriageResult, raw_result)
        except Exception:
            result = None

        if result is None:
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
            raw_result = self._compose_model.invoke(prompt)
        except Exception as exc:
            raise LLMError(f"compose failed: {exc}") from exc

        result = _parse_structured(DraftBody, raw_result)
        if result is None:
            raise LLMError("compose failed: model did not return a usable draft")
        return result
