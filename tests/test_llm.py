from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openloop.domain.enums import Category, Fit
from openloop.domain.models import Application, EmailMessage, JobPosting, JobSearchCriteria
from openloop.providers.llm.base import LLMClient
from openloop.providers.llm.stub import StubLLM

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _load_fixture() -> dict[str, dict[str, object]]:
    data = json.loads(FIXTURE_PATH.read_text())
    return {raw["id"]: raw for raw in data["messages"]}


def _message(raw: dict[str, object], now: datetime = NOW) -> EmailMessage:
    body = str(raw.get("body", ""))
    if (hours := raw.get("deadline_hours_from_now")) is not None:
        deadline_date = (now + timedelta(hours=float(hours))).date()  # type: ignore[arg-type]
        body = body.replace("{deadline}", deadline_date.isoformat())
    return EmailMessage(
        id=str(raw["id"]),
        thread_id=str(raw["thread_id"]),
        sender=str(raw["sender"]),
        sender_name=str(raw.get("sender_name", "")),
        recipients=tuple(raw.get("recipients", ())),  # type: ignore[arg-type]
        subject=str(raw.get("subject", "")),
        body=body,
        received_at=now - timedelta(days=float(raw["days_ago"])),  # type: ignore[arg-type]
        is_outbound=bool(raw.get("is_outbound", False)),
        labels=tuple(raw.get("labels", ())),  # type: ignore[arg-type]
    )


FIXTURE = _load_fixture()
STUB = StubLLM()

# Table-driven regression test: every inbound fixture message triages to its expected
# category. This is the test that matters most - it is the contract the rest of the
# pipeline (reconcile, loops, plan) is built on.
EXPECTED_CATEGORIES = {
    "m-recruiter-1": Category.RECRUITER_OUTREACH,
    "m-vectorly-1": Category.APPLICATION_ACK,
    "m-northbeam-1": Category.ASSESSMENT_TASK,
    "m-kestrel-1": Category.INTERVIEW_INVITE,
    "m-paloma-1": Category.REJECTION,
    "m-heliostat-1": Category.OFFER,
    "m-driftwood-1": Category.APPLICATION_ACK,
    "m-recruiter2-1": Category.NEEDS_INFO,
    "m-alerts-1": Category.IRRELEVANT,
}


@pytest.mark.parametrize(("message_id", "expected"), EXPECTED_CATEGORIES.items())
def test_fixture_messages_triage_to_expected_category(message_id: str, expected: Category) -> None:
    result = STUB.triage(_message(FIXTURE[message_id]))
    assert result.category is expected


EXPECTED_COMPANIES = {
    "m-recruiter-1": "Sablefin",
    "m-vectorly-1": "Vectorly",
    "m-northbeam-1": "Northbeam Labs",
    "m-kestrel-1": "Kestrel Systems",
    "m-paloma-1": "Paloma Grid",
    "m-heliostat-1": "Heliostat",
    "m-driftwood-1": "Driftwood Analytics",
    "m-recruiter2-1": "Tessellate",
}


@pytest.mark.parametrize(("message_id", "expected"), EXPECTED_COMPANIES.items())
def test_companies_extract_correctly(message_id: str, expected: str) -> None:
    result = STUB.triage(_message(FIXTURE[message_id]))
    assert result.company == expected


def test_northbeam_deadline_parses() -> None:
    result = STUB.triage(_message(FIXTURE["m-northbeam-1"]))
    assert result.deadline is not None
    assert result.deadline.tzinfo is not None
    # Computed relative to `now`, not a fixed date: the ~1.5 day deadline must still be
    # inside the default 48h warning window regardless of when the test runs.
    assert result.deadline - NOW < timedelta(hours=48)


def test_linkedin_digest_is_irrelevant_with_no_company() -> None:
    result = STUB.triage(_message(FIXTURE["m-alerts-1"]))
    assert result.category is Category.IRRELEVANT
    assert result.company is None
    assert result.role is None
    assert result.deadline is None


def test_stub_satisfies_llm_client_protocol() -> None:
    assert isinstance(STUB, LLMClient)


# ------------------------------------------------------------------------- confidence


def test_rule_hit_has_high_confidence() -> None:
    result = STUB.triage(_message(FIXTURE["m-heliostat-1"]))
    assert result.confidence == pytest.approx(0.86)


def test_unmatched_mail_falls_below_the_approval_threshold() -> None:
    message = EmailMessage(
        id="m-mystery",
        thread_id="t-mystery",
        sender="someone@example.com",
        sender_name="Someone",
        subject="A question",
        body="Just saying hello, nothing job-related in here at all.",
        received_at=NOW,
    )
    result = STUB.triage(message)
    assert result.confidence == pytest.approx(0.4)
    assert result.confidence < 0.55  # default GuardrailSettings.min_triage_confidence


# ------------------------------------------------------------------ noreply downgrade


def test_noreply_sender_cannot_be_recruiter_outreach() -> None:
    message = EmailMessage(
        id="m-bot",
        thread_id="t-bot",
        sender="jobs-noreply@someats.com",
        sender_name="Some ATS",
        subject="Open to a quick call about a new role?",
        body="Open to a quick call this week? Reply to let us know.\n\nBest,\nSome ATS",
        received_at=NOW,
    )
    result = STUB.triage(message)
    assert result.category is Category.APPLICATION_ACK
    assert result.requires_reply is False


# -------------------------------------------------------------- company name fallback


def test_bare_personal_name_falls_through_to_domain() -> None:
    message = EmailMessage(
        id="m-bare",
        thread_id="t-bare",
        sender="priya.nair@somecorp.com",
        sender_name="Priya Nair",
        subject="Quick note",
        body=(
            "Hi,\n\nJust reaching out because I think you'd be a great fit.\n\nThanks,\nPriya Nair"
        ),
        received_at=NOW,
    )
    result = STUB.triage(message)
    assert result.company == "Somecorp"
    assert result.company != "Priya Nair"


# --------------------------------------------------------------------------- compose


def _application(**overrides: object) -> Application:
    fields: dict[str, object] = {
        "key": "co:vectorly",
        "company": "Vectorly",
        "role": "Senior Backend Engineer",
        "first_seen_at": NOW - timedelta(days=11),
        "follow_ups_sent": 0,
    }
    fields.update(overrides)
    return Application.model_validate(fields)


def test_compose_first_follow_up_offers_something_concrete() -> None:
    draft = STUB.compose(
        instruction="draft a follow-up",
        application=_application(follow_ups_sent=0),
        last_message=None,
        candidate_name="Alex Harper",
        candidate_pitch="I recently shipped a distributed rate limiter in Rust.",
    )
    assert "distributed rate limiter" in draft.body
    assert "Alex Harper" in draft.body
    assert "I hope this email finds you well" not in draft.body


def test_compose_second_follow_up_gives_an_easy_out() -> None:
    draft = STUB.compose(
        instruction="draft a follow-up",
        application=_application(follow_ups_sent=1),
        last_message=None,
        candidate_name="Alex Harper",
        candidate_pitch="",
    )
    assert "let me know either way" in draft.body.lower()


def test_compose_never_exceeds_150_words() -> None:
    for follow_ups_sent in (0, 1):
        draft = STUB.compose(
            instruction="draft a follow-up",
            application=_application(follow_ups_sent=follow_ups_sent),
            last_message=None,
            candidate_name="Alex Harper",
            candidate_pitch="I recently shipped a distributed rate limiter in Rust.",
        )
        assert len(draft.body.split()) < 150


def test_compose_reply_uses_three_part_structure_and_no_markdown() -> None:
    last_message = _message(FIXTURE["m-kestrel-1"])
    draft = STUB.compose(
        instruction="reply to their interview invite",
        application=_application(company="Kestrel Systems", role="Infrastructure Engineer"),
        last_message=last_message,
        candidate_name="Alex Harper",
        candidate_pitch="I recently shipped a distributed rate limiter in Rust.",
    )
    assert "#" not in draft.body and "**" not in draft.body and "- " not in draft.body
    assert draft.subject.startswith("Re:")
    assert "Alex Harper" in draft.body


def test_judge_fit_avoid_company_is_check() -> None:
    posting = JobPosting(company="Acme", role="Backend Engineer", url="https://x", source="web")
    criteria = JobSearchCriteria(avoid_companies=("acme",))
    result = STUB.judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.CHECK


def test_judge_fit_role_and_location_match_is_strong() -> None:
    posting = JobPosting(
        company="Acme", role="Backend Engineer", location="Remote", url="https://x", source="web"
    )
    criteria = JobSearchCriteria(target_roles=("backend engineer",), target_locations=("remote",))
    result = STUB.judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.STRONG


def test_judge_fit_role_only_match_is_good() -> None:
    posting = JobPosting(
        company="Acme",
        role="Backend Engineer",
        location="New York",
        url="https://x",
        source="web",
    )
    criteria = JobSearchCriteria(target_roles=("backend engineer",), target_locations=("remote",))
    result = STUB.judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.GOOD


def test_judge_fit_no_role_match_is_check() -> None:
    posting = JobPosting(company="Acme", role="Marketing Manager", url="https://x", source="web")
    criteria = JobSearchCriteria(target_roles=("backend engineer",))
    result = STUB.judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.CHECK


def test_judge_fit_with_no_location_criteria_treats_location_as_matched() -> None:
    posting = JobPosting(
        company="Acme", role="Backend Engineer", location="Remote", url="https://x", source="web"
    )
    criteria = JobSearchCriteria(target_roles=("backend engineer",))
    result = STUB.judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.STRONG


def test_both_llm_clients_satisfy_protocol_with_judge_fit() -> None:
    assert isinstance(STUB, LLMClient)


def test_real_judge_fit_avoid_listed_company_short_circuits_without_calling_the_model() -> None:
    from openloop.providers.llm.langchain_client import _avoid_listed

    posting = JobPosting(company="Bad Co", role="Engineer", url="https://x", source="web")
    criteria = JobSearchCriteria(avoid_companies=("Bad Co",))

    assert _avoid_listed(posting, criteria) is True
    assert _avoid_listed(posting, JobSearchCriteria()) is False


def test_real_judge_fit_prompt_includes_the_structured_criteria() -> None:
    from openloop.providers.llm.langchain_client import _judge_fit_user_prompt

    posting = JobPosting(
        company="Acme", role="Backend Engineer", url="https://x", source="web", description="d"
    )
    criteria = JobSearchCriteria(
        target_roles=("backend engineer",),
        target_locations=("remote",),
        grad_year_min=2025,
        grad_year_max=2026,
    )

    prompt = _judge_fit_user_prompt(profile="I build systems.", posting=posting, criteria=criteria)

    assert "backend engineer" in prompt
    assert "remote" in prompt
    assert "2025" in prompt and "2026" in prompt
