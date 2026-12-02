from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from openloop.config import Settings
from openloop.domain.enums import Stage
from openloop.domain.models import Application
from openloop.graph.state import Deps
from openloop.providers.llm.stub import StubLLM
from openloop.providers.mail.fixture import FixtureMailProvider
from openloop.reporting import build_status_rows, synthetic_triage
from openloop.store.repository import TrackerRepository

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _deps(tmp_path: Path) -> Deps:
    settings = Settings()
    repo = TrackerRepository.from_url(f"sqlite:///{tmp_path / 'test.db'}")
    mail = FixtureMailProvider.__new__(FixtureMailProvider)
    return Deps(mail=mail, llm=StubLLM(), repo=repo, settings=settings)


def test_synthetic_triage_is_none_for_non_offer_stage() -> None:
    app = Application(key="co:x", stage=Stage.APPLIED, first_seen_at=NOW)
    assert synthetic_triage(app) is None


def test_synthetic_triage_marks_offer_stage() -> None:
    app = Application(key="co:x", stage=Stage.OFFER, first_seen_at=NOW)
    result = synthetic_triage(app)
    assert result is not None
    assert result.category.value == "offer"


def test_build_status_rows_empty_when_no_applications(tmp_path: Path) -> None:
    deps = _deps(tmp_path)
    assert build_status_rows(deps, NOW) == []


def test_build_status_rows_previews_offer_as_escalate_not_draft(tmp_path: Path) -> None:
    deps = _deps(tmp_path)
    deps.repo.upsert(
        Application(
            key="co:heliostat",
            company="Heliostat",
            stage=Stage.OFFER,
            first_seen_at=NOW - timedelta(days=2),
            last_inbound_at=NOW - timedelta(days=2),
            awaiting_my_reply=True,
        )
    )
    rows = build_status_rows(deps, NOW)
    assert len(rows) == 1
    assert rows[0].next_action == "escalate_to_human"
