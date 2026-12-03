"""Closed vocabularies the whole pipeline speaks.

Kept as StrEnums so they serialise to plain strings in SQLite, checkpoints and LLM
structured output without custom encoders.
"""

from __future__ import annotations

from enum import StrEnum


class Category(StrEnum):
    """What an inbound email *is*, as far as the job search is concerned."""

    RECRUITER_OUTREACH = "recruiter_outreach"
    APPLICATION_ACK = "application_ack"
    INTERVIEW_INVITE = "interview_invite"
    ASSESSMENT_TASK = "assessment_task"
    SCHEDULING = "scheduling"
    NEEDS_INFO = "needs_info"
    REJECTION = "rejection"
    OFFER = "offer"
    IRRELEVANT = "irrelevant"

    @property
    def is_pipeline_event(self) -> bool:
        return self is not Category.IRRELEVANT


class Stage(StrEnum):
    """Where an application sits in the funnel."""

    DISCOVERED = "discovered"
    APPLIED = "applied"
    SCREEN = "screen"
    ASSESSMENT = "assessment"
    TECHNICAL = "technical"
    ONSITE = "onsite"
    OFFER = "offer"
    REJECTED = "rejected"
    GHOSTED = "ghosted"
    WITHDRAWN = "withdrawn"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL_STAGES

    @property
    def rank(self) -> int:
        return _STAGE_RANK[self]


_TERMINAL_STAGES: frozenset[Stage] = frozenset({Stage.REJECTED, Stage.GHOSTED, Stage.WITHDRAWN})

# Stages only ever advance to a higher rank. Terminal stages sit at 10, above the whole
# funnel, so a stale "thanks for applying" that lands after a rejection cannot reopen a
# closed application. Offer is deliberately not terminal: you can still decline it.
_STAGE_RANK: dict[Stage, int] = {
    Stage.DISCOVERED: 0,
    Stage.APPLIED: 1,
    Stage.SCREEN: 2,
    Stage.ASSESSMENT: 3,
    Stage.TECHNICAL: 4,
    Stage.ONSITE: 5,
    Stage.OFFER: 6,
    Stage.REJECTED: 10,
    Stage.GHOSTED: 10,
    Stage.WITHDRAWN: 10,
}


class LoopKind(StrEnum):
    """Why an application needs attention right now."""

    OWED_BY_ME = "owed_by_me"
    AWAITING_THEIR_REPLY = "awaiting_their_reply"
    DEADLINE_APPROACHING = "deadline_approaching"
    GOING_COLD = "going_cold"
    COLD_OUTREACH_READY = "cold_outreach_ready"


class ActionKind(StrEnum):
    """What the agent proposes to do about an open loop."""

    DRAFT_REPLY = "draft_reply"
    DRAFT_FOLLOW_UP = "draft_follow_up"
    DRAFT_OUTREACH = "draft_outreach"
    ESCALATE_TO_HUMAN = "escalate_to_human"
    MARK_GHOSTED = "mark_ghosted"
    LOG_ONLY = "log_only"

    @property
    def needs_draft(self) -> bool:
        return self in (
            ActionKind.DRAFT_REPLY,
            ActionKind.DRAFT_FOLLOW_UP,
            ActionKind.DRAFT_OUTREACH,
        )


class Fit(StrEnum):
    """How well a discovered posting matches the candidate, matching the user's own
    existing sheet labels/colors exactly."""

    STRONG = "strong"
    GOOD = "good"
    CHECK = "check"


class Urgency(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class Verdict(StrEnum):
    """A human's answer at the review gate."""

    APPROVE = "approve"
    EDIT = "edit"
    REJECT = "reject"
    DEFER = "defer"


class Disposition(StrEnum):
    """What actually happened to a planned action."""

    SENT = "sent"
    SAVED_AS_DRAFT = "saved_as_draft"
    SKIPPED = "skipped"
    BLOCKED_BY_GUARDRAIL = "blocked_by_guardrail"
    FAILED = "failed"


# Scheduling and needs_info map to stages already reached, not new ones: they are
# activity on an existing thread, and rank-gated advancement makes them harmless no-ops
# when the application is further along.
CATEGORY_TO_STAGE: dict[Category, Stage] = {
    Category.RECRUITER_OUTREACH: Stage.DISCOVERED,
    Category.APPLICATION_ACK: Stage.APPLIED,
    Category.INTERVIEW_INVITE: Stage.SCREEN,
    Category.ASSESSMENT_TASK: Stage.ASSESSMENT,
    Category.SCHEDULING: Stage.SCREEN,
    Category.NEEDS_INFO: Stage.APPLIED,
    Category.REJECTION: Stage.REJECTED,
    Category.OFFER: Stage.OFFER,
}
