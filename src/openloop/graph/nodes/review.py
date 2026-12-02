"""The interrupt node. Side-effect free before the ``interrupt()`` call, because the
re-execution rule means everything before it runs twice on resume: reads are harmless
to repeat, writes are not. ``execute`` is the only node that writes.
"""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from openloop.domain.enums import Verdict
from openloop.domain.models import ReviewDecision
from openloop.graph.state import Deps, GraphNode, GraphState


def make_review_node(deps: Deps) -> GraphNode:
    def review(state: GraphState) -> dict[str, Any]:
        if not state["drafts"]:
            return {"decisions": {}}

        action_by_id = {action.id: action for action in state["planned_actions"]}
        payload = []
        for d in state["drafts"]:
            app = deps.repo.get(d.application_key)  # a read; safe to repeat on resume
            action = action_by_id.get(d.action_id)
            payload.append(
                {
                    "action_id": d.action_id,
                    "company": app.company if app else None,
                    "role": app.role if app else None,
                    "subject": d.subject,
                    "body": d.body,
                    "rationale": d.rationale,
                    "why": action.rationale if action else "",
                }
            )

        resumed = interrupt(payload)

        decisions: dict[str, ReviewDecision] = {}
        responses: dict[Any, Any] = resumed if isinstance(resumed, dict) else {}
        for d in state["drafts"]:
            entry = responses.get(d.action_id)
            entry = entry if isinstance(entry, dict) else {}
            decisions[d.action_id] = ReviewDecision(
                action_id=d.action_id,
                # Missing approval is never approval: anything we can't parse defers.
                verdict=_coerce_verdict(entry.get("verdict")),
                edited_body=_coerce_str(entry.get("edited_body")),
                comment=_coerce_str(entry.get("comment")),
            )

        return {"decisions": decisions}

    return review


def _coerce_verdict(raw: object) -> Verdict:
    if isinstance(raw, str):
        try:
            return Verdict(raw)
        except ValueError:
            pass
    return Verdict.DEFER


def _coerce_str(raw: object) -> str | None:
    return raw if isinstance(raw, str) else None
