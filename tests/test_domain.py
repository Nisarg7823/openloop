from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from openloop.domain.enums import (
    CATEGORY_TO_STAGE,
    ActionKind,
    Category,
    Disposition,
    Fit,
    LoopKind,
    Stage,
)
from openloop.domain.models import (
    Application,
    BriefItem,
    DailyBrief,
    EmailMessage,
    ExecutionResult,
    JobSearchRow,
    OpenLoop,
    PlannedAction,
    StageChange,
    TriagedMessage,
    TriageResult,
)

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _message(**overrides: object) -> EmailMessage:
    fields: dict[str, object] = {
        "id": "m-1",
        "thread_id": "t-1",
        "sender": "Priya Nair <priya@tessellate.io>",
        "subject": "Hello",
        "body": "Hi there",
        "received_at": NOW,
    }
    fields.update(overrides)
    return EmailMessage.model_validate(fields)


def _triage(**overrides: object) -> TriageResult:
    fields: dict[str, object] = {
        "category": Category.RECRUITER_OUTREACH,
        "confidence": 0.9,
        "requires_reply": True,
        "summary": "Recruiter reaching out.",
    }
    fields.update(overrides)
    return TriageResult.model_validate(fields)


# ------------------------------------------------------------------------ enums


def test_funnel_ranks_strictly_increase() -> None:
    funnel = [
        Stage.DISCOVERED,
        Stage.APPLIED,
        Stage.SCREEN,
        Stage.ASSESSMENT,
        Stage.TECHNICAL,
        Stage.ONSITE,
        Stage.OFFER,
    ]
    ranks = [stage.rank for stage in funnel]
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks)


def test_terminal_stages_outrank_the_whole_funnel() -> None:
    top_of_funnel = max(stage.rank for stage in Stage if not stage.is_terminal)
    for stage in (Stage.REJECTED, Stage.GHOSTED, Stage.WITHDRAWN):
        assert stage.is_terminal
        assert stage.rank > top_of_funnel


def test_offer_is_not_terminal() -> None:
    assert not Stage.OFFER.is_terminal


def test_category_to_stage_covers_every_pipeline_event() -> None:
    pipeline_events = {c for c in Category if c.is_pipeline_event}
    assert set(CATEGORY_TO_STAGE) == pipeline_events
    assert Category.IRRELEVANT not in CATEGORY_TO_STAGE


def test_only_draft_kinds_need_a_draft() -> None:
    assert {k for k in ActionKind if k.needs_draft} == {
        ActionKind.DRAFT_REPLY,
        ActionKind.DRAFT_FOLLOW_UP,
        ActionKind.DRAFT_OUTREACH,
    }


# ----------------------------------------------------------------------- models


def test_naive_received_at_is_coerced_to_utc() -> None:
    message = _message(received_at=datetime(2026, 12, 1, 8, 30))
    assert message.received_at.tzinfo is UTC
    assert message.received_at == datetime(2026, 12, 1, 8, 30, tzinfo=UTC)


def test_sender_domain_handles_display_name_form() -> None:
    assert _message().sender_domain == "tessellate.io"
    assert _message(sender="jobs@NoReply.LinkedIn.com").sender_domain == "noreply.linkedin.com"


def test_excerpt_cuts_quoted_reply() -> None:
    fresh = "Thanks for the update, Tuesday works well for me. " * 6
    quoted = "\nOn Mon, 1 Dec 2026 at 10:00, Priya wrote:\n> Are you free Tuesday?"
    excerpt = _message(body=fresh + quoted).excerpt()
    assert "Priya wrote" not in excerpt
    assert "Are you free" not in excerpt
    assert excerpt.startswith("Thanks for the update")


def test_excerpt_ignores_markers_too_early_to_be_quotes() -> None:
    body = "Hi,\nOn reflection I'd love to chat further about the role."
    assert _message(body=body).excerpt() == body


def test_excerpt_truncates_to_limit() -> None:
    excerpt = _message(body="x" * 5000).excerpt(limit=100)
    assert len(excerpt) == 101
    assert excerpt.endswith("…")


def test_messages_are_immutable_and_strict() -> None:
    message = _message()
    with pytest.raises(ValidationError):
        message.subject = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        _message(unexpected_field=1)


def test_triage_confidence_is_bounded() -> None:
    with pytest.raises(ValidationError):
        _triage(confidence=1.5)


def test_application_key_slugs_company() -> None:
    triaged = TriagedMessage(message=_message(), triage=_triage(company="Northbeam Labs"))
    assert triaged.application_key == "co:northbeam-labs"


@pytest.mark.parametrize("company", [None, "", "  ", "!!!"])
def test_application_key_falls_back_to_thread(company: str | None) -> None:
    triaged = TriagedMessage(message=_message(thread_id="t-xyz"), triage=_triage(company=company))
    assert triaged.application_key == "thread:t-xyz"


def test_application_day_helpers_use_injected_now() -> None:
    app = Application(
        key="co:vectorly",
        first_seen_at=NOW - timedelta(days=11),
        last_inbound_at=NOW - timedelta(days=11),
        last_outbound_at=NOW - timedelta(days=9),
    )
    assert app.days_since_inbound(NOW) == pytest.approx(11.0)
    assert app.days_since_outbound(NOW) == pytest.approx(9.0)
    assert app.last_activity_at() == NOW - timedelta(days=9)


def test_application_without_activity_falls_back_to_first_seen() -> None:
    app = Application(key="co:x", first_seen_at=NOW)
    assert app.days_since_inbound(NOW) is None
    assert app.last_activity_at() == NOW


def test_open_loop_urgency_threshold() -> None:

    def loop(priority: int) -> OpenLoop:
        return OpenLoop(
            application_key="co:x", kind=LoopKind.OWED_BY_ME, days_waiting=3, priority=priority
        )

    assert loop(70).is_urgent
    assert not loop(69).is_urgent


def test_planned_action_ids_are_deterministic() -> None:
    first = PlannedAction.make_id("co:vectorly", ActionKind.DRAFT_FOLLOW_UP, "run-1")
    assert first == PlannedAction.make_id("co:vectorly", ActionKind.DRAFT_FOLLOW_UP, "run-1")
    assert len(first) == 12
    assert first != PlannedAction.make_id("co:vectorly", ActionKind.DRAFT_FOLLOW_UP, "run-2")
    assert first != PlannedAction.make_id("co:vectorly", ActionKind.DRAFT_REPLY, "run-1")


# ------------------------------------------------------------------------ brief


def test_empty_brief_says_inbox_is_quiet() -> None:
    text = DailyBrief(run_id="run-0").to_text()
    assert "Nothing open. Inbox is quiet." in text
    assert "Errors" not in text


def test_populated_brief_renders_every_section() -> None:
    brief = DailyBrief(
        run_id="run-1",
        messages_seen=12,
        new_applications=("co:vectorly",),
        stage_changes=(
            StageChange(
                application_key="co:paloma-grid",
                from_stage=Stage.APPLIED,
                to_stage=Stage.REJECTED,
            ),
        ),
        items=(
            BriefItem(
                application_key="co:vectorly",
                company="Vectorly",
                role="Backend Engineer",
                stage=Stage.APPLIED,
                priority=55,
                action=ActionKind.DRAFT_FOLLOW_UP,
                detail="silent for 9 days",
            ),
        ),
        actions_taken=(
            ExecutionResult(
                action_id="abc",
                application_key="co:vectorly",
                disposition=Disposition.SAVED_AS_DRAFT,
            ),
        ),
        errors=("triage failed for m-9",),
    )
    text = brief.to_text()
    assert "Messages processed: 12" in text
    assert "co:paloma-grid: applied → rejected" in text
    assert "Vectorly (Backend Engineer)" in text
    assert "draft_follow_up" in text
    assert "saved_as_draft" in text
    assert "triage failed for m-9" in text
    assert "Inbox is quiet" not in text


def test_action_kind_draft_outreach_needs_draft() -> None:
    assert ActionKind.DRAFT_OUTREACH.needs_draft is True


def test_fit_enum_values_match_sheet_labels() -> None:
    assert [f.value for f in Fit] == ["strong", "good", "check"]


def test_job_search_row_round_trips_fit() -> None:
    row = JobSearchRow(
        company="Acme",
        fit=Fit.STRONG,
        why_it_fits="matches",
        source="greenhouse",
        link="https://example.com/job/1",
        date_added=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert row.fit is Fit.STRONG
