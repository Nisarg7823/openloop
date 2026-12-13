from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openloop.api.app import app, get_deps
from openloop.bootstrap import build_deps
from openloop.config import Settings
from openloop.domain.enums import Fit, Stage
from openloop.domain.models import Application, JobSearchRow

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
JOB_POSTINGS_PATH = Path(__file__).parent.parent / "fixtures" / "job_postings.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        checkpoint_path=tmp_path / "checkpoints.sqlite",
        mail={"fixture_path": FIXTURE_PATH},
        job_search={"sheets_provider": "database", "fixture_postings_path": JOB_POSTINGS_PATH},
    )
    deps = build_deps(settings)
    app.dependency_overrides[get_deps] = lambda: deps
    client = TestClient(app)
    client.deps = deps  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_applications_is_empty_before_any_run(client: TestClient) -> None:
    response = client.get("/applications")
    assert response.status_code == 200
    assert response.json() == []


def test_applications_lists_offer_as_escalate_not_draft_reply(client: TestClient) -> None:
    client.deps.repo.upsert(  # type: ignore[attr-defined]
        Application(
            key="co:acme",
            company="Acme",
            stage=Stage.OFFER,
            first_seen_at=NOW,
            last_inbound_at=NOW,
            awaiting_my_reply=True,
        )
    )
    response = client.get("/applications")
    assert response.status_code == 200
    body = response.json()
    assert body[0]["next_action"] == "escalate_to_human"


def test_brief_latest_404s_without_a_finished_run(client: TestClient) -> None:
    assert client.get("/brief/latest").status_code == 404


def test_job_search_entries_round_trip_through_the_database_provider(
    client: TestClient,
) -> None:
    client.deps.sheets.append_row(  # type: ignore[attr-defined]
        JobSearchRow(
            company="Acme",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="web",
            link="https://x/1",
            date_added=NOW,
        )
    )
    response = client.get("/job-search-entries")
    assert response.status_code == 200
    assert response.json()[0]["company"] == "Acme"


def test_patch_job_search_entry_updates_contact_email(client: TestClient) -> None:
    client.deps.sheets.append_row(  # type: ignore[attr-defined]
        JobSearchRow(
            company="Acme",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="web",
            link="https://x/1",
            date_added=NOW,
        )
    )
    response = client.request(
        "PATCH", "/job-search-entries/https://x/1", json={"contact_email": "hr@acme.com"}
    )
    assert response.status_code == 200
    entries = client.get("/job-search-entries").json()
    assert entries[0]["contact_email"] == "hr@acme.com"


def test_patch_job_search_entry_refuses_when_not_using_the_database_provider(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
    )  # default sheets_provider is "fixture"
    app.dependency_overrides[get_deps] = lambda: build_deps(settings)
    try:
        client = TestClient(app)
        response = client.request(
            "PATCH", "/job-search-entries/https://x/1", json={"contact_email": "hr@acme.com"}
        )
        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_discover_endpoint_fails_cleanly_with_no_profile_file(
    client: TestClient, tmp_path: Path
) -> None:
    response = client.post("/discover")
    assert response.status_code == 400


def test_discover_endpoint_returns_a_clean_error_when_a_provider_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    profile_path = tmp_path / "candidate-profile.md"
    profile_path.write_text("I build backend systems.\n")
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
        job_search={"jobs_provider": "firecrawl", "profile_path": profile_path},
    )
    app.dependency_overrides[get_deps] = lambda: build_deps(settings)
    try:
        client = TestClient(app)
        response = client.post("/discover")
        assert response.status_code == 502
        assert "FIRECRAWL_API_KEY" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_discover_endpoint_reports_a_summary_with_fixture_providers(
    tmp_path: Path,
) -> None:
    profile_path = tmp_path / "candidate-profile.md"
    profile_path.write_text("I build backend systems.\n")
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
        job_search={
            "sheets_provider": "database",
            "fixture_postings_path": JOB_POSTINGS_PATH,
            "profile_path": profile_path,
        },
    )
    app.dependency_overrides[get_deps] = lambda: build_deps(settings)
    try:
        client = TestClient(app)
        response = client.post("/discover")
        assert response.status_code == 200
        assert response.json()["postings_found"] == 6
    finally:
        app.dependency_overrides.clear()


def test_run_then_resume_completes_with_a_defer_decision(client: TestClient) -> None:
    start = client.post("/runs", json={"mode": "run"})
    assert start.status_code == 200
    body = start.json()
    assert body["status"] == "paused"
    assert body["drafts"]

    run_id = body["run_id"]
    decisions = {d["action_id"]: {"verdict": "defer"} for d in body["drafts"]}
    resume = client.post(f"/runs/{run_id}/resume", json={"decisions": decisions})
    assert resume.status_code == 200
    assert resume.json()["status"] == "completed"
    assert resume.json()["brief"] is not None


def test_run_yes_auto_approves_under_dry_run(client: TestClient) -> None:
    response = client.post("/runs", json={"mode": "run", "yes": True})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


def test_run_yes_refuses_when_dry_run_is_false(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        checkpoint_path=tmp_path / "checkpoints.sqlite",
        mail={"fixture_path": FIXTURE_PATH},
        dry_run=False,
    )
    app.dependency_overrides[get_deps] = lambda: build_deps(settings)
    try:
        client = TestClient(app)
        response = client.post("/runs", json={"mode": "run", "yes": True})
        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_resume_404s_when_nothing_is_paused(client: TestClient) -> None:
    response = client.post("/runs/not-a-real-run/resume", json={"decisions": {}})
    assert response.status_code == 404


def test_outreach_mode_skips_mail_and_only_drafts_cold_outreach(client: TestClient) -> None:
    client.deps.repo.upsert(  # type: ignore[attr-defined]
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=NOW,
            last_contact_address="hr@acme.com",
        )
    )
    response = client.post("/runs", json={"mode": "outreach"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "paused"
    assert any(d["company"] == "Acme Robotics" for d in body["drafts"])
