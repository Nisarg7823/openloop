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
