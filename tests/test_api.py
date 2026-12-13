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


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Settings/auth endpoints write to a plain relative Path(".env") - same
    # convention `openloop init` already uses. Never let that resolve against the
    # real repo root during tests.
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    profile_path = tmp_path / "candidate-profile.md"
    profile_path.write_text("I build backend systems.\n")
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        checkpoint_path=tmp_path / "checkpoints.sqlite",
        mail={"fixture_path": FIXTURE_PATH},
        job_search={
            "sheets_provider": "database",
            "fixture_postings_path": JOB_POSTINGS_PATH,
            "profile_path": profile_path,
        },
    )
    deps = build_deps(settings)
    app.dependency_overrides[get_deps] = lambda: deps
    client = TestClient(app)
    client.deps = deps  # type: ignore[attr-defined]
    client.env_path = tmp_path / ".env"  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_client(tmp_path: Path) -> TestClient:
    env_path = tmp_path / ".env"
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
        auth={"username": "nisarg", "password": "secret", "secret_key": "test-secret"},
    )
    deps = build_deps(settings)
    app.dependency_overrides[get_deps] = lambda: deps
    client = TestClient(app)
    client.deps = deps  # type: ignore[attr-defined]
    client.env_path = env_path  # type: ignore[attr-defined]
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
    client.deps.settings.job_search.profile_path = tmp_path / "missing-profile.md"  # type: ignore[attr-defined]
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


# ------------------------------------------------------------------------- auth


def test_protected_route_is_open_when_no_password_is_configured(client: TestClient) -> None:
    assert client.get("/applications").status_code == 200


def test_protected_route_401s_without_a_session_when_a_password_is_configured(
    auth_client: TestClient,
) -> None:
    assert auth_client.get("/applications").status_code == 401


def test_login_with_correct_credentials_grants_access(auth_client: TestClient) -> None:
    login = auth_client.post("/auth/login", json={"username": "nisarg", "password": "secret"})
    assert login.status_code == 200

    response = auth_client.get("/applications")
    assert response.status_code == 200


def test_login_with_wrong_password_401s(auth_client: TestClient) -> None:
    login = auth_client.post("/auth/login", json={"username": "nisarg", "password": "wrong"})
    assert login.status_code == 401
    assert auth_client.get("/applications").status_code == 401


def test_logout_revokes_access(auth_client: TestClient) -> None:
    auth_client.post("/auth/login", json={"username": "nisarg", "password": "secret"})
    assert auth_client.get("/applications").status_code == 200

    auth_client.post("/auth/logout")
    assert auth_client.get("/applications").status_code == 401


def test_auth_me_reports_whether_login_is_required_and_whether_logged_in(
    auth_client: TestClient,
) -> None:
    before = auth_client.get("/auth/me").json()
    assert before == {"auth_required": True, "authenticated": False}

    auth_client.post("/auth/login", json={"username": "nisarg", "password": "secret"})
    after = auth_client.get("/auth/me").json()
    assert after == {"auth_required": True, "authenticated": True}


def test_auth_me_with_no_password_configured(client: TestClient) -> None:
    assert client.get("/auth/me").json() == {"auth_required": False, "authenticated": True}


# ---------------------------------------------------------------------- settings


def test_get_settings_reports_candidate_fields_and_key_presence(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    response = client.get("/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["candidate_name"] == "Your Name"
    assert body["anthropic_api_key_set"] is False
    assert body["firecrawl_api_key_set"] is False


def test_patch_settings_updates_candidate_pitch_and_persists_to_env_file(
    client: TestClient,
) -> None:
    response = client.patch("/settings", json={"candidate_pitch": "I build backend systems."})
    assert response.status_code == 200

    env_text = client.env_path.read_text()  # type: ignore[attr-defined]
    assert "OPENLOOP_CANDIDATE_PITCH" in env_text

    assert client.get("/settings").json()["candidate_pitch"] == "I build backend systems."


def test_patch_settings_sets_the_anthropic_key_and_takes_effect_immediately(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    response = client.patch("/settings", json={"anthropic_api_key": "sk-ant-test"})
    assert response.status_code == 200
    assert client.get("/settings").json()["anthropic_api_key_set"] is True
    import os

    assert os.environ["ANTHROPIC_API_KEY"] == "sk-ant-test"


def test_get_profile_returns_the_profile_markdown(client: TestClient) -> None:
    response = client.get("/settings/profile")
    assert response.status_code == 200
    assert response.json()["text"] == "I build backend systems.\n"


def test_put_profile_writes_the_profile_file(client: TestClient) -> None:
    response = client.put("/settings/profile", json={"text": "Updated profile text.\n"})
    assert response.status_code == 200
    assert client.get("/settings/profile").json()["text"] == "Updated profile text.\n"


def test_settings_routes_require_auth_when_a_password_is_configured(
    auth_client: TestClient,
) -> None:
    assert auth_client.get("/settings").status_code == 401
    assert auth_client.get("/settings/profile").status_code == 401
