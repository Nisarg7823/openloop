"""Cadence: when an application needs attention, and what to do about it.

Pure functions. No LLM, no IO. ``now`` is always injected rather than read from the
clock, which is what makes this exhaustively testable at exact day/hour boundaries
without ``freezegun``.
"""

from __future__ import annotations

from datetime import datetime

from openloop.config import CadenceSettings, GuardrailSettings
from openloop.domain.enums import ActionKind, Category, LoopKind, Stage, Urgency
from openloop.domain.models import Application, OpenLoop, PlannedAction, TriageResult


def detect_loops(
    apps: list[Application], cadence: CadenceSettings, now: datetime
) -> list[OpenLoop]:
    """One loop per application at most: the highest-priority rule that fires wins.

    Checked in precedence order, so an application already owed a reply from me never
    also surfaces as "going cold" or "needs a nudge" - those would be the wrong framing
    for the same underlying situation.
    """
    loops = [
        loop
        for app in apps
        if not app.stage.is_terminal
        if (loop := _detect_for_one(app, cadence, now)) is not None
    ]
    return sorted(loops, key=lambda loop: loop.priority, reverse=True)


def _detect_for_one(app: Application, cadence: CadenceSettings, now: datetime) -> OpenLoop | None:
    for detector in (
        _deadline_approaching,
        _cold_outreach_ready,
        _owed_by_me,
        _going_cold,
        _awaiting_their_reply,
    ):
        if loop := detector(app, cadence, now):
            return loop
    return None


def _deadline_approaching(
    app: Application, cadence: CadenceSettings, now: datetime
) -> OpenLoop | None:
    if app.deadline is None:
        return None
    hours_remaining = (app.deadline - now).total_seconds() / 3600
    if hours_remaining > cadence.deadline_warning_hours:
        return None
    priority = 100 if hours_remaining <= 0 else 95
    detail = (
        f"deadline passed {abs(hours_remaining):.0f}h ago"
        if hours_remaining <= 0
        else f"deadline in {hours_remaining:.0f}h"
    )
    return OpenLoop(
        application_key=app.key,
        kind=LoopKind.DEADLINE_APPROACHING,
        days_waiting=0.0,
        priority=priority,
        detail=detail,
    )


def _cold_outreach_ready(
    app: Application, cadence: CadenceSettings, now: datetime
) -> OpenLoop | None:
    if app.source != "job-search" or app.stage is not Stage.DISCOVERED:
        return None
    if not app.last_contact_address or app.last_outbound_at is not None:
        return None
    return OpenLoop(
        application_key=app.key,
        kind=LoopKind.COLD_OUTREACH_READY,
        days_waiting=0.0,
        priority=55,
        detail=f"contact: {app.last_contact_address}",
    )


def _owed_by_me(app: Application, cadence: CadenceSettings, now: datetime) -> OpenLoop | None:
    if not app.awaiting_my_reply:
        return None
    days_waiting = app.days_since_inbound(now)
    if days_waiting is None:
        return None
    # An offer is urgent the moment it arrives - waiting out the normal grace period
    # before surfacing it would be exactly the kind of delay this agent exists to avoid.
    threshold = 0.0 if app.stage is Stage.OFFER else cadence.reply_owed_after_days
    if days_waiting < threshold:
        return None
    extra_days = days_waiting - threshold
    priority = min(90, 70 + int(extra_days))
    return OpenLoop(
        application_key=app.key,
        kind=LoopKind.OWED_BY_ME,
        days_waiting=days_waiting,
        priority=priority,
        detail=f"they are waiting on a reply, sent {days_waiting:.1f}d ago",
    )


def _going_cold(app: Application, cadence: CadenceSettings, now: datetime) -> OpenLoop | None:
    # Going cold is bookkeeping about MY unanswered follow-ups, which only makes sense
    # when the ball was in their court, not mine.
    if app.awaiting_my_reply:
        return None
    if app.follow_ups_sent < cadence.max_follow_ups:
        return None
    last_activity = app.last_activity_at()
    days_silent = (now - last_activity).total_seconds() / 86_400
    if days_silent < cadence.ghost_after_days:
        return None
    return OpenLoop(
        application_key=app.key,
        kind=LoopKind.GOING_COLD,
        days_waiting=days_silent,
        priority=30,
        detail=f"silent for {days_silent:.0f}d after {app.follow_ups_sent} follow-ups",
    )


def _awaiting_their_reply(
    app: Application, cadence: CadenceSettings, now: datetime
) -> OpenLoop | None:
    if app.awaiting_my_reply:
        return None
    if app.follow_ups_sent >= cadence.max_follow_ups:
        return None
    days_waiting = app.days_since_outbound(now)
    if days_waiting is None:
        return None

    threshold = (
        cadence.nudge_after_days if app.follow_ups_sent == 0 else cadence.second_nudge_after_days
    )
    if days_waiting < threshold:
        return None

    if app.last_follow_up_at is not None:
        days_since_follow_up = (now - app.last_follow_up_at).total_seconds() / 86_400
        if days_since_follow_up < cadence.min_days_between_follow_ups:
            return None

    extra_days = days_waiting - threshold
    priority = min(65, 50 + int(extra_days))
    return OpenLoop(
        application_key=app.key,
        kind=LoopKind.AWAITING_THEIR_REPLY,
        days_waiting=days_waiting,
        priority=priority,
        detail=f"silent for {days_waiting:.1f}d since my last message",
    )


_URGENCY_FOR_ACTION: dict[ActionKind, Urgency] = {
    ActionKind.DRAFT_REPLY: Urgency.HIGH,
    ActionKind.DRAFT_FOLLOW_UP: Urgency.NORMAL,
    ActionKind.DRAFT_OUTREACH: Urgency.NORMAL,
    ActionKind.MARK_GHOSTED: Urgency.LOW,
    ActionKind.LOG_ONLY: Urgency.LOW,
}


def plan_action(
    loop: OpenLoop,
    app: Application,
    triage: TriageResult | None,
    guardrails: GuardrailSettings,
    run_id: str = "",
) -> PlannedAction:
    """Map a loop to what the agent proposes to do about it.

    ``run_id`` is optional and only used to make ``id`` deterministic across a resumed
    run; policy itself has no notion of a run. Call sites that care about id stability
    (the graph's plan node) pass it; tests are free to omit it.
    """
    if loop.kind is LoopKind.DEADLINE_APPROACHING:
        # Never auto-reply to a deadline - the candidate may have already submitted,
        # and a wrong guess here is expensive to undo.
        return _action(
            app,
            ActionKind.ESCALATE_TO_HUMAN,
            loop,
            run_id,
            rationale=f"Deadline approaching ({loop.detail}) - needs a human, not an auto-reply.",
            urgency=Urgency.CRITICAL if loop.priority >= 100 else Urgency.HIGH,
        )

    if triage is not None and triage.category is Category.OFFER:
        return _action(
            app,
            ActionKind.ESCALATE_TO_HUMAN,
            loop,
            run_id,
            rationale="This is an offer - never auto-reply to one.",
            urgency=Urgency.HIGH,
        )

    if triage is not None and triage.confidence < guardrails.min_triage_confidence:
        return _action(
            app,
            ActionKind.ESCALATE_TO_HUMAN,
            loop,
            run_id,
            rationale=f"Triage confidence {triage.confidence:.2f} is below the threshold "
            f"({guardrails.min_triage_confidence}) - a human should read this one.",
            urgency=Urgency.NORMAL,
        )

    if loop.kind is LoopKind.OWED_BY_ME:
        return _action(
            app,
            ActionKind.DRAFT_REPLY,
            loop,
            run_id,
            rationale=f"They are waiting on a reply ({loop.detail}).",
        )
    if loop.kind is LoopKind.AWAITING_THEIR_REPLY:
        return _action(
            app,
            ActionKind.DRAFT_FOLLOW_UP,
            loop,
            run_id,
            rationale=f"Worth a nudge ({loop.detail}).",
        )
    if loop.kind is LoopKind.COLD_OUTREACH_READY:
        return _action(
            app,
            ActionKind.DRAFT_OUTREACH,
            loop,
            run_id,
            rationale=f"Contact now available ({loop.detail}) - drafting cold outreach.",
        )
    if loop.kind is LoopKind.GOING_COLD:
        return _action(
            app,
            ActionKind.MARK_GHOSTED,
            loop,
            run_id,
            rationale=f"No response after {app.follow_ups_sent} follow-ups ({loop.detail}).",
        )

    # Every current LoopKind is handled above; this is a defensive fallback for a
    # future loop kind added here before its action mapping is.
    return _action(
        app, ActionKind.LOG_ONLY, loop, run_id, rationale=f"Noted: {loop.detail}."
    )  # pragma: no cover


def _action(
    app: Application,
    kind: ActionKind,
    loop: OpenLoop,
    run_id: str,
    *,
    rationale: str,
    urgency: Urgency | None = None,
) -> PlannedAction:
    return PlannedAction(
        id=PlannedAction.make_id(app.key, kind, run_id),
        application_key=app.key,
        kind=kind,
        loop_kind=loop.kind,
        rationale=rationale,
        urgency=urgency or _URGENCY_FOR_ACTION.get(kind, Urgency.NORMAL),
    )
