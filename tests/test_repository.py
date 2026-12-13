from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openloop.domain.enums import ActionKind, Category, Disposition, Fit, Stage, Verdict
from openloop.domain.models import Application, JobSearchRow
from openloop.store.repository import TrackerRepository

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def repo() -> TrackerRepository:
    return TrackerRepository.from_url("sqlite:///:memory:")


def _app(key: str = "co:vectorly", **overrides: object) -> Application:
    fields: dict[str, object] = {
        "key": key,
        "company": "Vectorly",
        "role": "Backend Engineer",
        "stage": Stage.APPLIED,
        "thread_ids": {"t-vectorly"},
        "first_seen_at": NOW - timedelta(days=11),
        "last_inbound_at": NOW - timedelta(days=11),
        "last_outbound_at": NOW - timedelta(days=9),
        "awaiting_my_reply": True,
        "notes": ["applied via referral"],
    }
    fields.update(overrides)
    return Application.model_validate(fields)


# -------------------------------------------------------------- applications


def test_upsert_round_trip_preserves_stage_and_tz(repo: TrackerRepository) -> None:
    original = _app(deadline=NOW + timedelta(hours=36))
    repo.upsert(original)

    loaded = repo.get("co:vectorly")
    assert loaded == original
    assert loaded is not None
    assert loaded.stage is Stage.APPLIED
    for stamp in (loaded.first_seen_at, loaded.last_inbound_at, loaded.deadline):
        assert stamp is not None
        assert stamp.tzinfo is not None
    # The whole point of _aware(): arithmetic against an aware `now` must not raise.
    assert loaded.days_since_inbound(NOW) == pytest.approx(11.0)


def test_upsert_updates_in_place(repo: TrackerRepository) -> None:
    repo.upsert(_app())
    updated = _app(stage=Stage.SCREEN, follow_ups_sent=1, thread_ids={"t-vectorly", "t-2"})
    repo.upsert(updated)

    loaded = repo.get("co:vectorly")
    assert loaded is not None
    assert loaded.stage is Stage.SCREEN
    assert loaded.follow_ups_sent == 1
    assert loaded.thread_ids == {"t-vectorly", "t-2"}
    assert len(repo.list_all()) == 1


def test_get_missing_returns_none(repo: TrackerRepository) -> None:
    assert repo.get("co:nobody") is None


def test_list_all_can_exclude_terminal(repo: TrackerRepository) -> None:
    repo.upsert(_app("co:vectorly"))
    repo.upsert(_app("co:paloma-grid", company="Paloma Grid", stage=Stage.REJECTED))
    repo.upsert(_app("co:driftwood", company="Driftwood", stage=Stage.GHOSTED))

    assert {a.key for a in repo.list_all()} == {"co:vectorly", "co:paloma-grid", "co:driftwood"}
    assert [a.key for a in repo.list_all(include_terminal=False)] == ["co:vectorly"]


# --------------------------------------------------------- idempotency ledger


def test_unseen_ids_before_and_after_mark_seen(repo: TrackerRepository) -> None:
    assert repo.unseen_ids(["m-1", "m-2", "m-3"]) == {"m-1", "m-2", "m-3"}

    repo.mark_seen("m-1", "t-1", Category.APPLICATION_ACK, seen_at=NOW)
    repo.mark_seen("m-2", "t-1", seen_at=NOW)

    assert repo.unseen_ids(["m-1", "m-2", "m-3"]) == {"m-3"}
    assert repo.unseen_ids([]) == set()


def test_mark_seen_twice_is_a_no_op(repo: TrackerRepository) -> None:
    repo.mark_seen("m-1", "t-1", Category.OFFER, seen_at=NOW)
    repo.mark_seen("m-1", "t-1", Category.OFFER, seen_at=NOW)
    assert repo.unseen_ids(["m-1"]) == set()


# ----------------------------------------------------------------- audit log


def test_log_action_upserts_rather_than_duplicating(repo: TrackerRepository) -> None:
    repo.log_action(
        action_id="a-1",
        run_id="run-1",
        application_key="co:vectorly",
        kind=ActionKind.DRAFT_FOLLOW_UP,
        detail="proposed",
        created_at=NOW,
    )
    repo.log_action(
        action_id="a-1",
        run_id="run-1",
        application_key="co:vectorly",
        kind=ActionKind.DRAFT_FOLLOW_UP,
        verdict=Verdict.APPROVE,
        disposition=Disposition.SAVED_AS_DRAFT,
        subject="Following up",
        body="Hi Priya, ...",
        created_at=NOW + timedelta(minutes=5),
    )

    actions = repo.recent_actions()
    assert len(actions) == 1
    record = actions[0]
    assert record.verdict is Verdict.APPROVE
    assert record.disposition is Disposition.SAVED_AS_DRAFT
    assert record.subject == "Following up"
    # Fields the second write left unset keep what the first write recorded.
    assert record.detail == "proposed"
    assert record.created_at == NOW


def test_recent_actions_newest_first_and_limited(repo: TrackerRepository) -> None:
    for i in range(5):
        repo.log_action(
            action_id=f"a-{i}",
            run_id="run-1",
            application_key=f"co:{i}",
            kind=ActionKind.LOG_ONLY,
            created_at=NOW + timedelta(minutes=i),
        )
    recent = repo.recent_actions(limit=3)
    assert [r.action_id for r in recent] == ["a-4", "a-3", "a-2"]
    assert all(r.created_at.tzinfo is not None for r in recent)


# ---------------------------------------------------------------------- runs


def test_last_run_at_is_none_without_finished_runs(repo: TrackerRepository) -> None:
    assert repo.last_run_at() is None
    repo.start_run("run-1", NOW)
    assert repo.last_run_at() is None


def test_last_run_at_returns_latest_finished_run(repo: TrackerRepository) -> None:
    repo.start_run("run-1", NOW - timedelta(days=2))
    repo.finish_run("run-1", finished_at=NOW - timedelta(days=2), messages_seen=4, brief="first")
    repo.start_run("run-2", NOW - timedelta(days=1))
    repo.finish_run("run-2", finished_at=NOW - timedelta(days=1), messages_seen=2, brief="second")
    # Started later but paused at review: must not move the watermark.
    repo.start_run("run-3", NOW)

    latest = repo.last_run_at()
    assert latest == NOW - timedelta(days=1)
    assert latest is not None and latest.tzinfo is not None


def test_file_backed_database_persists_across_instances(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'openloop.db'}"
    TrackerRepository.from_url(url).upsert(_app())
    TrackerRepository.from_url(url).mark_seen("m-1", "t-1", seen_at=NOW)

    reopened = TrackerRepository.from_url(url)
    loaded = reopened.get("co:vectorly")
    assert loaded is not None and loaded.last_inbound_at is not None
    assert loaded.last_inbound_at.tzinfo is not None
    assert reopened.unseen_ids(["m-1"]) == set()


# ------------------------------------------------------------ job search entries


def _entry(link: str = "https://x/1", **overrides: object) -> JobSearchRow:
    fields: dict[str, object] = {
        "company": "Acme",
        "fit": Fit.STRONG,
        "why_it_fits": "matches",
        "source": "web",
        "link": link,
        "date_added": NOW,
    }
    fields.update(overrides)
    return JobSearchRow.model_validate(fields)


def test_upsert_job_search_entry_then_list_round_trips(repo: TrackerRepository) -> None:
    repo.upsert_job_search_entry(_entry())
    assert repo.list_job_search_entries() == [_entry()]


def test_upsert_job_search_entry_updates_in_place_by_link(repo: TrackerRepository) -> None:
    repo.upsert_job_search_entry(_entry(status="new"))
    repo.upsert_job_search_entry(_entry(status="sent"))

    entries = repo.list_job_search_entries()
    assert len(entries) == 1
    assert entries[0].status == "sent"


def test_update_job_search_status_changes_only_the_matching_row(
    repo: TrackerRepository,
) -> None:
    repo.upsert_job_search_entry(_entry(link="https://x/a"))
    repo.upsert_job_search_entry(_entry(link="https://x/b"))

    repo.update_job_search_status("https://x/a", "sent")

    by_link = {e.link: e.status for e in repo.list_job_search_entries()}
    assert by_link["https://x/a"] == "sent"
    assert by_link["https://x/b"] == "new"


def test_update_job_search_status_is_a_noop_when_no_row_matches(
    repo: TrackerRepository,
) -> None:
    repo.upsert_job_search_entry(_entry())
    repo.update_job_search_status("https://missing", "sent")
    assert repo.list_job_search_entries() == [_entry()]


def test_update_job_search_contact_changes_only_the_matching_row(
    repo: TrackerRepository,
) -> None:
    repo.upsert_job_search_entry(_entry(link="https://x/a"))
    repo.upsert_job_search_entry(_entry(link="https://x/b"))

    repo.update_job_search_contact("https://x/a", "hr@acme.com")

    by_link = {e.link: e.contact_email for e in repo.list_job_search_entries()}
    assert by_link["https://x/a"] == "hr@acme.com"
    assert by_link["https://x/b"] is None
