"""Pipeline status, computed once and shared by the CLI's `status` table and the web
dashboard's status table - same rows, two renderings.
"""

from __future__ import annotations

from datetime import datetime
from typing import NamedTuple

from openloop.domain.enums import Category, Stage
from openloop.domain.models import Application, TriageResult
from openloop.graph.state import Deps
from openloop.policy.cadence import detect_loops, plan_action


class StatusRow(NamedTuple):
    company: str
    role: str
    stage: str
    days_since_contact: float
    open_loop: str
    next_action: str


def synthetic_triage(application: Application) -> TriageResult | None:
    """Reconstruct just enough triage context to preview the right action. There is
    no live message to re-triage outside a run, but an offer's stage is persisted -
    without this, plan_action would never see "this is an offer" and would preview
    draft_reply instead of escalate_to_human.
    """
    if application.stage is Stage.OFFER:
        return TriageResult(
            category=Category.OFFER, confidence=1.0, requires_reply=True, summary="offer"
        )
    return None


def build_status_rows(deps: Deps, now: datetime) -> list[StatusRow]:
    apps = deps.repo.list_all(include_terminal=True)
    loops_by_key = {
        loop.application_key: loop
        for loop in detect_loops(
            [a for a in apps if not a.stage.is_terminal], deps.settings.cadence, now
        )
    }

    def _sort_key(application: Application) -> int:
        loop = loops_by_key.get(application.key)
        return loop.priority if loop else -1

    rows: list[StatusRow] = []
    for application in sorted(apps, key=_sort_key, reverse=True):
        loop = loops_by_key.get(application.key)
        action = (
            plan_action(loop, application, synthetic_triage(application), deps.settings.guardrails)
            if loop
            else None
        )
        days_since = (now - application.last_activity_at()).total_seconds() / 86_400
        rows.append(
            StatusRow(
                company=application.company or application.key,
                role=application.role or "-",
                stage=application.stage.value,
                days_since_contact=days_since,
                open_loop=loop.kind.value if loop else "-",
                next_action=action.kind.value if action else "-",
            )
        )
    return rows
