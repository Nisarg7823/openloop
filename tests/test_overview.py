from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from openloop.bootstrap import build_deps
from openloop.config import Settings
from openloop.domain.enums import ActionKind, LoopKind, Stage
from openloop.domain.models import Application
from openloop.overview import applications_overview

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _deps(tmp_path: Path) -> object:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
    )
    return build_deps(settings)


def test_overview_is_empty_with_no_applications(tmp_path: Path) -> None:
    deps = _deps(tmp_path)
    assert applications_overview(deps, NOW) == []


def test_overview_previews_an_offer_as_escalate_not_draft_reply(tmp_path: Path) -> None:
    deps = _deps(tmp_path)
    deps.repo.upsert(  # type: ignore[attr-defined]
        Application(
            key="co:acme",
            company="Acme",
            stage=Stage.OFFER,
            first_seen_at=NOW - timedelta(days=1),
            last_inbound_at=NOW - timedelta(days=1),
            awaiting_my_reply=True,
        )
    )

    overview = applications_overview(deps, NOW)

    assert len(overview) == 1
    assert overview[0].loop_kind is LoopKind.OWED_BY_ME
    assert overview[0].next_action is ActionKind.ESCALATE_TO_HUMAN


def test_overview_sorts_by_loop_priority_descending(tmp_path: Path) -> None:
    deps = _deps(tmp_path)
    deps.repo.upsert(  # type: ignore[attr-defined]
        Application(
            key="co:quiet",
            company="Quiet Co",
            stage=Stage.APPLIED,
            first_seen_at=NOW - timedelta(days=1),
        )
    )
    deps.repo.upsert(  # type: ignore[attr-defined]
        Application(
            key="co:urgent",
            company="Urgent Co",
            stage=Stage.SCREEN,
            first_seen_at=NOW - timedelta(days=5),
            last_inbound_at=NOW - timedelta(days=5),
            awaiting_my_reply=True,
        )
    )

    overview = applications_overview(deps, NOW)

    assert [item.key for item in overview] == ["co:urgent", "co:quiet"]
