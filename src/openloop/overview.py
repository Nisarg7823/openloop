"""Where every application stands - the computation behind ``openloop status`` and
the dashboard's applications view. Plain orchestration, no rendering: callers decide
how to show it.
"""

from __future__ import annotations

from datetime import datetime

from openloop.domain.enums import ActionKind, Category, LoopKind, Stage
from openloop.domain.models import Application, Base, TriageResult
from openloop.graph.state import Deps
from openloop.policy.cadence import detect_loops, plan_action


class ApplicationOverview(Base):
    key: str
    company: str | None
    role: str | None
    stage: Stage
    days_since_contact: float
    loop_kind: LoopKind | None = None
    priority: int = -1
    next_action: ActionKind | None = None


def applications_overview(deps: Deps, now: datetime) -> list[ApplicationOverview]:
    apps = deps.repo.list_all(include_terminal=True)
    loops_by_key = {
        loop.application_key: loop
        for loop in detect_loops(
            [a for a in apps if not a.stage.is_terminal], deps.settings.cadence, now
        )
    }

    overview = []
    for application in apps:
        loop = loops_by_key.get(application.key)
        action = (
            plan_action(loop, application, _synthetic_triage(application), deps.settings.guardrails)
            if loop
            else None
        )
        days_since = (now - application.last_activity_at()).total_seconds() / 86_400
        overview.append(
            ApplicationOverview(
                key=application.key,
                company=application.company,
                role=application.role,
                stage=application.stage,
                days_since_contact=days_since,
                loop_kind=loop.kind if loop else None,
                priority=loop.priority if loop else -1,
                next_action=action.kind if action else None,
            )
        )
    return sorted(overview, key=lambda item: item.priority, reverse=True)


def _synthetic_triage(application: Application) -> TriageResult | None:
    """Reconstruct just enough triage context to preview the right action. There is
    no live message to re-triage here - but an offer's stage is persisted, and
    without this, plan_action would never see "this is an offer" and would preview
    draft_reply instead of escalate_to_human.
    """
    if application.stage is Stage.OFFER:
        return TriageResult(
            category=Category.OFFER, confidence=1.0, requires_reply=True, summary="offer"
        )
    return None
