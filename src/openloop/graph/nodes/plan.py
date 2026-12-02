"""Turn open loops into proposed actions, cap how many may proceed, and log every
proposal - including the ones that get deferred.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from openloop.domain.models import TriageResult
from openloop.graph.state import Deps, GraphNode, GraphState
from openloop.policy.cadence import plan_action
from openloop.policy.guardrails import cap_actions


def make_plan_node(deps: Deps) -> GraphNode:
    def plan(state: GraphState) -> dict[str, Any]:
        # Keyed by thread_id, not by re-deriving an application_key from the message:
        # reconcile may have resolved a thread to an application via thread continuity
        # with history, which a fresh guess here could disagree with. The persisted
        # application's thread_ids is the authoritative link back to this run's triage.
        latest_by_thread: dict[str, tuple[datetime, TriageResult]] = {}
        for tm in state["triaged"]:
            latest_by_thread[tm.message.thread_id] = (tm.message.received_at, tm.triage)

        proposed = []
        for loop in state["open_loops"]:
            app = deps.repo.get(loop.application_key)
            if app is None:
                continue  # a loop always comes from a currently-persisted application
            triage = _latest_triage_for(app.thread_ids, latest_by_thread)
            proposed.append(
                plan_action(loop, app, triage, deps.settings.guardrails, run_id=state["run_id"])
            )

        allowed, deferred = cap_actions(proposed, deps.settings.guardrails.max_outbound_per_run)

        for action in allowed:
            deps.repo.log_action(
                action_id=action.id,
                run_id=state["run_id"],
                application_key=action.application_key,
                kind=action.kind,
                detail=action.rationale,
            )
        for action in deferred:
            deps.repo.log_action(
                action_id=action.id,
                run_id=state["run_id"],
                application_key=action.application_key,
                kind=action.kind,
                detail=f"deferred (over max_outbound_per_run): {action.rationale}",
            )

        return {"planned_actions": allowed}

    return plan


def _latest_triage_for(
    thread_ids: set[str], latest_by_thread: dict[str, tuple[datetime, TriageResult]]
) -> TriageResult | None:
    candidates = [latest_by_thread[tid] for tid in thread_ids if tid in latest_by_thread]
    if not candidates:
        return None
    _, triage = max(candidates, key=lambda candidate: candidate[0])
    return triage
