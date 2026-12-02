from __future__ import annotations

import threading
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

    # The app only accepts the loopback hosts it's actually served on; TestClient's
    # default Host header ("testserver") would otherwise be rejected by that check.
    return TestClient(app, base_url="http://127.0.0.1")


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
    # "Messages processed: 9" alone doesn't distinguish defer from approve - both finish
    # the run. Pin the actual disposition instead.
    assert "verdict: defer" in response.text
    assert "saved_as_draft" not in response.text
    assert ": sent" not in response.text  # the disposition, not "...sent 5.2d ago"


def test_malformed_verdict_value_defaults_to_defer(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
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

    # Every value is outside the accepted set - none of these must slip through as approved.
    form = {f"verdict__{aid}": "APPROVE" for aid in action_ids}
    response = client.post("/review", data=form, follow_redirects=True)
    assert response.status_code == 200
    assert "verdict: defer" in response.text
    assert "saved_as_draft" not in response.text


def test_edit_verdict_is_resolved_as_saved_as_draft(client: TestClient) -> None:
    client.post("/run", follow_redirects=True)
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

    first, *rest = action_ids
    form = {f"verdict__{first}": "edit", f"edited_body__{first}": "A hand-edited reply."}
    form.update({f"verdict__{aid}": "defer" for aid in rest})
    response = client.post("/review", data=form, follow_redirects=True)
    assert response.status_code == 200
    assert "saved_as_draft" in response.text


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


def test_concurrent_review_submissions_do_not_double_execute(client: TestClient) -> None:
    """Two simultaneous submits (a double-click, or two open tabs) must resolve the
    run exactly once - the second must see nothing left to resume, not resume it again.
    """
    client.post("/run", follow_redirects=True)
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

    form = {f"verdict__{aid}": "approve" for aid in action_ids}
    results: list[int] = []

    def submit() -> None:
        results.append(client.post("/review", data=form).status_code)

    threads = [threading.Thread(target=submit) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # TestClient follows the 303 by default, so a successful resolve (first request)
    # and a harmless no-op redirect-to-dashboard (second request) both land on 200.
    assert results == [200, 200]
    records = build_deps().repo.recent_actions(limit=50)
    saved = [
        r for r in records if r.disposition is not None and r.disposition.value == "saved_as_draft"
    ]
    # One execution per action, never two - a double-send would double this count.
    assert len(saved) == len(action_ids)


def test_dashboard_recovers_when_an_unfinished_run_has_no_pending_interrupt(
    client: TestClient,
) -> None:
    """A run that crashed before reaching review (a provider error, a crashed process)
    leaves an unfinished RunRow with no interrupt ever recorded. The dashboard must not
    get stuck showing "awaiting review" forever with no drafts and no way forward.
    """
    from datetime import UTC, datetime

    from openloop.bootstrap import build_deps

    deps = build_deps()
    deps.repo.start_run("ghost-run", datetime.now(UTC))

    response = client.get("/")
    assert response.status_code == 200
    assert "Run now" in response.text
    assert "Needs your review" not in response.text


def test_run_now_proceeds_when_the_paused_run_has_no_pending_interrupt(
    client: TestClient,
) -> None:
    from datetime import UTC, datetime

    from openloop.bootstrap import build_deps

    deps = build_deps()
    deps.repo.start_run("ghost-run", datetime.now(UTC))

    response = client.post("/run", follow_redirects=True)
    assert response.status_code == 200
    assert "Needs your review" in response.text
