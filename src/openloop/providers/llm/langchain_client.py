"""Real model calls, behind the same port the stub implements.

Kept to the exact pattern given in the build plan: ``init_chat_model`` plus
``with_structured_output`` per contract. ``temperature`` is only passed when set -
current Claude models reject sampling parameters outright, which is why Phase 2 defaults
it to ``None``. Provider-specific tuning (reasoning effort, fallbacks) is verified against
the installed client library in Phase 9, not guessed here.
"""

from __future__ import annotations

from typing import Any

from openloop.config import LLMSettings
from openloop.domain.enums import Category, Fit, Urgency
from openloop.domain.models import (
    Application,
    DraftBody,
    EmailMessage,
    FitResult,
    JobPosting,
    JobSearchCriteria,
    TriageResult,
)
from openloop.providers.llm.base import LLMError
from openloop.providers.llm.prompts import (
    COMPOSE_SYSTEM,
    COMPOSE_USER,
    JUDGE_FIT_SYSTEM,
    JUDGE_FIT_USER,
    TRIAGE_SYSTEM,
    TRIAGE_USER,
)


def _avoid_listed(posting: JobPosting, criteria: JobSearchCriteria) -> bool:
    return posting.company.lower() in {c.lower() for c in criteria.avoid_companies}


def _judge_fit_user_prompt(
    *, profile: str, posting: JobPosting, criteria: JobSearchCriteria
) -> str:
    grad_year_range = "unspecified"
    if criteria.grad_year_min is not None or criteria.grad_year_max is not None:
        grad_year_range = f"{criteria.grad_year_min or '-'} to {criteria.grad_year_max or '-'}"
    return JUDGE_FIT_USER.format(
        profile=profile or "(not provided)",
        target_roles=", ".join(criteria.target_roles) or "unspecified",
        target_locations=", ".join(criteria.target_locations) or "unspecified",
        grad_year_range=grad_year_range,
        company=posting.company,
        role=posting.role,
        location=posting.location or "unspecified",
        description=posting.description,
    )


class LangChainLLM:
    def __init__(self, settings: LLMSettings) -> None:
        from langchain.chat_models import init_chat_model

        kwargs: dict[str, Any] = {"max_retries": settings.max_retries}
        if settings.temperature is not None:
            kwargs["temperature"] = settings.temperature

        model = init_chat_model(settings.resolved_model, model_provider=settings.provider, **kwargs)
        self._triage_model = model.with_structured_output(TriageResult)
        self._compose_model = model.with_structured_output(DraftBody)
        self._fit_model = model.with_structured_output(FitResult)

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

    def judge_fit(
        self, posting: JobPosting, profile: str, criteria: JobSearchCriteria
    ) -> FitResult:
        if _avoid_listed(posting, criteria):
            return FitResult(fit=Fit.CHECK, reason="avoid-listed company")

        prompt = [
            ("system", JUDGE_FIT_SYSTEM),
            ("user", _judge_fit_user_prompt(profile=profile, posting=posting, criteria=criteria)),
        ]
        try:
            result = self._fit_model.invoke(prompt)
        except Exception:
            # Degrading beats dying: one malformed response must not kill the run.
            # Routing to a human is the correct outcome when the model call fails.
            return FitResult(fit=Fit.CHECK, reason="fit judgment failed; routed to a human")
        if not isinstance(result, FitResult):
            raise LLMError(f"expected a FitResult, got {type(result).__name__}")
        return result
