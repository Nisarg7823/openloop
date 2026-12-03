"""Pipeline models. No IO, no LLM, no framework: everything downstream depends on these."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from openloop.domain.enums import (
    ActionKind,
    Category,
    Disposition,
    Fit,
    LoopKind,
    Stage,
    Urgency,
    Verdict,
)

# Markers that begin quoted history or a signature separator. Only honoured past
# _MIN_EXCERPT_CUT so a short reply that opens with "On Monday..." is not cut to nothing.
_QUOTE_MARKERS: tuple[str, ...] = ("\nOn ", "\n>", "\n-----Original Message-----", "\n--\n")
_MIN_EXCERPT_CUT = 200

_SECONDS_PER_DAY = 86_400.0


def _as_utc(value: datetime | None) -> datetime | None:
    # Naive datetimes are assumed to be UTC. Mixing naive and aware values makes every
    # downstream subtraction raise, so they are normalised at the boundary instead.
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Base(BaseModel):
    """Immutable value object. extra="forbid" turns a typo'd field into an error, not data loss."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# --------------------------------------------------------------------------- inputs


class EmailMessage(Base):
    id: str
    thread_id: str
    sender: str
    sender_name: str = ""
    recipients: tuple[str, ...] = ()
    subject: str = ""
    body: str = ""
    received_at: datetime
    is_outbound: bool = False
    labels: tuple[str, ...] = ()

    @field_validator("received_at")
    @classmethod
    def _coerce_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    @property
    def sender_domain(self) -> str:
        _, _, domain = self.sender.rpartition("@")
        return domain.lower().strip("> ")

    def excerpt(self, limit: int = 1200) -> str:
        """The body without quoted history or signature separator, truncated to ``limit``.

        Quoted replies and signatures are where token budgets die: a five-message thread
        repeats itself five times.
        """
        body = self.body
        cuts = [
            idx for marker in _QUOTE_MARKERS if (idx := body.find(marker, _MIN_EXCERPT_CUT)) != -1
        ]
        if cuts:
            body = body[: min(cuts)]
        body = body.strip()
        if len(body) > limit:
            body = body[:limit].rstrip() + "…"
        return body


class JobSearchCriteria(Base):
    """Structured search/judging criteria, hand-kept in sync with the free-form candidate
    profile markdown (see docs/job-discovery.md) rather than parsed out of it."""

    target_roles: tuple[str, ...] = ()
    target_locations: tuple[str, ...] = ()
    target_companies: tuple[str, ...] = ()
    avoid_companies: tuple[str, ...] = ()
    grad_year_min: int | None = None
    grad_year_max: int | None = None


class JobPosting(Base):
    company: str
    role: str
    location: str | None = None
    url: str
    source: str
    description: str = ""
    posted_at: datetime | None = None

    @field_validator("posted_at")
    @classmethod
    def _coerce_utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


# ---------------------------------------------------------------- LLM contracts
# Not frozen: with_structured_output populates these. The field descriptions are sent
# to the model as the schema, so they are effectively part of the prompt.


class TriageResult(BaseModel):
    category: Category = Field(
        description="What this email is in the context of a job search. Use 'irrelevant' "
        "for anything that is not about a specific application, including job-alert digests."
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Honest confidence in the category, 0 to 1. Low confidence routes the "
        "message to a human, which is the correct outcome when unsure.",
    )
    company: str | None = Field(
        default=None,
        description="The hiring company, not the ATS vendor or recruiting agency. "
        "Null when it cannot be determined.",
    )
    role: str | None = Field(
        default=None, description="The job title being discussed, if stated. Null otherwise."
    )
    requires_reply: bool = Field(
        description="True only if a person is genuinely waiting on a reply from the candidate."
    )
    urgency: Urgency = Field(
        default=Urgency.NORMAL, description="How quickly the candidate should act on this."
    )
    deadline: datetime | None = Field(
        default=None,
        description="An explicit deadline stated in the email, ISO-8601. Never invent one.",
    )
    summary: str = Field(
        max_length=300, description="One or two sentences on what the email says or asks."
    )
    reasoning: str = Field(
        default="", max_length=400, description="Brief justification for the category chosen."
    )

    @field_validator("deadline")
    @classmethod
    def _coerce_utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


class DraftBody(BaseModel):
    subject: str = Field(description="Email subject line. Keep the thread's subject when replying.")
    body: str = Field(
        description="Plain-text email body, under 150 words, signed off as the candidate."
    )
    rationale: str = Field(
        default="",
        max_length=300,
        description="Why this draft says what it says, for the human reviewing it.",
    )


class FitResult(BaseModel):
    fit: Fit
    reason: str = Field(max_length=300, description="One-line reason for the fit label.")


# ------------------------------------------------------------------ agent artifacts


class TriagedMessage(Base):
    message: EmailMessage
    triage: TriageResult

    @property
    def application_key(self) -> str:
        # Falling back to the thread keeps every message attached to something, so an
        # extraction miss degrades into a per-thread application rather than lost mail.
        company = slugify(self.triage.company or "")
        if company:
            return f"co:{company}"
        return f"thread:{self.message.thread_id}"


class Application(BaseModel):
    """Business state for one job application. Mutable: reconcile and execute update it."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    key: str
    company: str | None = None
    role: str | None = None
    stage: Stage = Stage.DISCOVERED
    source: str = "email"
    thread_ids: set[str] = Field(default_factory=set)
    first_seen_at: datetime
    last_inbound_at: datetime | None = None
    last_outbound_at: datetime | None = None
    deadline: datetime | None = None
    follow_ups_sent: int = Field(default=0, ge=0)
    last_follow_up_at: datetime | None = None
    awaiting_my_reply: bool = False
    # Who to write to and what to reference, carried forward so a follow-up can still be
    # drafted on a day with no new mail for this thread - which is the whole point of a
    # nudge: reconcile sets these from the most recent inbound message it processes.
    last_contact_address: str | None = None
    last_inbound_message_id: str | None = None
    notes: list[str] = Field(default_factory=list)

    @field_validator(
        "first_seen_at", "last_inbound_at", "last_outbound_at", "deadline", "last_follow_up_at"
    )
    @classmethod
    def _coerce_utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)

    # `now` is injected rather than read from the clock so cadence logic can be tested
    # at exact boundaries without freezegun.
    def days_since_inbound(self, now: datetime) -> float | None:
        return _days_between(self.last_inbound_at, now)

    def days_since_outbound(self, now: datetime) -> float | None:
        return _days_between(self.last_outbound_at, now)

    def last_activity_at(self) -> datetime:
        stamps = [s for s in (self.last_inbound_at, self.last_outbound_at) if s is not None]
        return max(stamps) if stamps else self.first_seen_at


def _days_between(then: datetime | None, now: datetime) -> float | None:
    if then is None:
        return None
    return (now - then).total_seconds() / _SECONDS_PER_DAY


class JobSearchRow(Base):
    """One row of the Job Search Tracker sheet tab."""

    company: str
    role: str | None = None
    location: str | None = None
    fit: Fit
    why_it_fits: str
    source: str
    link: str
    date_added: datetime
    contact_email: str | None = None
    status: str = "new"

    @field_validator("date_added")
    @classmethod
    def _coerce_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class OpenLoop(Base):
    application_key: str
    kind: LoopKind
    days_waiting: float
    priority: int = Field(ge=0, le=100)
    detail: str = ""

    @property
    def is_urgent(self) -> bool:
        return self.priority >= 70


class PlannedAction(Base):
    id: str
    application_key: str
    kind: ActionKind
    loop_kind: LoopKind | None = None
    rationale: str
    urgency: Urgency = Urgency.NORMAL
    reply_to_message_id: str | None = None

    @staticmethod
    def make_id(application_key: str, kind: ActionKind, run_id: str) -> str:
        # Deterministic so a run resumed from a checkpoint regenerates identical ids and
        # the reviewer's verdicts still line up with the actions they were given for.
        digest = hashlib.sha256(f"{application_key}|{kind}|{run_id}".encode()).hexdigest()
        return digest[:12]


class Draft(Base):
    action_id: str
    application_key: str
    to: str
    subject: str
    body: str
    rationale: str = ""
    in_reply_to: str | None = None
    thread_id: str | None = None


class ReviewDecision(Base):
    action_id: str
    verdict: Verdict
    edited_body: str | None = None
    comment: str | None = None


class ExecutionResult(Base):
    action_id: str
    application_key: str
    disposition: Disposition
    detail: str = ""
    provider_ref: str | None = None


class StageChange(Base):
    application_key: str
    from_stage: Stage | None
    to_stage: Stage


class BriefItem(Base):
    application_key: str
    company: str | None = None
    role: str | None = None
    stage: Stage
    loop_kind: LoopKind | None = None
    priority: int = 0
    action: ActionKind | None = None
    detail: str = ""

    @property
    def label(self) -> str:
        name = self.company or self.application_key
        return f"{name} ({self.role})" if self.role else name


class DailyBrief(Base):
    run_id: str
    messages_seen: int = 0
    new_applications: tuple[str, ...] = ()
    stage_changes: tuple[StageChange, ...] = ()
    items: tuple[BriefItem, ...] = ()
    actions_taken: tuple[ExecutionResult, ...] = ()
    errors: tuple[str, ...] = ()

    def to_text(self) -> str:
        lines = [f"openloop brief · run {self.run_id}", f"Messages processed: {self.messages_seen}"]

        if self.new_applications:
            lines.append(f"New applications: {', '.join(self.new_applications)}")

        if self.stage_changes:
            lines.append("Stage changes:")
            for change in self.stage_changes:
                before = change.from_stage.value if change.from_stage else "new"
                lines.append(f"  - {change.application_key}: {before} → {change.to_stage.value}")

        lines.append("")
        if self.items:
            lines.append("Open loops:")
            for item in self.items:
                action = f" → {item.action.value}" if item.action else ""
                detail = f" — {item.detail}" if item.detail else ""
                lines.append(
                    f"  [{item.priority:>3}] {item.label} · {item.stage.value}{detail}{action}"
                )
        else:
            lines.append("Nothing open. Inbox is quiet.")

        if self.actions_taken:
            lines.append("")
            lines.append("Actions taken:")
            for result in self.actions_taken:
                detail = f" — {result.detail}" if result.detail else ""
                lines.append(f"  - {result.application_key}: {result.disposition.value}{detail}")

        if self.errors:
            lines.append("")
            lines.append("Errors:")
            lines.extend(f"  ! {error}" for error in self.errors)

        return "\n".join(lines)
