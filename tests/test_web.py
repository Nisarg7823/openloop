from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("OPENLOOP_DATABASE_URL", f"sqlite:///{tmp_path / 'openloop.db'}")
    monkeypatch.setenv("OPENLOOP_CHECKPOINT_PATH", str(tmp_path / "checkpoints.sqlite"))
    monkeypatch.setenv("OPENLOOP_MAIL__FIXTURE_PATH", str(FIXTURE_PATH))
    monkeypatch.setenv("OPENLOOP_DRY_RUN", "true")
    from openloop.web.app import app

    return TestClient(app)


def test_dashboard_before_any_run_shows_run_button_not_review_panel(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Run now" in response.text
    assert "Needs your review" not in response.text


def test_run_now_triggers_a_run_and_shows_the_review_panel(client: TestClient) -> None:
    response = client.post("/run", follow_redirects=True)
    assert response.status_code == 200
    assert "Needs your review" in response.text
    assert "Messages processed" not in response.text  # no brief yet - the run paused


def test_review_resolves_the_run_and_shows_the_brief(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
    # Pull the pending action ids the same way the dashboard does, via the repo.
    from openloop.bootstrap import build_deps
    from openloop.graph.builder import build_graph
    from openloop.graph.checkpointer import sqlite_checkpointer

    deps = build_deps()
    run_id = deps.repo.unfinished_run_id()
    assert run_id is not None
    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        snapshot = graph.get_state({"configurable": {"thread_id": run_id}})
        action_ids = [entry["action_id"] for entry in snapshot.interrupts[0].value]

    form = {f"verdict__{aid}": "defer" for aid in action_ids}
    response = client.post("/review", data=form, follow_redirects=True)
    assert response.status_code == 200
    assert "Messages processed: 9" in response.text
    assert "Needs your review" not in response.text


def test_status_table_previews_the_offer_as_escalate_not_draft(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
    response = client.get("/")
    assert "Heliostat" in response.text
    assert "escalate_to_human" in response.text


def test_missing_verdict_field_defaults_to_defer(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
    # Submit with no verdict fields at all - every draft must default to defer.
    response = client.post("/review", data={}, follow_redirects=True)
    assert response.status_code == 200
    assert "Messages processed: 9" in response.text  # the run completed, nothing sent


def test_run_now_is_a_noop_when_a_run_is_already_paused(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
    from openloop.bootstrap import build_deps

    deps = build_deps()
    first_run_id = deps.repo.unfinished_run_id()

    client.post("/run", follow_redirects=True)
    second_run_id = build_deps().repo.unfinished_run_id()
    assert first_run_id == second_run_id


def test_review_with_nothing_paused_redirects_harmlessly(client: TestClient) -> None:
    response = client.post("/review", data={}, follow_redirects=True)
    assert response.status_code == 200
    assert "Run now" in response.text
