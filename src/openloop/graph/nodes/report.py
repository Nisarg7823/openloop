"""Assemble the human-readable brief and close out the run record."""

from __future__ import annotations

from typing import Any

from openloop.domain.models import BriefItem, DailyBrief
from openloop.graph.state import Deps, GraphNode, GraphState


def make_report_node(deps: Deps) -> GraphNode:
    def report(state: GraphState) -> dict[str, Any]:
        action_by_app = {a.application_key: a for a in state["planned_actions"]}
        items = []
        for loop in state["open_loops"]:
            app = deps.repo.get(loop.application_key)
            if app is None:
                continue  # a loop always comes from a currently-persisted application
            action = action_by_app.get(loop.application_key)
            items.append(
                BriefItem(
                    application_key=loop.application_key,
                    company=app.company,
                    role=app.role,
                    stage=app.stage,
                    loop_kind=loop.kind,
                    priority=loop.priority,
                    action=action.kind if action else None,
                    detail=loop.detail,
                )
            )

        brief = DailyBrief(
            run_id=state["run_id"],
            messages_seen=len(state["raw_messages"]),
            new_applications=tuple(state["new_applications"]),
            stage_changes=tuple(state["stage_changes"]),
            items=tuple(items),
            actions_taken=tuple(state["executed"]),
            errors=tuple(state["errors"]),
        )

        deps.repo.finish_run(
            state["run_id"],
            finished_at=state["now"],
            messages_seen=brief.messages_seen,
            brief=brief.to_text(),
        )

        return {"brief": brief}

    return report
