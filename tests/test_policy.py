from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from openloop.config import CadenceSettings, GuardrailSettings
from openloop.domain.enums import ActionKind, Category, LoopKind, Stage, Urgency
from openloop.domain.models import Application, OpenLoop, PlannedAction, TriageResult
from openloop.policy.cadence import detect_loops, plan_action
from openloop.policy.guardrails import cap_actions, redact, screen_recipient

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
CADENCE = CadenceSettings()
GUARDRAILS = GuardrailSettings()


def _app(**overrides: object) -> Application:
    fields: dict[str, object] = {
        "key": "co:vectorly",
        "company": "Vectorly",
        "role": "Backend Engineer",
        "stage": Stage.APPLIED,
        "first_seen_at": NOW - timedelta(days=30),
        "awaiting_my_reply": False,
        "follow_ups_sent": 0,
    }
    fields.update(overrides)
    return Application.model_validate(fields)


def _only_loop(apps: list[Application]) -> OpenLoop | None:
    loops = detect_loops(apps, CADENCE, NOW)
    assert len(loops) <= 1
    return loops[0] if loops else None


def _triage(**overrides: object) -> TriageResult:
    fields: dict[str, object] = {
        "category": Category.APPLICATION_ACK,
        "confidence": 0.9,
        "requires_reply": False,
        "summary": "ack",
    }
    fields.update(overrides)
    return TriageResult.model_validate(fields)


# ------------------------------------------------------------------ deadline_approaching


def test_deadline_approaching_fires_at_the_warning_boundary() -> None:
    app = _app(deadline=NOW + timedelta(hours=CADENCE.deadline_warning_hours))
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.DEADLINE_APPROACHING
    assert loop.priority == 95


def test_deadline_approaching_does_not_fire_one_hour_early() -> None:
    app = _app(deadline=NOW + timedelta(hours=CADENCE.deadline_warning_hours + 1))
    assert _only_loop([app]) is None


def test_deadline_approaching_is_priority_100_once_past() -> None:
    app = _app(deadline=NOW - timedelta(hours=1))
    loop = _only_loop([app])
    assert loop is not None
    assert loop.priority == 100


def test_deadline_approaching_outranks_owed_by_me() -> None:
    app = _app(
        deadline=NOW + timedelta(hours=1),
        awaiting_my_reply=True,
        last_inbound_at=NOW - timedelta(days=10),
    )
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.DEADLINE_APPROACHING


# ------------------------------------------------------------------------- owed_by_me


def test_owed_by_me_fires_at_the_boundary() -> None:
    app = _app(
        awaiting_my_reply=True,
        last_inbound_at=NOW - timedelta(days=CADENCE.reply_owed_after_days),
    )
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.OWED_BY_ME
    assert loop.priority == 70


def test_owed_by_me_does_not_fire_one_hour_early() -> None:
    app = _app(
        awaiting_my_reply=True,
        last_inbound_at=NOW - timedelta(days=CADENCE.reply_owed_after_days) + timedelta(hours=1),
    )
    assert _only_loop([app]) is None


def test_owed_by_me_priority_scales_with_wait_but_stays_below_deadline() -> None:
    app = _app(awaiting_my_reply=True, last_inbound_at=NOW - timedelta(days=50))
    loop = _only_loop([app])
    assert loop is not None
    assert 70 <= loop.priority < 95


def test_owed_by_me_requires_awaiting_my_reply() -> None:
    app = _app(awaiting_my_reply=False, last_inbound_at=NOW - timedelta(days=30))
    assert _only_loop([app]) is None


# -------------------------------------------------------------------- awaiting_their_reply


def test_first_nudge_fires_at_nudge_after_days_boundary() -> None:
    app = _app(
        follow_ups_sent=0,
        last_outbound_at=NOW - timedelta(days=CADENCE.nudge_after_days),
    )
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.AWAITING_THEIR_REPLY
    assert loop.priority == 50


def test_first_nudge_does_not_fire_one_hour_early() -> None:
    app = _app(
        follow_ups_sent=0,
        last_outbound_at=NOW - timedelta(days=CADENCE.nudge_after_days) + timedelta(hours=1),
    )
    assert _only_loop([app]) is None


def test_second_nudge_uses_the_longer_threshold() -> None:
    too_soon = _app(
        follow_ups_sent=1,
        last_outbound_at=NOW - timedelta(days=CADENCE.nudge_after_days),
        last_follow_up_at=NOW - timedelta(days=CADENCE.nudge_after_days),
    )
    assert _only_loop([too_soon]) is None

    ready = _app(
        follow_ups_sent=1,
        last_outbound_at=NOW - timedelta(days=CADENCE.second_nudge_after_days),
        last_follow_up_at=NOW - timedelta(days=CADENCE.second_nudge_after_days),
    )
    loop = _only_loop([ready])
    assert loop is not None
    assert loop.kind is LoopKind.AWAITING_THEIR_REPLY


def test_max_follow_ups_is_respected() -> None:
    app = _app(
        follow_ups_sent=CADENCE.max_follow_ups,
        last_outbound_at=NOW - timedelta(days=100),
        last_follow_up_at=NOW - timedelta(days=100),
    )
    # At max follow-ups, awaiting_their_reply must not fire again - but 100 days of
    # silence with max follow-ups sent is exactly what going_cold is for.
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.GOING_COLD


def test_min_days_between_follow_ups_suppresses_a_too_soon_nudge() -> None:
    app = _app(
        follow_ups_sent=1,
        last_outbound_at=NOW - timedelta(days=20),
        last_follow_up_at=NOW - timedelta(days=2),  # well under min_days_between_follow_ups
    )
    assert _only_loop([app]) is None


def test_min_days_between_follow_ups_boundary() -> None:
    app = _app(
        follow_ups_sent=1,
        last_outbound_at=NOW - timedelta(days=20),
        last_follow_up_at=NOW - timedelta(days=CADENCE.min_days_between_follow_ups),
    )
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.AWAITING_THEIR_REPLY


def test_no_prior_follow_up_does_not_need_the_min_days_gate() -> None:
    app = _app(follow_ups_sent=0, last_outbound_at=NOW - timedelta(days=10), last_follow_up_at=None)
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.AWAITING_THEIR_REPLY


def test_awaiting_their_reply_does_not_fire_when_awaiting_my_reply() -> None:
    # Old outbound message, but they replied since (awaiting_my_reply=True) and that
    # reply is too fresh to owe a reply yet either - correctly, no loop at all.
    app = _app(
        awaiting_my_reply=True,
        last_outbound_at=NOW - timedelta(days=30),
        last_inbound_at=NOW - timedelta(hours=1),
    )
    assert _only_loop([app]) is None


# -------------------------------------------------------------------------- going_cold


def test_going_cold_fires_at_the_boundary() -> None:
    app = _app(
        follow_ups_sent=CADENCE.max_follow_ups,
        last_outbound_at=NOW - timedelta(days=CADENCE.ghost_after_days),
        last_inbound_at=NOW - timedelta(days=CADENCE.ghost_after_days + 10),
    )
    loop = _only_loop([app])
    assert loop is not None
    assert loop.kind is LoopKind.GOING_COLD
    assert loop.priority == 30


def test_going_cold_does_not_fire_one_hour_early() -> None:
    app = _app(
        follow_ups_sent=CADENCE.max_follow_ups,
        last_outbound_at=NOW - timedelta(days=CADENCE.ghost_after_days) + timedelta(hours=1),
    )
    assert _only_loop([app]) is None


def test_max_follow_ups_gates_going_cold() -> None:
    # Only one follow-up sent (below max), ancient silence, and the min-days gate
    # suppresses a nudge too - no loop at all is the correct outcome, not a premature ghost.
    app = _app(
        follow_ups_sent=1,
        last_outbound_at=NOW - timedelta(days=100),
        last_inbound_at=NOW - timedelta(days=102),
        last_follow_up_at=NOW - timedelta(days=1),
    )
    assert _only_loop([app]) is None


# ----------------------------------------------------------------------- terminal stages


@pytest.mark.parametrize("stage", [Stage.REJECTED, Stage.GHOSTED, Stage.WITHDRAWN])
def test_terminal_stages_produce_no_loops(stage: Stage) -> None:
    app = _app(stage=stage, deadline=NOW - timedelta(hours=1), awaiting_my_reply=True)
    assert detect_loops([app], CADENCE, NOW) == []


# ---------------------------------------------------------------------------- ordering


def test_detect_loops_sorts_by_priority_descending() -> None:
    cold = _app(
        key="co:cold",
        follow_ups_sent=CADENCE.max_follow_ups,
        last_outbound_at=NOW - timedelta(days=CADENCE.ghost_after_days),
    )
    owed = _app(key="co:owed", awaiting_my_reply=True, last_inbound_at=NOW - timedelta(days=10))
    deadline = _app(key="co:deadline", deadline=NOW - timedelta(hours=1))

    loops = detect_loops([cold, owed, deadline], CADENCE, NOW)
    assert [loop.application_key for loop in loops] == ["co:deadline", "co:owed", "co:cold"]


# -------------------------------------------------------------------------- plan_action


def _loop(kind: LoopKind, priority: int = 50, **overrides: object) -> OpenLoop:
    fields: dict[str, object] = {
        "application_key": "co:vectorly",
        "kind": kind,
        "days_waiting": 10.0,
        "priority": priority,
    }
    fields.update(overrides)
    return OpenLoop.model_validate(fields)


def test_deadline_loop_always_escalates() -> None:
    action = plan_action(
        _loop(LoopKind.DEADLINE_APPROACHING, priority=100), _app(), None, GUARDRAILS
    )
    assert action.kind is ActionKind.ESCALATE_TO_HUMAN
    assert action.urgency is Urgency.CRITICAL


def test_offer_escalates_even_though_the_loop_says_owed_by_me() -> None:
    action = plan_action(
        _loop(LoopKind.OWED_BY_ME),
        _app(awaiting_my_reply=True),
        _triage(category=Category.OFFER, requires_reply=True),
        GUARDRAILS,
    )
    assert action.kind is ActionKind.ESCALATE_TO_HUMAN


def test_low_confidence_escalates_even_though_the_loop_says_owed_by_me() -> None:
    action = plan_action(
        _loop(LoopKind.OWED_BY_ME),
        _app(awaiting_my_reply=True),
        _triage(confidence=0.3),
        GUARDRAILS,
    )
    assert action.kind is ActionKind.ESCALATE_TO_HUMAN


def test_confidence_at_the_threshold_does_not_escalate() -> None:
    action = plan_action(
        _loop(LoopKind.OWED_BY_ME),
        _app(awaiting_my_reply=True),
        _triage(confidence=GUARDRAILS.min_triage_confidence),
        GUARDRAILS,
    )
    assert action.kind is ActionKind.DRAFT_REPLY


def test_owed_by_me_maps_to_draft_reply() -> None:
    action = plan_action(_loop(LoopKind.OWED_BY_ME), _app(awaiting_my_reply=True), None, GUARDRAILS)
    assert action.kind is ActionKind.DRAFT_REPLY


def test_awaiting_their_reply_maps_to_draft_follow_up() -> None:
    action = plan_action(_loop(LoopKind.AWAITING_THEIR_REPLY), _app(), None, GUARDRAILS)
    assert action.kind is ActionKind.DRAFT_FOLLOW_UP


def test_going_cold_maps_to_mark_ghosted() -> None:
    action = plan_action(_loop(LoopKind.GOING_COLD), _app(follow_ups_sent=2), None, GUARDRAILS)
    assert action.kind is ActionKind.MARK_GHOSTED


def test_plan_action_ids_are_deterministic_given_a_run_id() -> None:
    first = plan_action(_loop(LoopKind.OWED_BY_ME), _app(), None, GUARDRAILS, run_id="run-1")
    second = plan_action(_loop(LoopKind.OWED_BY_ME), _app(), None, GUARDRAILS, run_id="run-1")
    assert first.id == second.id


def test_every_action_has_a_rationale() -> None:
    for kind in LoopKind:
        action = plan_action(
            _loop(kind), _app(awaiting_my_reply=True, follow_ups_sent=2), None, GUARDRAILS
        )
        assert action.rationale.strip()


# ------------------------------------------------------------------------ screen_recipient


def test_blocked_domain_is_rejected() -> None:
    assert screen_recipient("jobs@indeed.com", GUARDRAILS) is not None


def test_noreply_address_is_blocked() -> None:
    assert screen_recipient("no-reply@somecompany.com", GUARDRAILS) is not None


def test_ordinary_address_is_allowed() -> None:
    assert screen_recipient("dana.osei@vectorly.io", GUARDRAILS) is None


def test_subdomain_of_a_blocked_domain_is_also_blocked() -> None:
    assert screen_recipient("careers@jobs.indeed.com", GUARDRAILS) is not None


# ----------------------------------------------------------------------------- cap_actions


def _planned(key: str) -> PlannedAction:
    return PlannedAction(
        id=key, application_key=key, kind=ActionKind.DRAFT_FOLLOW_UP, rationale="r"
    )


def test_cap_actions_keeps_the_highest_priorities_and_preserves_order() -> None:
    actions = [_planned("a"), _planned("b"), _planned("c"), _planned("d")]
    allowed, deferred = cap_actions(actions, 2)
    assert [a.id for a in allowed] == ["a", "b"]
    assert [a.id for a in deferred] == ["c", "d"]


def test_cap_actions_limit_zero_defers_everything() -> None:
    actions = [_planned("a"), _planned("b")]
    allowed, deferred = cap_actions(actions, 0)
    assert allowed == []
    assert [a.id for a in deferred] == ["a", "b"]


def test_cap_actions_limit_above_count_defers_nothing() -> None:
    actions = [_planned("a")]
    allowed, deferred = cap_actions(actions, 5)
    assert allowed == actions
    assert deferred == []


def test_cap_actions_rejects_a_negative_limit() -> None:
    with pytest.raises(ValueError, match="negative"):
        cap_actions([_planned("a")], -1)


# --------------------------------------------------------------------------------- redact


def test_redact_masks_an_email_address() -> None:
    result = redact("Reach me at jane.doe@example.com if you have questions.")
    assert "jane.doe@example.com" not in result
    assert "[redacted-email]" in result


def test_redact_masks_a_phone_number() -> None:
    result = redact("Call me at 415-555-0100 this week.")
    assert "415-555-0100" not in result
    assert "[redacted-phone]" in result


def test_redact_leaves_ordinary_text_untouched() -> None:
    assert redact("Thanks for applying to the role.") == "Thanks for applying to the role."


def test_cold_outreach_ready_fires_when_contact_is_filled() -> None:
    app = _app(
        stage=Stage.DISCOVERED, source="job-search", last_contact_address="hr@acme.com"
    )
    loops = detect_loops([app], CADENCE, NOW)
    assert loops[0].kind is LoopKind.COLD_OUTREACH_READY


def test_cold_outreach_ready_does_not_fire_without_contact() -> None:
    app = _app(stage=Stage.DISCOVERED, source="job-search")
    assert detect_loops([app], CADENCE, NOW) == []


def test_cold_outreach_ready_does_not_refire_after_sending() -> None:
    app = _app(
        stage=Stage.DISCOVERED,
        source="job-search",
        last_contact_address="hr@acme.com",
        last_outbound_at=NOW - timedelta(days=1),
    )
    assert detect_loops([app], CADENCE, NOW) == []


def test_plan_action_for_cold_outreach_ready_drafts_outreach() -> None:
    app = _app(stage=Stage.DISCOVERED, source="job-search", last_contact_address="hr@acme.com")
    loop = _only_loop([app])
    assert loop is not None
    action = plan_action(loop, app, None, GUARDRAILS)
    assert action.kind is ActionKind.DRAFT_OUTREACH
    assert action.urgency is Urgency.NORMAL
